
import disnake
from disnake.ext import commands
import json
import os
import sys
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
from utils.permissions import has_admin_permissions, has_mod_permissions

MODMAIL_CONFIG_PATH = os.path.join(os.path.dirname(__file__), "ModMailConfig.json")

def load_config():
    if not os.path.exists(MODMAIL_CONFIG_PATH):
        return {"guilds": {}}
    with open(MODMAIL_CONFIG_PATH, "r", encoding="utf-8") as f:
        return json.load(f)

def save_config(config):
    with open(MODMAIL_CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(config, f, indent=2)

def is_user_banned(guild_config, user_id):
    banned = guild_config.get("banned", [])
    return user_id in banned


class GuildSelectView(disnake.ui.View):
    """Shown in DMs when a user is in multiple servers with ModMail — lets them pick one."""

    def __init__(self, cog: "ModMail", guilds_list: list, original_message: disnake.Message):
        super().__init__(timeout=300)
        self.cog = cog
        self.guilds_list = guilds_list  # [(guild, cfg, channel_id), ...]
        self.original_message = original_message

        options = [
            disnake.SelectOption(
                label=guild.name[:100],
                value=str(guild.id),
                description=f"Contact staff in {guild.name}"[:100],
            )
            for guild, cfg, channel_id in guilds_list[:25]  # Discord max 25 options
        ]

        select = disnake.ui.Select(
            placeholder="Select which server to contact...",
            options=options,
            custom_id="mm_guild_select",
        )
        select.callback = self._on_select
        self.add_item(select)

    async def _on_select(self, interaction: disnake.Interaction):
        values = interaction.data.get("values", [])
        if not values:
            return
        guild_id = int(values[0])
        match = next(
            ((g, c, cid) for g, c, cid in self.guilds_list if g.id == guild_id), None
        )
        if not match:
            await interaction.response.send_message("Server not found.", ephemeral=True)
            return
        guild, cfg, modmail_channel_id = match
        await interaction.response.defer()
        await self.cog.create_modmail_ticket(self.original_message, guild, cfg, modmail_channel_id)
        await interaction.edit_original_response(
            embed=disnake.Embed(
                title="✅ Ticket Opened",
                description=(
                    f"Your message has been sent to the staff of **{guild.name}**!\n\n"
                    "Staff will reply here in your DMs. "
                    "Just send another message to add more info."
                ),
                color=disnake.Color.green(),
            ),
            view=None,
        )
        self.stop()

    async def on_timeout(self):
        self.stop()


class ModMail(commands.Cog):
    """
    ModMail cog: Users DM the bot to contact moderators.
    Creates a private thread/ticket in a modmail channel for staff to reply.
    """

    def __init__(self, bot):
        self.bot = bot
        self.config = load_config()

    def _has_admin_access(self, member) -> bool:
        return isinstance(member, disnake.Member) and has_admin_permissions(member)

    def _has_mod_access(self, member) -> bool:
        return isinstance(member, disnake.Member) and has_mod_permissions(member)

    def get_guild_config(self, guild_id):
        """Get or create config for a guild (used by write commands)."""
        gid = str(guild_id)
        if gid not in self.config["guilds"]:
            self.config["guilds"][gid] = {"modmail_channel": None, "tickets": {}, "banned": []}
            save_config(self.config)
        cfg = self.config["guilds"][gid]
        if "banned" not in cfg:
            cfg["banned"] = []
            save_config(self.config)
        return cfg

    def get_existing_guild_config(self, guild_id):
        """Return config only if it already exists — never auto-creates entries."""
        return self.config.get("guilds", {}).get(str(guild_id))

    def get_guild_from_channel(self, channel):
        if hasattr(channel, "parent") and channel.parent:
            parent = channel.parent
            if hasattr(parent, "guild"):
                return parent.guild
            for guild in self.bot.guilds:
                if parent.id in [c.id for c in guild.text_channels]:
                    return guild
        return None

    # ------------------------------------------------------------------ #
    #  Core ticket creation                                               #
    # ------------------------------------------------------------------ #

    async def create_modmail_ticket(
        self,
        message: disnake.Message,
        guild: disnake.Guild,
        cfg: dict,
        modmail_channel_id,
    ):
        """Create or continue a ModMail ticket for a given guild. Returns the thread or None."""
        modmail_channel = guild.get_channel(int(modmail_channel_id))
        if not modmail_channel:
            return None
        perms = modmail_channel.permissions_for(guild.me)
        if not perms.send_messages or not perms.create_public_threads:
            return None

        thread_name = f"ModMail | {message.author} ({message.author.id}) [G:{guild.id}]"
        thread = None
        try:
            active_threads = modmail_channel.threads
        except Exception:
            return None

        for t in active_threads:
            if t.name == thread_name:
                thread = t
                break

        new_thread = False
        if not thread:
            try:
                thread = await modmail_channel.create_thread(
                    name=thread_name, type=disnake.ChannelType.public_thread
                )
                new_thread = True
            except Exception:
                return None

        ticket_key = f"{guild.id}_{message.author.id}"
        cfg.setdefault("tickets", {})[ticket_key] = thread.id
        save_config(self.config)

        try:
            embed = disnake.Embed(
                description=message.content,
                color=disnake.Color.blurple(),
                timestamp=message.created_at,
            )
            embed.set_author(name=f"{message.author} (User)", icon_url=message.author.display_avatar.url)
            embed.set_footer(text=f"User ID: {message.author.id}")
            embed.add_field(name="Server", value=guild.name, inline=False)

            if new_thread and perms.manage_messages:
                view = disnake.ui.View()
                view.add_item(disnake.ui.Button(label="Close Ticket", style=disnake.ButtonStyle.danger, custom_id="close_modmail"))
                view.add_item(disnake.ui.Button(label="Ban from ModMail", style=disnake.ButtonStyle.secondary, custom_id="ban_modmail"))
                view.add_item(disnake.ui.Button(label="Escalate to Admin", style=disnake.ButtonStyle.primary, custom_id="escalate_modmail"))
                await thread.send(embed=embed, view=view)
            else:
                await thread.send(embed=embed)
        except Exception:
            pass

        if new_thread:
            try:
                joined = message.author.created_at.strftime('%Y-%m-%d')
                intro = disnake.Embed(
                    title="New ModMail Ticket",
                    description=(
                        f"**User:** {message.author} ({message.author.id})\n"
                        f"**Account Created:** {joined}\n"
                        f"**Server:** {guild.name}"
                    ),
                    color=disnake.Color.green(),
                    timestamp=message.created_at,
                )
                intro.set_thumbnail(url=message.author.display_avatar.url)
                await thread.send(embed=intro)
            except Exception:
                pass

        return thread

    # ------------------------------------------------------------------ #
    #  Commands                                                           #
    # ------------------------------------------------------------------ #

    @commands.slash_command(name="setmodmail", description="Set the modmail channel.")
    async def setmodmail(self, ctx, channel: disnake.TextChannel):
        if not self._has_admin_access(ctx.author):
            await ctx.send("You do not have permission to set the ModMail channel. (Admin or higher required)", ephemeral=True)
            return
        cfg = self.get_guild_config(ctx.guild.id)
        cfg["modmail_channel"] = channel.id
        save_config(self.config)
        await ctx.send(f"ModMail channel set to {channel.mention}.")

    @commands.slash_command(name="setmodmailadminrole", description="Set the admin role to ping for ModMail escalations.")
    async def setmodmailadminrole(self, ctx, role: disnake.Role):
        if not self._has_admin_access(ctx.author):
            await ctx.send("You do not have permission to set the ModMail admin role. (Admin or higher required)", ephemeral=True)
            return
        cfg = self.get_guild_config(ctx.guild.id)
        cfg["admin_role_id"] = role.id
        save_config(self.config)
        await ctx.send(f"ModMail escalation admin role set to {role.mention}.")

    @commands.slash_command(name="unbanmodmail", description="Unban a user from the ModMail system (Admin or higher)")
    async def unbanmodmail(self, ctx, user: disnake.User):
        if not self._has_admin_access(ctx.author):
            await ctx.send("You do not have permission to unban users from ModMail. (Admin or higher required)", ephemeral=True)
            return
        cfg = self.get_guild_config(ctx.guild.id)
        if not is_user_banned(cfg, user.id):
            await ctx.send(f"User {user.mention} is not banned from ModMail in this server.", ephemeral=True)
            return
        cfg["banned"].remove(user.id)
        save_config(self.config)
        await ctx.send(f"✅ User {user.mention} has been unbanned from ModMail in this server.", delete_after=10)

    @commands.slash_command(name="modmail_reply", description="Reply to the user in this ModMail thread (Mod or higher)")
    async def modmail_reply(self, ctx, *, message: str):
        if not self._has_mod_access(ctx.author):
            await ctx.send("You do not have permission to reply to ModMail. (Mod or higher required)", ephemeral=True)
            return
        if not isinstance(ctx.channel, disnake.Thread):
            await ctx.send("This command can only be used in a ModMail thread.", ephemeral=True)
            return
        if not ctx.channel.name.startswith("ModMail | "):
            await ctx.send("This is not a ModMail thread.", ephemeral=True)
            return
        try:
            if "[G:" in ctx.channel.name:
                user_id = int(ctx.channel.name.split("(")[-1].split(")")[0])
                guild_id = int(ctx.channel.name.split("[G:")[1].rstrip("]"))
            else:
                user_id = int(ctx.channel.name.split("(")[-1].rstrip(")"))
                guild = self.get_guild_from_channel(ctx.channel)
                guild_id = guild.id if guild else None
            user = self.bot.get_user(user_id)
        except Exception:
            user = None
            guild_id = None

        embed = disnake.Embed(
            description=message,
            color=disnake.Color.orange(),
            timestamp=ctx.message.created_at,
        )
        embed.set_author(name="🛟 Support", icon_url=ctx.author.display_avatar.url)
        embed.set_footer(text=f"Staff ID: {ctx.author.id}")
        await ctx.channel.send(embed=embed)

        if user:
            try:
                embed_dm = disnake.Embed(
                    title="Staff Reply",
                    description=message,
                    color=disnake.Color.orange(),
                    timestamp=ctx.message.created_at,
                )
                embed_dm.set_author(name="🛟 Support", icon_url=ctx.author.display_avatar.url)
                embed_dm.set_footer(text=f"Staff ID: {ctx.author.id}")
                if guild_id:
                    guild = self.bot.get_guild(guild_id)
                    if guild:
                        embed_dm.add_field(name="Server", value=guild.name, inline=False)
                await user.send(embed=embed_dm)
            except Exception:
                pass
        await ctx.message.delete()

    @commands.slash_command(name="closemodmail", description="Close a ModMail thread (Mod or higher)")
    async def closemodmail(self, ctx):
        if not self._has_mod_access(ctx.author):
            await ctx.send("You do not have permission to close ModMail threads. (Mod or higher required)", ephemeral=True)
            return
        if not isinstance(ctx.channel, disnake.Thread):
            await ctx.send("This command can only be used in a ModMail thread.", ephemeral=True)
            return
        if not ctx.channel.name.startswith("ModMail | "):
            await ctx.send("This is not a ModMail thread.", ephemeral=True)
            return
        try:
            if "[G:" in ctx.channel.name:
                user_id = int(ctx.channel.name.split("(")[-1].split(")")[0])
            else:
                user_id = int(ctx.channel.name.split("(")[-1].rstrip(")"))
            user = self.bot.get_user(user_id)
        except Exception:
            user = None

        await ctx.send("🔒 This ModMail thread has been closed.")
        if user:
            try:
                await user.send("🔒 Your ModMail ticket has been closed by the moderators. If you need further help, just send another message.")
            except Exception:
                pass
        await ctx.channel.edit(archived=True, locked=True)

    # ------------------------------------------------------------------ #
    #  Event listeners                                                    #
    # ------------------------------------------------------------------ #

    async def relay_staff_reply(self, message):
        if not isinstance(message.channel, disnake.Thread):
            return
        if not message.channel.name.startswith("ModMail | "):
            return
        if message.author.bot:
            return
        try:
            if "[G:" in message.channel.name:
                user_id = int(message.channel.name.split("(")[-1].split(")")[0])
                guild_id = int(message.channel.name.split("[G:")[1].rstrip("]"))
            else:
                user_id = int(message.channel.name.split("(")[-1].rstrip(")"))
                guild = self.get_guild_from_channel(message.channel)
                guild_id = guild.id if guild else None
            user = self.bot.get_user(user_id)
        except Exception:
            user = None
            guild_id = None

        if user:
            try:
                embed = disnake.Embed(
                    title="Staff Reply",
                    description=message.content,
                    color=disnake.Color.orange(),
                    timestamp=message.created_at,
                )
                embed.set_author(name="🛟 Support", icon_url=message.author.display_avatar.url)
                embed.set_footer(text=f"Staff ID: {message.author.id}")
                if guild_id:
                    guild = self.bot.get_guild(guild_id)
                    if guild:
                        embed.add_field(name="Server", value=guild.name, inline=False)
                await user.send(embed=embed)
            except Exception:
                pass

    @commands.Cog.listener()
    async def on_message(self, message):
        if message.author.bot:
            return

        if isinstance(message.channel, disnake.DMChannel):
            user_guilds = []
            for guild in self.bot.guilds:
                member = guild.get_member(message.author.id)
                if not member:
                    continue
                # Only check existing configs — never auto-create entries
                guild_cfg = self.config.get("guilds", {}).get(str(guild.id))
                if not guild_cfg:
                    continue
                modmail_channel_id = guild_cfg.get("modmail_channel")
                if not modmail_channel_id:
                    continue
                if is_user_banned(guild_cfg, message.author.id):
                    continue
                user_guilds.append((guild, guild_cfg, modmail_channel_id))

            if not user_guilds:
                return

            if len(user_guilds) == 1:
                guild, cfg, modmail_channel_id = user_guilds[0]
                thread = await self.create_modmail_ticket(message, guild, cfg, modmail_channel_id)
                if thread:
                    try:
                        embed = disnake.Embed(
                            title="ModMail Ticket Opened",
                            description=(
                                "✅ Your message has been sent to the moderators!\n\n"
                                "Staff will reply here in your DMs as soon as possible.\n"
                                "Just send another message to add more info."
                            ),
                            color=disnake.Color.green(),
                            timestamp=message.created_at,
                        )
                        embed.set_author(name=str(message.author), icon_url=message.author.display_avatar.url)
                        embed.set_footer(text=f"User ID: {message.author.id}")
                        await message.author.send(embed=embed)
                    except Exception:
                        pass
            else:
                # Multiple servers with ModMail — ask the user to pick one
                embed = disnake.Embed(
                    title="📬 Which server do you want to contact?",
                    description=(
                        "You're in **multiple servers** that have ModMail enabled.\n"
                        "Please select which staff team you'd like to reach:"
                    ),
                    color=disnake.Color.blurple(),
                )
                for guild, _cfg, _cid in user_guilds[:25]:
                    embed.add_field(name=guild.name, value="​", inline=True)
                view = GuildSelectView(self, user_guilds, message)
                try:
                    await message.author.send(embed=embed, view=view)
                except Exception:
                    pass

        await self.relay_staff_reply(message)

    @commands.Cog.listener()
    async def on_interaction(self, interaction: disnake.Interaction):
        if interaction.type.name != "component":
            return
        cid = interaction.data.get("custom_id")

        if cid == "close_modmail":
            if not self._has_mod_access(interaction.user):
                await interaction.response.send_message("You do not have permission to close this ticket. (Mod or higher required)", ephemeral=True)
                return
            await interaction.channel.edit(archived=True, locked=True)
            await interaction.response.send_message("🔒 This ModMail thread has been closed.")
            try:
                if interaction.channel.name.startswith("ModMail | "):
                    user_id = int(interaction.channel.name.split("(")[-1].split(")")[0])
                    user = self.bot.get_user(user_id)
                    if user:
                        await user.send("🔒 Your ModMail ticket has been closed by the moderators. If you need further help, just send another message.")
            except Exception:
                pass

        elif cid == "ban_modmail":
            if not self._has_admin_access(interaction.user):
                await interaction.response.send_message("You do not have permission to ban users from ModMail. (Admin or higher required)", ephemeral=True)
                return
            if not interaction.channel.name.startswith("ModMail | "):
                await interaction.response.send_message("This is not a ModMail thread.", ephemeral=True)
                return
            try:
                if "[G:" in interaction.channel.name:
                    user_id = int(interaction.channel.name.split("(")[-1].split(")")[0])
                    guild_id = int(interaction.channel.name.split("[G:")[1].rstrip("]"))
                else:
                    user_id = int(interaction.channel.name.split("(")[-1].rstrip(")"))
                    guild = self.get_guild_from_channel(interaction.channel)
                    guild_id = guild.id if guild else None

                if guild_id is None:
                    await interaction.response.send_message("Could not determine the server for this ticket.", ephemeral=True)
                    return

                cfg = self.get_guild_config(guild_id)
                banned = cfg.get("banned", [])
                if user_id not in banned:
                    cfg["banned"] = banned + [user_id]
                    save_config(self.config)
                    await interaction.response.send_message(f"🚫 User <@{user_id}> has been banned from ModMail in this server.")
                else:
                    await interaction.response.send_message(f"User <@{user_id}> is already banned from ModMail in this server.", ephemeral=True)
            except Exception as e:
                await interaction.response.send_message(f"Error: {str(e)}", ephemeral=True)

        elif cid == "escalate_modmail":
            if not self._has_mod_access(interaction.user):
                await interaction.response.send_message("You do not have permission to escalate ModMail tickets. (Mod or higher required)", ephemeral=True)
                return
            guild = self.get_guild_from_channel(interaction.channel)
            admin_role_id = None
            if guild:
                cfg = self.get_guild_config(guild.id)
                admin_role_id = cfg.get("admin_role_id")

            if admin_role_id and guild:
                await interaction.channel.send(f"🚨 Escalation: <@&{admin_role_id}> — This ticket needs admin attention in {guild.name}!")
                await interaction.response.send_message("🚨 Ticket escalated and admin notified.", ephemeral=True)
            elif guild:
                await interaction.response.send_message("No admin role configured for this server. Use /setmodmailadminrole.", ephemeral=True)
            else:
                await interaction.response.send_message("Could not determine the server for this ticket.", ephemeral=True)


def setup(bot):
    bot.add_cog(ModMail(bot))
