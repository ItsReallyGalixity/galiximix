"""
ServerManagement.py — Server cleanup and management tools for GalixiMix.

Provides prefix commands (!clean, !clear, !cleanup) and slash commands (/clean)
to bulk delete messages, clean specific users' messages (select amount or all),
clean bots, links, attachments/images, and text matches.
"""

import asyncio
from datetime import datetime, timedelta, timezone
import os
import re
import sys
from typing import Optional, Union

import disnake
from disnake.ext import commands

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
try:
    from utils.permissions import has_mod_permissions, has_admin_permissions, is_bot_owner
except Exception:
    def is_bot_owner(_u):
        return False
    def has_admin_permissions(m):
        return getattr(m, "guild_permissions", None) and m.guild_permissions.administrator
    def has_mod_permissions(m):
        return getattr(m, "guild_permissions", None) and (m.guild_permissions.manage_messages or m.guild_permissions.administrator)


def check_cleanup_permissions(ctx_or_interaction) -> bool:
    """Verify author/user has manage_messages or admin permissions."""
    author = getattr(ctx_or_interaction, "author", None) or getattr(ctx_or_interaction, "user", None)
    if not author:
        return False
    if is_bot_owner(author):
        return True
    if not isinstance(author, disnake.Member):
        return False
    if author.guild.owner_id == author.id:
        return True
    if author.guild_permissions.manage_messages or author.guild_permissions.administrator:
        return True
    return has_mod_permissions(author) or has_admin_permissions(author)


def is_snowflake(arg: str) -> bool:
    """Check if an argument is a Discord snowflake (15-21 digits)."""
    clean = re.sub(r"[<@!>]", "", arg)
    return clean.isdigit() and 15 <= len(clean) <= 21


class MockTarget:
    """Fallback representation for users who left the server."""
    def __init__(self, uid: int, name: Optional[str] = None):
        self.id = uid
        self.display_name = name or f"User {uid}"
        self.mention = f"<@{uid}>"


class ServerManagement(commands.Cog, name="Server Management"):
    """Server cleanup and administration tools."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._cleanup_locks = set()

    # ----------------------------------------------------------------------- #
    #                             Core Cleanup Engine                         #
    # ----------------------------------------------------------------------- #

    async def _execute_cleanup(
        self,
        channel: disnake.TextChannel,
        *,
        limit: int = 100,
        scan_limit: int = 1000,
        predicate=None,
        exclude_message_id: Optional[int] = None,
        delete_old_single: bool = False,
        max_old_deletes: int = 25,
    ) -> dict:
        """
        Execute filtered cleanup on a channel.
        Uses bulk-delete for messages <= 14 days old, and optional slow-delete
        for older messages when specifically requested for user purges.
        """
        now = datetime.now(timezone.utc)
        fourteen_days_ago = now - timedelta(days=14) + timedelta(seconds=10)

        bulk_to_delete = []
        old_to_delete = []
        scanned = 0

        async for message in channel.history(limit=scan_limit, oldest_first=False):
            scanned += 1
            if exclude_message_id and message.id == exclude_message_id:
                continue

            if predicate and not predicate(message):
                continue

            # Check age
            msg_created = message.created_at
            if msg_created.tzinfo is None:
                msg_created = msg_created.replace(tzinfo=timezone.utc)

            if msg_created > fourteen_days_ago:
                bulk_to_delete.append(message)
            else:
                if delete_old_single and len(old_to_delete) < max_old_deletes:
                    old_to_delete.append(message)

            if len(bulk_to_delete) + len(old_to_delete) >= limit:
                break

        total_deleted = 0
        failed_count = 0

        # Execute bulk deletes in chunks of 100
        for i in range(0, len(bulk_to_delete), 100):
            chunk = bulk_to_delete[i:i + 100]
            if len(chunk) >= 2:
                try:
                    await channel.delete_messages(chunk)
                    total_deleted += len(chunk)
                except (disnake.Forbidden, disnake.HTTPException):
                    for msg in chunk:
                        try:
                            await msg.delete()
                            total_deleted += 1
                            await asyncio.sleep(0.15)
                        except Exception:
                            failed_count += 1
            elif len(chunk) == 1:
                try:
                    await chunk[0].delete()
                    total_deleted += 1
                except Exception:
                    failed_count += 1
            await asyncio.sleep(0.3)

        # Execute slow deletes for old messages if requested
        for msg in old_to_delete:
            try:
                await msg.delete()
                total_deleted += 1
                await asyncio.sleep(0.35)
            except Exception:
                failed_count += 1

        return {
            "deleted": total_deleted,
            "scanned": scanned,
            "old_skipped": max(0, len(old_to_delete) - (len(old_to_delete) if delete_old_single else 0)),
            "failed": failed_count,
        }

    # ----------------------------------------------------------------------- #
    #                        Prefix Command: !clean / !clear                  #
    # ----------------------------------------------------------------------- #

    @commands.command(
        name="clean",
        aliases=["clear", "cleanup"],
        help="Clean messages from a channel, user, bots, links, or text."
    )
    @commands.guild_only()
    async def clean_prefix(self, ctx: commands.Context, *args):
        """
        Flexible server cleanup command:
          !clean <amount>
          !clean @user [amount|all]
          !clean <user_id> [amount|all]
          !clean bots [amount]
          !clean humans [amount]
          !clean links [amount]
          !clean images [amount]
          !clean text <phrase> [amount]
          !clean help
        """
        if not check_cleanup_permissions(ctx):
            return await ctx.send("❌ You need `Manage Messages` or `Administrator` permission to use cleanup tools.", delete_after=6)

        me = ctx.guild.me or ctx.guild.get_member(self.bot.user.id)
        if not me or not ctx.channel.permissions_for(me).manage_messages:
            return await ctx.send("❌ I need the `Manage Messages` permission in this channel to delete messages.", delete_after=8)

        # Delete command message to keep channel tidy
        cmd_msg_id = ctx.message.id if getattr(ctx, "message", None) else None
        if cmd_msg_id:
            try:
                await ctx.message.delete()
            except Exception:
                pass

        if not args or args[0].lower() in ["help", "--help", "-h"]:
            return await self._send_clean_help(ctx)

        first_arg = args[0].strip()
        second_arg = args[1].strip() if len(args) > 1 else None
        third_arg = args[2].strip() if len(args) > 2 else None

        # Lock channel to prevent overlapping purge runs
        lock_key = (ctx.guild.id, ctx.channel.id)
        if lock_key in self._cleanup_locks:
            return await ctx.send("⚠️ A cleanup is already running in this channel. Please wait a moment.", delete_after=5)
        self._cleanup_locks.add(lock_key)

        try:
            # --------------------------------------------------------------- #
            # 1. USER TARGETING (mention, ID/snowflake, or 'user @target')     #
            # --------------------------------------------------------------- #
            target_user = None
            amount_spec = None
            is_user_cleanup = False

            # Pattern: !clean all @user OR !clean all <user_id>
            if first_arg.lower() in ["all", "everything"] and second_arg:
                target_user = await self._resolve_target_user(ctx, second_arg)
                if target_user:
                    amount_spec = "all"
                    is_user_cleanup = True

            # Pattern: !clean user @user [amount|all]
            elif first_arg.lower() in ["user", "member"] and second_arg:
                target_user = await self._resolve_target_user(ctx, second_arg)
                amount_spec = third_arg
                is_user_cleanup = True

            # Pattern: !clean @user [amount|all]
            elif ctx.message.mentions:
                target_user = ctx.message.mentions[0]
                amount_spec = second_arg
                is_user_cleanup = True

            # Pattern: !clean <user_id> [amount|all] (where first_arg is a 15-21 digit snowflake)
            elif is_snowflake(first_arg):
                target_user = await self._resolve_target_user(ctx, first_arg)
                amount_spec = second_arg
                is_user_cleanup = True

            # If user was resolved, execute strictly user-filtered cleanup
            if is_user_cleanup and target_user is not None:
                is_all = bool(amount_spec and amount_spec.lower() in ["all", "everything", "*"])
                if is_all:
                    target_amount = 500
                    scan = 1000
                elif amount_spec and amount_spec.isdigit() and len(amount_spec) <= 4:
                    target_amount = max(1, min(int(amount_spec), 300))
                    scan = min(target_amount * 5, 1000)
                else:
                    target_amount = 100
                    scan = 500

                status_msg = await ctx.send(f"🔍 Searching channel to clean messages from **{target_user.display_name}**...")
                res = await self._execute_cleanup(
                    ctx.channel,
                    limit=target_amount,
                    scan_limit=scan,
                    predicate=lambda m: m.author.id == target_user.id,
                    exclude_message_id=cmd_msg_id,
                    delete_old_single=is_all,
                )
                try:
                    await status_msg.delete()
                except Exception:
                    pass

                return await self._send_result(
                    ctx,
                    f"🧹 Cleaned **{res['deleted']}** messages from {target_user.mention}."
                )

            # --------------------------------------------------------------- #
            # 2. PURE MESSAGE COUNT (!clean 25)                               #
            # Must be a small number (<= 4 digits) and NO target specified     #
            # --------------------------------------------------------------- #
            if first_arg.isdigit() and len(first_arg) <= 4 and second_arg is None:
                amount = max(1, min(int(first_arg), 500))
                res = await self._execute_cleanup(
                    ctx.channel,
                    limit=amount,
                    scan_limit=amount + 20,
                    exclude_message_id=cmd_msg_id,
                )
                return await self._send_result(ctx, f"🧹 Deleted **{res['deleted']}** messages.")

            # --------------------------------------------------------------- #
            # 3. FILTERED KEYWORDS (bots, humans, links, images, text)        #
            # --------------------------------------------------------------- #
            mode = first_arg.lower()
            amt = min(int(second_arg), 300) if (second_arg and second_arg.isdigit() and len(second_arg) <= 4) else 50

            if mode in ["bot", "bots"]:
                res = await self._execute_cleanup(
                    ctx.channel,
                    limit=amt,
                    scan_limit=amt * 3,
                    predicate=lambda m: m.author.bot,
                    exclude_message_id=cmd_msg_id,
                )
                return await self._send_result(ctx, f"🤖 Deleted **{res['deleted']}** bot messages.")

            if mode in ["human", "humans", "users"]:
                res = await self._execute_cleanup(
                    ctx.channel,
                    limit=amt,
                    scan_limit=amt * 2,
                    predicate=lambda m: not m.author.bot,
                    exclude_message_id=cmd_msg_id,
                )
                return await self._send_result(ctx, f"👤 Deleted **{res['deleted']}** human messages.")

            if mode in ["link", "links", "urls"]:
                link_regex = re.compile(r"https?://\S+|discord\.gg/\S+", re.IGNORECASE)
                res = await self._execute_cleanup(
                    ctx.channel,
                    limit=amt,
                    scan_limit=amt * 4,
                    predicate=lambda m: bool(link_regex.search(m.content)),
                    exclude_message_id=cmd_msg_id,
                )
                return await self._send_result(ctx, f"🔗 Deleted **{res['deleted']}** messages containing links.")

            if mode in ["image", "images", "file", "files", "attachments"]:
                res = await self._execute_cleanup(
                    ctx.channel,
                    limit=amt,
                    scan_limit=amt * 4,
                    predicate=lambda m: bool(m.attachments),
                    exclude_message_id=cmd_msg_id,
                )
                return await self._send_result(ctx, f"🖼️ Deleted **{res['deleted']}** messages with attachments.")

            if mode in ["embed", "embeds"]:
                res = await self._execute_cleanup(
                    ctx.channel,
                    limit=amt,
                    scan_limit=amt * 3,
                    predicate=lambda m: bool(m.embeds),
                    exclude_message_id=cmd_msg_id,
                )
                return await self._send_result(ctx, f"📋 Deleted **{res['deleted']}** messages with embeds.")

            if mode in ["text", "contains", "match"]:
                if len(args) < 2:
                    return await ctx.send("❌ Please specify the text to search and delete. Example: `!clean text spam`", delete_after=6)
                search_text = args[1].lower()
                text_amt = min(int(args[2]), 200) if (len(args) > 2 and args[2].isdigit() and len(args[2]) <= 4) else 50
                res = await self._execute_cleanup(
                    ctx.channel,
                    limit=text_amt,
                    scan_limit=text_amt * 4,
                    predicate=lambda m: search_text in m.content.lower(),
                    exclude_message_id=cmd_msg_id,
                )
                return await self._send_result(ctx, f"💬 Deleted **{res['deleted']}** messages containing `{search_text}`.")

            # Unknown argument -> show help
            return await self._send_clean_help(ctx)

        except Exception as e:
            return await ctx.send(f"❌ An error occurred while cleaning: {e}", delete_after=8)
        finally:
            self._cleanup_locks.discard(lock_key)

    # ----------------------------------------------------------------------- #
    #                             Slash Commands                              #
    # ----------------------------------------------------------------------- #

    @commands.slash_command(
        name="clean",
        description="Server Management cleanup tools to purge and filter messages."
    )
    async def clean_slash(self, interaction: disnake.ApplicationCommandInteraction):
        pass

    @clean_slash.sub_command(
        name="messages",
        description="Bulk delete a specified number of recent messages in this channel."
    )
    async def clean_messages_slash(
        self,
        interaction: disnake.ApplicationCommandInteraction,
        amount: int = commands.Param(default=10, ge=1, le=500, description="Number of messages to delete (1-500)")
    ):
        if not check_cleanup_permissions(interaction):
            return await interaction.response.send_message("❌ You need `Manage Messages` or `Administrator` permission.", ephemeral=True)

        me = interaction.guild.me or interaction.guild.get_member(self.bot.user.id)
        if not me or not interaction.channel.permissions_for(me).manage_messages:
            return await interaction.response.send_message("❌ I need `Manage Messages` permission in this channel.", ephemeral=True)

        await interaction.response.defer(ephemeral=True)
        res = await self._execute_cleanup(interaction.channel, limit=amount, scan_limit=amount + 20)
        await interaction.followup.send(f"🧹 Successfully deleted **{res['deleted']}** messages.", ephemeral=True)

    @clean_slash.sub_command(
        name="user",
        description="Clean messages sent by a specific user."
    )
    async def clean_user_slash(
        self,
        interaction: disnake.ApplicationCommandInteraction,
        member: disnake.Member = commands.Param(description="The user whose messages should be cleaned"),
        amount: int = commands.Param(default=100, ge=1, le=500, description="Maximum messages to delete from this user"),
        delete_all: bool = commands.Param(default=False, description="Scan full channel history to clean as many as possible")
    ):
        if not check_cleanup_permissions(interaction):
            return await interaction.response.send_message("❌ You need `Manage Messages` or `Administrator` permission.", ephemeral=True)

        me = interaction.guild.me or interaction.guild.get_member(self.bot.user.id)
        if not me or not interaction.channel.permissions_for(me).manage_messages:
            return await interaction.response.send_message("❌ I need `Manage Messages` permission in this channel.", ephemeral=True)

        await interaction.response.defer(ephemeral=True)
        scan = 1000 if delete_all else min(amount * 5, 1000)
        limit = 500 if delete_all else amount

        res = await self._execute_cleanup(
            interaction.channel,
            limit=limit,
            scan_limit=scan,
            predicate=lambda m: m.author.id == member.id,
            delete_old_single=delete_all,
        )
        await interaction.followup.send(f"🧹 Cleaned **{res['deleted']}** messages from {member.mention}.", ephemeral=True)

    @clean_slash.sub_command(
        name="bots",
        description="Clean messages sent by bots in this channel."
    )
    async def clean_bots_slash(
        self,
        interaction: disnake.ApplicationCommandInteraction,
        amount: int = commands.Param(default=50, ge=1, le=300, description="Max bot messages to delete")
    ):
        if not check_cleanup_permissions(interaction):
            return await interaction.response.send_message("❌ You need `Manage Messages` or `Administrator` permission.", ephemeral=True)

        me = interaction.guild.me or interaction.guild.get_member(self.bot.user.id)
        if not me or not interaction.channel.permissions_for(me).manage_messages:
            return await interaction.response.send_message("❌ I need `Manage Messages` permission in this channel.", ephemeral=True)

        await interaction.response.defer(ephemeral=True)
        res = await self._execute_cleanup(interaction.channel, limit=amount, scan_limit=amount * 3, predicate=lambda m: m.author.bot)
        await interaction.followup.send(f"🤖 Deleted **{res['deleted']}** bot messages.", ephemeral=True)

    @clean_slash.sub_command(
        name="links",
        description="Clean messages containing links/URLs."
    )
    async def clean_links_slash(
        self,
        interaction: disnake.ApplicationCommandInteraction,
        amount: int = commands.Param(default=50, ge=1, le=300, description="Max link messages to delete")
    ):
        if not check_cleanup_permissions(interaction):
            return await interaction.response.send_message("❌ You need `Manage Messages` or `Administrator` permission.", ephemeral=True)

        me = interaction.guild.me or interaction.guild.get_member(self.bot.user.id)
        if not me or not interaction.channel.permissions_for(me).manage_messages:
            return await interaction.response.send_message("❌ I need `Manage Messages` permission in this channel.", ephemeral=True)

        await interaction.response.defer(ephemeral=True)
        link_regex = re.compile(r"https?://\S+|discord\.gg/\S+", re.IGNORECASE)
        res = await self._execute_cleanup(interaction.channel, limit=amount, scan_limit=amount * 4, predicate=lambda m: bool(link_regex.search(m.content)))
        await interaction.followup.send(f"🔗 Deleted **{res['deleted']}** messages containing links.", ephemeral=True)

    @clean_slash.sub_command(
        name="attachments",
        description="Clean messages containing attachments or images."
    )
    async def clean_attachments_slash(
        self,
        interaction: disnake.ApplicationCommandInteraction,
        amount: int = commands.Param(default=50, ge=1, le=300, description="Max attachment messages to delete")
    ):
        if not check_cleanup_permissions(interaction):
            return await interaction.response.send_message("❌ You need `Manage Messages` or `Administrator` permission.", ephemeral=True)

        me = interaction.guild.me or interaction.guild.get_member(self.bot.user.id)
        if not me or not interaction.channel.permissions_for(me).manage_messages:
            return await interaction.response.send_message("❌ I need `Manage Messages` permission in this channel.", ephemeral=True)

        await interaction.response.defer(ephemeral=True)
        res = await self._execute_cleanup(interaction.channel, limit=amount, scan_limit=amount * 4, predicate=lambda m: bool(m.attachments))
        await interaction.followup.send(f"🖼️ Deleted **{res['deleted']}** messages with attachments.", ephemeral=True)

    @clean_slash.sub_command(
        name="text",
        description="Clean messages containing specific text or keywords."
    )
    async def clean_text_slash(
        self,
        interaction: disnake.ApplicationCommandInteraction,
        text: str = commands.Param(description="The word or phrase to match and delete"),
        amount: int = commands.Param(default=50, ge=1, le=200, description="Max matching messages to delete")
    ):
        if not check_cleanup_permissions(interaction):
            return await interaction.response.send_message("❌ You need `Manage Messages` or `Administrator` permission.", ephemeral=True)

        me = interaction.guild.me or interaction.guild.get_member(self.bot.user.id)
        if not me or not interaction.channel.permissions_for(me).manage_messages:
            return await interaction.response.send_message("❌ I need `Manage Messages` permission in this channel.", ephemeral=True)

        await interaction.response.defer(ephemeral=True)
        search_text = text.lower()
        res = await self._execute_cleanup(interaction.channel, limit=amount, scan_limit=amount * 4, predicate=lambda m: search_text in m.content.lower())
        await interaction.followup.send(f"💬 Deleted **{res['deleted']}** messages containing `{text}`.", ephemeral=True)

    # ----------------------------------------------------------------------- #
    #                               Helpers                                   #
    # ----------------------------------------------------------------------- #

    async def _resolve_target_user(self, ctx: commands.Context, arg: str) -> Optional[Union[disnake.Member, disnake.User, MockTarget]]:
        """Resolve a member or user from mention, ID, or username."""
        clean_id = re.sub(r"[<@!>]", "", arg)
        if clean_id.isdigit():
            uid = int(clean_id)
            member = ctx.guild.get_member(uid)
            if member:
                return member
            try:
                return await ctx.guild.fetch_member(uid)
            except Exception:
                pass
            try:
                return await self.bot.fetch_user(uid)
            except Exception:
                return MockTarget(uid)

        # Search by username / display name
        arg_lower = arg.lower()
        for m in ctx.guild.members:
            if m.name.lower() == arg_lower or (m.nick and m.nick.lower() == arg_lower) or (getattr(m, "global_name", None) and m.global_name.lower() == arg_lower):
                return m
        return None

    async def _send_result(self, ctx: commands.Context, message: str):
        """Send auto-deleting confirmation embed."""
        embed = disnake.Embed(
            description=message,
            color=disnake.Color.green(),
            timestamp=datetime.utcnow(),
        )
        embed.set_footer(text="Auto-clearing in 5s")
        try:
            return await ctx.send(embed=embed, delete_after=5)
        except Exception:
            return await ctx.send(message, delete_after=5)

    async def _send_clean_help(self, ctx: commands.Context):
        """Send formatted help guide for cleanup commands."""
        embed = disnake.Embed(
            title="🧹 Server Management — Cleanup Tools",
            description="Quick, powerful tools to clean messages and keep channels organized.",
            color=disnake.Color.blurple(),
        )
        embed.add_field(
            name="Targeted User Cleans",
            value=(
                "• `!clean @user [amount]` — Clean up to X messages from a user (default 100)\n"
                "• `!clean @user all` — Clean all recent messages from a user\n"
                "• `!clean <user_id> [amount|all]` — Target a user by their Discord ID\n"
                "• `/clean user` — Interactive slash command to clean a user"
            ),
            inline=False,
        )
        embed.add_field(
            name="General Bulk & Filter Cleans",
            value=(
                "• `!clean <amount>` — Bulk delete recent messages (e.g. `!clean 25`)\n"
                "• `!clean bots [amount]` — Delete bot messages\n"
                "• `!clean humans [amount]` — Delete human user messages\n"
                "• `!clean links [amount]` — Delete messages containing links\n"
                "• `!clean images [amount]` — Delete messages with pictures/files\n"
                "• `!clean text <phrase> [amount]` — Delete messages containing text"
            ),
            inline=False,
        )
        embed.set_footer(text="Aliases: !clean · !clear · !cleanup | Requires Manage Messages")
        return await ctx.send(embed=embed, delete_after=20)


def setup(bot: commands.Bot) -> None:
    bot.add_cog(ServerManagement(bot))
