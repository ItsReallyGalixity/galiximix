# Administration.py
import disnake
from utils.disnake_modal import DiscordStyleModal
import os
import sys
import json
import asyncio
from datetime import datetime, timedelta, timezone
from typing import Union, Optional
import re

from disnake.ext import commands


from disnake import ui



# --------------------------------------------------------------------------- #
# Add the parent directory to the path so we can import utils.permissions   #
# --------------------------------------------------------------------------- #
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from utils.permissions import is_admin, check_admin_interaction, is_bot_owner


DEFAULT_ADMIN_CONFIG = {
    "admin_roles": [],
    "mod_roles": [],
    "log_channel": None,
    "shadowban_text_channel": None,
    "shadowban_voice_channel": None,
}


def _normalize_admin_config(config: dict) -> dict:
    normalized = dict(DEFAULT_ADMIN_CONFIG)
    if isinstance(config, dict):
        normalized.update(config)

    normalized["admin_roles"] = [
        int(role_id) for role_id in normalized.get("admin_roles", []) if str(role_id).isdigit()
    ]
    normalized["mod_roles"] = [
        int(role_id) for role_id in normalized.get("mod_roles", []) if str(role_id).isdigit()
    ]
    return normalized


# --------------------------------------------------------------------------- #
#                         Helper modal classes                               #
# --------------------------------------------------------------------------- #

class KickModal(DiscordStyleModal, title="Kick a Member"):
    member = ui.TextInput(
        label="Member",
        placeholder="Mention or ID (e.g. @User or 123456789012345678)",
        style=disnake.TextInputStyle.short,
    )
    reason = ui.TextInput(
        label="Reason",
        placeholder="Why are you kicking this member?",
        style=disnake.TextInputStyle.paragraph,
        required=False,
        max_length=400,
    )

    def __init__(self, cog: "Administration"):
        super().__init__()
        self.cog = cog

    async def on_submit(self, interaction:
        disnake.Interaction):
        await self._handle_action(interaction, action="kick")

    async def _handle_action(self, interaction:
        disnake.Interaction, *, action: str):
        """Common kicker for kick/ban/timeout – here only used for kick."""
        guild = interaction.guild
        if not guild:
            return
        
        member = await self.cog._resolve_member(guild, self.member.value)

        if member is None:
            return await interaction.response.send_message(
                f"❌ I couldn't find a member matching `{self.member.value}`.", ephemeral=True
            )

        # ---------- permission / hierarchy checks ----------
        if (
            interaction.user.top_role <= member.top_role
            and interaction.user != guild.owner
        ):
            return await interaction.response.send_message(
                "❌ You cannot kick someone with a higher or equal role!", ephemeral=True
            )
        if member == guild.owner:
            return await interaction.response.send_message(
                "❌ You cannot kick the server owner!", ephemeral=True
            )
        if member == self.cog.bot.user:
            return await interaction.response.send_message(
                "❌ I cannot kick myself!", ephemeral=True
            )

        reason = self.reason.value or "No reason provided"

        # --------- try to DM the member ----------
        try:
            await member.send(
                f"You have been **kicked** from **{guild.name}**.\nReason: {reason}"
            )
        except Exception:
            pass  # ignore DM failures

        # --------- actually kick ----------
        await member.kick(reason=f"{interaction.user}: {reason}")

        # --------- embed feedback ----------
        embed = disnake.Embed(
            title="✅ Member Kicked",
            description=f"{member.mention} has been kicked from the server.",
            color=disnake.Color.orange(),
            timestamp=datetime.utcnow(),
        )
        embed.add_field(name="Reason", value=reason)
        embed.set_footer(text=f"Kicked by {interaction.user}")

        await interaction.response.send_message(embed=embed)
        await self.cog.log_action(guild, "Member Kicked", interaction.user, member, reason)


class BanModal(DiscordStyleModal, title="Ban a Member"):
    member = ui.TextInput(
        label="Member",
        placeholder="Mention or ID (e.g. @User or 123456789012345678)",
        style=disnake.TextInputStyle.short,
    )
    delete_days = ui.TextInput(
        label="Delete recent messages (0‑7)",
        placeholder="How many days of messages to delete? (default 0)",
        style=disnake.TextInputStyle.short,
        required=False,
        max_length=1,
    )
    reason = ui.TextInput(
        label="Reason",
        placeholder="Why are you banning this member?",
        style=disnake.TextInputStyle.paragraph,
        required=False,
        max_length=400,
    )

    def __init__(self, cog: "Administration"):
        super().__init__()
        self.cog = cog

    async def on_submit(self, interaction:
        disnake.Interaction):
        guild = interaction.guild
        if not guild:
            return

        member = await self.cog._resolve_member(guild, self.member.value)

        if member is None:
            return await interaction.response.send_message(
                f"❌ Could not find a member matching `{self.member.value}`.", ephemeral=True
            )

        # ---------- Hierarchy / permission ----------
        if (
            interaction.user.top_role <= member.top_role
            and interaction.user != guild.owner
        ):
            return await interaction.response.send_message(
                "❌ You cannot ban someone with a higher or equal role!", ephemeral=True
            )
        if member == guild.owner:
            return await interaction.response.send_message(
                "❌ You cannot ban the server owner!", ephemeral=True
            )
        if member == self.cog.bot.user:
            return await interaction.response.send_message(
                "❌ I cannot ban myself!", ephemeral=True
            )

        # --------- delete days handling ----------
        try:
            delete_days = int(self.delete_days.value or 0)
        except ValueError:
            delete_days = 0

        if not (0 <= delete_days <= 7):
            return await interaction.response.send_message(
                "❌ Delete days must be between 0 and 7.", ephemeral=True
            )

        reason = self.reason.value or "No reason provided"

        # --------- DM ----------
        try:
            await member.send(
                f"You have been **banned** from **{guild.name}**.\nReason: {reason}"
            )
        except Exception:
            pass

        # --------- Ban ----------
        await member.ban(
            reason=f"{interaction.user}: {reason}",
            delete_message_days=delete_days,
        )

        # --------- embed ----------
        embed = disnake.Embed(
            title="🔨 Member Banned",
            description=f"{member.mention} has been banned from the server.",
            color=disnake.Color.red(),
            timestamp=datetime.utcnow(),
        )
        embed.add_field(name="Reason", value=reason)
        embed.add_field(name="Messages Deleted", value=f"{delete_days} day(s)")
        embed.set_footer(text=f"Banned by {interaction.user}")

        await interaction.response.send_message(embed=embed)
        await self.cog.log_action(guild, "Member Banned", interaction.user, member, reason)


class UnbanModal(DiscordStyleModal, title="Un‑ban a User"):
    user_id = ui.TextInput(
        label="User ID",
        placeholder="Enter the disnake ID of the user you want to un‑ban",
        style=disnake.TextInputStyle.short,
    )
    reason = ui.TextInput(
        label="Reason",
        placeholder="Why are you un‑banning this user?",
        style=disnake.TextInputStyle.paragraph,
        required=False,
        max_length=400,
    )

    def __init__(self, cog: "Administration"):
        super().__init__()
        self.cog = cog

    async def on_submit(self, interaction:
        disnake.Interaction):
        guild = interaction.guild
        try:
            uid = int(self.user_id.value.strip())
        except ValueError:
            return await interaction.response.send_message(
                "❌ Invalid user ID.", ephemeral=True
            )

        try:
            user = await self.cog.bot.fetch_user(uid)
        except Exception:
            return await interaction.response.send_message(
                "❌ Could not fetch a user with that ID.", ephemeral=True
            )

        # Check if actually banned
        ban_entry = await guild.fetch_ban(user)
        if not ban_entry:
            return await interaction.response.send_message(
                f"❌ User **{user}** is not banned.", ephemeral=True
            )

        reason = self.reason.value or "No reason provided"
        await guild.unban(user, reason=f"{interaction.user}: {reason}")

        embed = disnake.Embed(
            title="✅ User Unbanned",
            description=f"**{user}** (`{user.id}`) has been unbanned.",
            color=disnake.Color.green(),
            timestamp=datetime.utcnow(),
        )
        embed.add_field(name="Reason", value=reason)
        embed.set_footer(text=f"Unbanned by {interaction.user}")

        await interaction.response.send_message(embed=embed)
        await self.cog.log_action(guild, "User Unbanned", interaction.user, str(user), reason)


class TimeoutModal(DiscordStyleModal, title="Timeout a Member"):
    member = ui.TextInput(
        label="Member",
        placeholder="Mention or ID (e.g. @User or 123456789012345678)",
        style=disnake.TextInputStyle.short,
    )
    duration = ui.TextInput(
        label="Duration",
        placeholder="e.g. 10m, 1h, 2d (max 28d)",
        style=disnake.TextInputStyle.short,
    )
    reason = ui.TextInput(
        label="Reason",
        placeholder="Why are you timing out this member?",
        style=disnake.TextInputStyle.paragraph,
        required=False,
        max_length=400,
    )

    def __init__(self, cog: "Administration"):
        super().__init__()
        self.cog = cog

    async def on_submit(self, interaction:
        disnake.Interaction):
        guild = interaction.guild
        if not guild:
            return

        member = await self.cog._resolve_member(guild, self.member.value)

        if member is None:
            return await interaction.response.send_message(
                f"❌ Could not find a member matching `{self.member.value}`.", ephemeral=True
            )

        # ---------- hierarchy ----------
        if (
            interaction.user.top_role <= member.top_role
            and interaction.user != guild.owner
        ):
            return await interaction.response.send_message(
                "❌ You cannot timeout someone with a higher or equal role!", ephemeral=True
            )
        if member == guild.owner:
            return await interaction.response.send_message(
                "❌ You cannot timeout the server owner!", ephemeral=True
            )
        if member == self.cog.bot.user:
            return await interaction.response.send_message(
                "❌ I cannot timeout myself!", ephemeral=True
            )

        # ---------- duration parsing ----------
        dur_str = self.duration.value.strip().lower()
        time_map = {"s": 1, "m": 60, "h": 3600, "d": 86400}
        try:
            unit = dur_str[-1]
            amount = int(dur_str[:-1])
            seconds = amount * time_map[unit]
        except Exception:
            return await interaction.response.send_message(
                "❌ Invalid duration format! Use e.g. `10m`, `1h`, `2d`.", ephemeral=True
            )

        if seconds > 28 * 86400:  # 28 days max
            return await interaction.response.send_message(
                "❌ Timeout cannot be longer than 28 days.", ephemeral=True
            )

        timeout_until = datetime.utcnow() + timedelta(seconds=seconds)

        reason = self.reason.value or "No reason provided"

        await member.timeout(until=timeout_until, reason=f"{interaction.user}: {reason}")

        embed = disnake.Embed(
            title="⏰ Member Timed Out",
            description=f"{member.mention} has been timed out.",
            color=disnake.Color.orange(),
            timestamp=datetime.utcnow(),
        )
        embed.add_field(name="Duration", value=self.duration.value, inline=True)
        embed.add_field(
            name="Until",
            value=f"<t:{int(timeout_until.timestamp())}:F>",
            inline=True,
        )
        embed.add_field(name="Reason", value=reason, inline=False)
        embed.set_footer(text=f"Timed out by {interaction.user}")

        await interaction.response.send_message(embed=embed)
        await self.cog.log_action(
            guild,
            "Member Timed Out",
            interaction.user,
            member,
            reason,
            duration=self.duration.value
        )


class UntimeoutModal(DiscordStyleModal, title="Remove Timeout"):
    member = ui.TextInput(
        label="Member",
        placeholder="Mention or ID of the timed‑out member",
        style=disnake.TextInputStyle.short,
    )
    reason = ui.TextInput(
        label="Reason",
        placeholder="Why are you removing the timeout?",
        style=disnake.TextInputStyle.paragraph,
        required=False,
        max_length=400,
    )

    def __init__(self, cog: "Administration"):
        super().__init__()
        self.cog = cog

    async def on_submit(self, interaction:
        disnake.Interaction):
        guild = interaction.guild
        if not guild:
            return

        member = await self.cog._resolve_member(guild, self.member.value)

        if member is None:
            return await interaction.response.send_message(
                f"❌ Could not find a member matching `{self.member.value}`.", ephemeral=True
            )

        if not member.is_timed_out():
            return await interaction.response.send_message(
                f"❌ {member.mention} is not timed out.", ephemeral=True
            )

        reason = self.reason.value or "No reason provided"
        await member.timeout(until=None, reason=f"{interaction.user}: {reason}")

        embed = disnake.Embed(
            title="✅ Timeout Removed",
            description=f"{member.mention} is no longer timed out.",
            color=disnake.Color.green(),
            timestamp=datetime.utcnow(),
        )
        embed.add_field(name="Reason", value=reason)
        embed.set_footer(text=f"Removed by {interaction.user}")

        await interaction.response.send_message(embed=embed)
        await self.cog.log_action(guild, "Timeout Removed", interaction.user, member, reason)


class ShadowBanModal(DiscordStyleModal, title="Shadow Ban a Member"):
    member = ui.TextInput(
        label="Member",
        placeholder="Mention or ID (e.g. @User or 123456789012345678)",
        style=disnake.TextInputStyle.short,
    )
    reason = ui.TextInput(
        label="Reason",
        placeholder="Why are you shadow banning this member?",
        style=disnake.TextInputStyle.paragraph,
        required=False,
        max_length=400,
    )

    def __init__(self, cog: "Administration"):
        super().__init__()
        self.cog = cog

    async def on_submit(self, interaction:
        disnake.Interaction):
        guild = interaction.guild
        if not guild:
            return

        member = await self.cog._resolve_member(guild, self.member.value)

        if member is None:
            return await interaction.response.send_message(
                f"❌ Could not find a member matching `{self.member.value}`.", ephemeral=True
            )

        # ---------- Hierarchy checks ----------
        if (
            interaction.user.top_role <= member.top_role
            and interaction.user != guild.owner
        ):
            return await interaction.response.send_message(
                "❌ You cannot shadow ban someone with a higher or equal role!", ephemeral=True
            )
        if member == guild.owner:
            return await interaction.response.send_message(
                "❌ You cannot shadow ban the server owner!", ephemeral=True
            )
        if member == self.cog.bot.user:
            return await interaction.response.send_message(
                "❌ I cannot shadow ban myself!", ephemeral=True
            )

        reason = self.reason.value or "No reason provided"

        # Get or create shadow ban role
        shadow_role = await self.cog.get_or_create_shadow_role(guild)
        
        # Apply shadow ban
        await member.add_roles(shadow_role, reason=f"{interaction.user}: {reason}")

        embed = disnake.Embed(
            title="👻 Member Shadow Banned",
            description=f"{member.mention} has been shadow banned.\nThey can only see configured shadow ban channels.",
            color=disnake.Color.dark_gray(),
            timestamp=datetime.utcnow(),
        )
        embed.add_field(name="Reason", value=reason)
        embed.set_footer(text=f"Shadow banned by {interaction.user}")

        await interaction.response.send_message(embed=embed)
        await self.cog.log_action(guild, "Member Shadow Banned", interaction.user, member, reason)


class UnshadowBanModal(DiscordStyleModal, title="Remove Shadow Ban"):
    member = ui.TextInput(
        label="Member",
        placeholder="Mention or ID of the shadow banned member",
        style=disnake.TextInputStyle.short,
    )
    reason = ui.TextInput(
        label="Reason",
        placeholder="Why are you removing the shadow ban?",
        style=disnake.TextInputStyle.paragraph,
        required=False,
        max_length=400,
    )

    def __init__(self, cog: "Administration"):
        super().__init__()
        self.cog = cog

    async def on_submit(self, interaction:
        disnake.Interaction):
        guild = interaction.guild
        if not guild:
            return

        member = await self.cog._resolve_member(guild, self.member.value)

        if member is None:
            return await interaction.response.send_message(
                f"❌ Could not find a member matching `{self.member.value}`.", ephemeral=True
            )

        # Check if shadow ban role exists
        shadow_role = disnake.utils.get(guild.roles, name="Shadow Banned")
        if not shadow_role or shadow_role not in member.roles:
            return await interaction.response.send_message(
                f"❌ {member.mention} is not shadow banned.", ephemeral=True
            )

        reason = self.reason.value or "No reason provided"
        await member.remove_roles(shadow_role, reason=f"{interaction.user}: {reason}")

        embed = disnake.Embed(
            title="✅ Shadow Ban Removed",
            description=f"{member.mention} is no longer shadow banned.",
            color=disnake.Color.green(),
            timestamp=datetime.utcnow(),
        )
        embed.add_field(name="Reason", value=reason)
        embed.set_footer(text=f"Removed by {interaction.user}")

        await interaction.response.send_message(embed=embed)
        await self.cog.log_action(guild, "Shadow Ban Removed", interaction.user, member, reason)


# --------------------------------------------------------------------------- #
#                     Request Ban Modal (for moderators)                      #
# --------------------------------------------------------------------------- #

class RequestBanModal(DiscordStyleModal, title="Request Ban from Admins"):
    member = ui.TextInput(
        label="User to Ban",
        placeholder="Mention, ID, or username",
        style=disnake.TextInputStyle.short,
    )
    reason = ui.TextInput(
        label="Reason for Ban Request",
        placeholder="Why should this user be banned?",
        style=disnake.TextInputStyle.paragraph,
    )

    def __init__(self, cog: "Administration"):
        super().__init__()
        self.cog = cog

    async def on_submit(self, interaction:
        disnake.Interaction):
        guild = interaction.guild
        if not guild:
            return

        member = await self.cog._resolve_member(guild, self.member.value)
        if member is None:
            return await interaction.response.send_message(
                f"❌ Could not find a member matching `{self.member.value}`.", ephemeral=True
            )

        reason = self.reason.value or "No reason provided"
        
        # Get admin config to find log channel
        config = self.cog.get_admin_config(guild.id)
        log_channel_id = config.get("log_channel")
        
        if not log_channel_id:
            return await interaction.response.send_message(
                "❌ No log channel configured. Admins cannot receive this request. Ask an admin to use `/adminconfig` to set up a log channel.",
                ephemeral=True
            )
        
        log_channel = guild.get_channel(log_channel_id)
        if not log_channel:
            return await interaction.response.send_message(
                "❌ Log channel not found. Ask an admin to reconfigure it.",
                ephemeral=True
            )

        # Create request embed
        embed = disnake.Embed(
            title="🚨 Ban Request",
            description=f"{interaction.user.mention} has requested a ban for {member.mention}",
            color=disnake.Color.red(),
            timestamp=datetime.utcnow(),
        )
        embed.add_field(name="Target User", value=f"{member.mention} (`{member.id}`)", inline=False)
        embed.add_field(name="Requested By", value=f"{interaction.user.mention} ({interaction.user})", inline=False)
        embed.add_field(name="Reason", value=reason, inline=False)
        embed.set_footer(text="Use /admin to ban this user if approved")

        await log_channel.send(embed=embed)
        
        await interaction.response.send_message(
            f"✅ Ban request for {member.mention} has been sent to admins in {log_channel.mention}!",
            ephemeral=True
        )


# --------------------------------------------------------------------------- #
#                     Request Shadow Ban Modal (for moderators)               #
# --------------------------------------------------------------------------- #

class RequestShadowBanModal(DiscordStyleModal, title="Request Shadow Ban from Admins"):
    member = ui.TextInput(
        label="User to Shadow Ban",
        placeholder="Mention, ID, or username",
        style=disnake.TextInputStyle.short,
    )
    reason = ui.TextInput(
        label="Reason for Shadow Ban Request",
        placeholder="Why should this user be shadow banned?",
        style=disnake.TextInputStyle.paragraph,
    )

    def __init__(self, cog: "Administration"):
        super().__init__()
        self.cog = cog

    async def on_submit(self, interaction:
        disnake.Interaction):
        guild = interaction.guild
        if not guild:
            return

        member = await self.cog._resolve_member(guild, self.member.value)
        if member is None:
            return await interaction.response.send_message(
                f"❌ Could not find a member matching `{self.member.value}`.", ephemeral=True
            )

        reason = self.reason.value or "No reason provided"
        
        # Get admin config to find log channel
        config = self.cog.get_admin_config(guild.id)
        log_channel_id = config.get("log_channel")
        
        if not log_channel_id:
            return await interaction.response.send_message(
                "❌ No log channel configured. Admins cannot receive this request. Ask an admin to use `/adminconfig` to set up a log channel.",
                ephemeral=True
            )
        
        log_channel = guild.get_channel(log_channel_id)
        if not log_channel:
            return await interaction.response.send_message(
                "❌ Log channel not found. Ask an admin to reconfigure it.",
                ephemeral=True
            )

        # Create request embed
        embed = disnake.Embed(
            title="👻 Shadow Ban Request",
            description=f"{interaction.user.mention} has requested a shadow ban for {member.mention}",
            color=disnake.Color.dark_gray(),
            timestamp=datetime.utcnow(),
        )
        embed.add_field(name="Target User", value=f"{member.mention} (`{member.id}`)", inline=False)
        embed.add_field(name="Requested By", value=f"{interaction.user.mention} ({interaction.user})", inline=False)
        embed.add_field(name="Reason", value=reason, inline=False)
        embed.set_footer(text="Use /admin to shadow ban this user if approved")

        await log_channel.send(embed=embed)
        
        await interaction.response.send_message(
            f"✅ Shadow ban request for {member.mention} has been sent to admins in {log_channel.mention}!",
            ephemeral=True
        )


# --------------------------------------------------------------------------- #
#                     User History Modal                                      #
# --------------------------------------------------------------------------- #

class UserHistoryModal(DiscordStyleModal, title="View User History"):
    user_input = ui.TextInput(
        label="User",
        placeholder="Mention, ID, or username",
        style=disnake.TextInputStyle.short,
    )

    def __init__(self, cog: "Administration"):
        super().__init__()
        self.cog = cog

    async def on_submit(self, interaction:
        disnake.Interaction):
        guild = interaction.guild
        if not guild:
            return

        # Try to resolve user
        user = await self.cog._resolve_member(guild, self.user_input.value)
        
        if user is None:
            # Try to get from ban list
            try:
                user_input = self.user_input.value.strip()
                if user_input.startswith("<@") and user_input.endswith(">"):
                    user_input = user_input.replace("<@", "").replace("!", "").replace(">", "")
                
                if user_input.isdigit():
                    user = await self.cog.bot.fetch_user(int(user_input))
            except:
                pass
        
        if user is None:
            return await interaction.response.send_message(
                f"❌ Could not find user matching `{self.user_input.value}`.", ephemeral=True
            )

        # Get all cases for this user
        cases = self.cog.get_user_cases(guild.id, user.id)
        
        if not cases:
            return await interaction.response.send_message(
                f"✅ No moderation history found for {user.mention}.", ephemeral=True
            )

        # Build embed with case history
        embed = disnake.Embed(
            title=f"📋 Moderation History",
            description=f"History for {user.mention} (`{user.id}`)\n**Total Cases: {len(cases)}**",
            color=disnake.Color.blue(),
            timestamp=datetime.utcnow()
        )
        
        # Show most recent 10 cases
        recent_cases = sorted(cases, key=lambda c: c.get("case_id", 0), reverse=True)[:10]
        
        for case in recent_cases:
            case_id = case.get("case_id", "N/A")
            action = case.get("action", "Unknown")
            moderator_name = case.get("moderator_name", "Unknown")
            reason = case.get("reason", "No reason")
            timestamp = case.get("timestamp", "")
            duration = case.get("duration", "")
            
            # Parse timestamp
            try:
                dt = datetime.fromisoformat(timestamp)
                time_str = f"<t:{int(dt.timestamp())}:R>"
            except:
                time_str = "Unknown"
            
            value_lines = [
                f"**Moderator:** {moderator_name}",
                f"**Reason:** {reason}",
                f"**Time:** {time_str}"
            ]
            
            if duration:
                value_lines.append(f"**Duration:** {duration}")
            
            embed.add_field(
                name=f"Case #{case_id} • {action}",
                value="\n".join(value_lines),
                inline=False
            )
        
        if len(cases) > 10:
            embed.set_footer(text=f"Showing 10 most recent cases out of {len(cases)} total")
        
        await interaction.response.send_message(embed=embed, ephemeral=True)


# --------------------------------------------------------------------------- #
#                     Active Punishments View                                 #
# --------------------------------------------------------------------------- #

class ActivePunishmentsView(ui.View):
    """View for managing active punishments (mods can only remove timeouts and shadow bans)."""
    
    def __init__(self, cog: "Administration", active_punishments: dict, guild: disnake.Guild):
        super().__init__(timeout=180)
        self.cog = cog
        self.active_punishments = active_punishments
        self.guild = guild
    
    @ui.button(label="Remove Timeout", style=disnake.ButtonStyle.primary, emoji="⏰", row=0)
    async def untimeout_user_btn(self, button: ui.Button, interaction: disnake.Interaction):
        await interaction.response.send_modal(UntimeoutModal(self.cog))
    
    @ui.button(label="Remove Shadow Ban", style=disnake.ButtonStyle.success, emoji="🌟", row=0)
    async def unshadowban_user_btn(self, button: ui.Button, interaction: disnake.Interaction):
        await interaction.response.send_modal(UnshadowBanModal(self.cog))




# --------------------------------------------------------------------------- #
#                     Automod Configuration View                              #
# --------------------------------------------------------------------------- #

class AutomodConfigView(ui.View):
    """View for configuring automod settings."""
    
    def __init__(self, cog: "Administration", guild: disnake.Guild):
        super().__init__(timeout=300)
        self.cog = cog
        self.guild = guild
    
    @ui.button(label="Toggle Automod", style=disnake.ButtonStyle.success, emoji="⚡", row=0)
    async def toggle_automod_btn(self, button: ui.Button, interaction: disnake.Interaction):
        automod = self.cog.get_automod_config(self.guild.id)
        automod["enabled"] = not automod.get("enabled", False)
        self.cog.save_automod_config(self.guild.id, automod)
        
        status = "enabled" if automod["enabled"] else "disabled"
        await interaction.response.send_message(
            f"✅ Automod has been **{status}**!", ephemeral=True
        )
    
    @ui.button(label="Spam Detection", style=disnake.ButtonStyle.primary, emoji="🚫", row=0)
    async def spam_detection_btn(self, button: ui.Button, interaction: disnake.Interaction):
        await interaction.response.send_modal(SpamDetectionModal(self.cog, self.guild))
    
    @ui.button(label="Link Filter", style=disnake.ButtonStyle.primary, emoji="🔗", row=0)
    async def link_filter_btn(self, button: ui.Button, interaction: disnake.Interaction):
        await interaction.response.send_modal(LinkFilterModal(self.cog, self.guild))
    
    @ui.button(label="Caps Filter", style=disnake.ButtonStyle.primary, emoji="🔠", row=1)
    async def caps_filter_btn(self, button: ui.Button, interaction: disnake.Interaction):
        await interaction.response.send_modal(CapsFilterModal(self.cog, self.guild))
    
    @ui.button(label="Emoji Spam", style=disnake.ButtonStyle.primary, emoji="😀", row=1)
    async def emoji_spam_btn(self, button: ui.Button, interaction: disnake.Interaction):
        await interaction.response.send_modal(EmojiSpamModal(self.cog, self.guild))
    
    @ui.button(label="Mention Spam", style=disnake.ButtonStyle.primary, emoji="@️", row=1)
    async def mention_spam_btn(self, button: ui.Button, interaction: disnake.Interaction):
        await interaction.response.send_modal(MentionSpamModal(self.cog, self.guild))
    
    @ui.button(label="Bad Words", style=disnake.ButtonStyle.danger, emoji="🚨", row=2)
    async def bad_words_btn(self, button: ui.Button, interaction: disnake.Interaction):
        await interaction.response.send_modal(BadWordsModal(self.cog, self.guild))
    
    @ui.button(label="Ignored Roles/Channels", style=disnake.ButtonStyle.secondary, emoji="🔕", row=2)
    async def ignored_btn(self, button: ui.Button, interaction: disnake.Interaction):
        automod = self.cog.get_automod_config(self.guild.id)
        
        embed = disnake.Embed(
            title="🔕 Automod Exceptions",
            description="Roles and channels ignored by automod",
            color=disnake.Color.grayed_out()
        )
        
        ignored_roles = automod.get("ignored_roles", [])
        if ignored_roles:
            roles_list = [f"<@&{rid}>" for rid in ignored_roles]
            embed.add_field(name="Ignored Roles", value="\n".join(roles_list), inline=False)
        else:
            embed.add_field(name="Ignored Roles", value="*None*", inline=False)
        
        ignored_channels = automod.get("ignored_channels", [])
        if ignored_channels:
            channels_list = [f"<#{cid}>" for cid in ignored_channels]
            embed.add_field(name="Ignored Channels", value="\n".join(channels_list), inline=False)
        else:
            embed.add_field(name="Ignored Channels", value="*None*", inline=False)
        
        await interaction.response.send_message(embed=embed, ephemeral=True)


# Automod configuration modals
class SpamDetectionModal(DiscordStyleModal, title="Spam Detection Config"):
    enabled = ui.TextInput(label="Enabled (yes/no)", placeholder="yes", style=disnake.TextInputStyle.short, max_length=3)
    max_messages = ui.TextInput(label="Max Messages", placeholder="5", style=disnake.TextInputStyle.short)
    time_window = ui.TextInput(label="Time Window (seconds)", placeholder="5", style=disnake.TextInputStyle.short)
    action = ui.TextInput(label="Action (delete/timeout/kick/ban)", placeholder="timeout", style=disnake.TextInputStyle.short)
    duration = ui.TextInput(label="Duration (for timeout)", placeholder="10m", style=disnake.TextInputStyle.short, required=False)

    def __init__(self, cog, guild):
        super().__init__()
        self.cog = cog
        self.guild = guild

    async def on_submit(self, interaction:
        disnake.Interaction):
        automod = self.cog.get_automod_config(self.guild.id)
        automod["spam_detection"]["enabled"] = self.enabled.value.lower() in ["yes", "true", "1", "y"]
        automod["spam_detection"]["max_messages"] = int(self.max_messages.value or 5)
        automod["spam_detection"]["time_window"] = int(self.time_window.value or 5)
        automod["spam_detection"]["action"] = self.action.value.lower()
        if self.duration.value:
            automod["spam_detection"]["duration"] = self.duration.value
        self.cog.save_automod_config(self.guild.id, automod)
        await interaction.response.send_message("✅ Spam detection configured!", ephemeral=True)


class LinkFilterModal(DiscordStyleModal, title="Link Filter Config"):
    enabled = ui.TextInput(label="Enabled (yes/no)", placeholder="yes", style=disnake.TextInputStyle.short)
    whitelist = ui.TextInput(label="Whitelisted Domains (comma-separated)", placeholder="youtube.com, disnake.com", style=disnake.TextInputStyle.paragraph, required=False)
    action = ui.TextInput(label="Action (delete/timeout/kick/ban)", placeholder="delete", style=disnake.TextInputStyle.short)

    def __init__(self, cog, guild):
        super().__init__()
        self.cog = cog
        self.guild = guild

    async def on_submit(self, interaction:
        disnake.Interaction):
        automod = self.cog.get_automod_config(self.guild.id)
        automod["link_filter"]["enabled"] = self.enabled.value.lower() in ["yes", "true", "1", "y"]
        if self.whitelist.value:
            automod["link_filter"]["whitelist"] = [w.strip() for w in self.whitelist.value.split(",")]
        automod["link_filter"]["action"] = self.action.value.lower()
        self.cog.save_automod_config(self.guild.id, automod)
        await interaction.response.send_message("✅ Link filter configured!", ephemeral=True)


class CapsFilterModal(DiscordStyleModal, title="Caps Filter Config"):
    enabled = ui.TextInput(label="Enabled (yes/no)", placeholder="yes", style=disnake.TextInputStyle.short)
    percentage = ui.TextInput(label="Caps Percentage Threshold", placeholder="70", style=disnake.TextInputStyle.short)
    min_length = ui.TextInput(label="Min Message Length", placeholder="10", style=disnake.TextInputStyle.short)
    action = ui.TextInput(label="Action (delete/timeout/kick/ban)", placeholder="delete", style=disnake.TextInputStyle.short)

    def __init__(self, cog, guild):
        super().__init__()
        self.cog = cog
        self.guild = guild

    async def on_submit(self, interaction:
        disnake.Interaction):
        automod = self.cog.get_automod_config(self.guild.id)
        automod["caps_filter"]["enabled"] = self.enabled.value.lower() in ["yes", "true", "1", "y"]
        automod["caps_filter"]["percentage"] = int(self.percentage.value or 70)
        automod["caps_filter"]["min_length"] = int(self.min_length.value or 10)
        automod["caps_filter"]["action"] = self.action.value.lower()
        self.cog.save_automod_config(self.guild.id, automod)
        await interaction.response.send_message("✅ Caps filter configured!", ephemeral=True)


class EmojiSpamModal(DiscordStyleModal, title="Emoji Spam Config"):
    enabled = ui.TextInput(label="Enabled (yes/no)", placeholder="yes", style=disnake.TextInputStyle.short)
    max_emojis = ui.TextInput(label="Max Emojis", placeholder="10", style=disnake.TextInputStyle.short)
    action = ui.TextInput(label="Action (delete/timeout/kick/ban)", placeholder="delete", style=disnake.TextInputStyle.short)

    def __init__(self, cog, guild):
        super().__init__()
        self.cog = cog
        self.guild = guild

    async def on_submit(self, interaction:
        disnake.Interaction):
        automod = self.cog.get_automod_config(self.guild.id)
        automod["emoji_spam"]["enabled"] = self.enabled.value.lower() in ["yes", "true", "1", "y"]
        automod["emoji_spam"]["max_emojis"] = int(self.max_emojis.value or 10)
        automod["emoji_spam"]["action"] = self.action.value.lower()
        self.cog.save_automod_config(self.guild.id, automod)
        await interaction.response.send_message("✅ Emoji spam filter configured!", ephemeral=True)


class MentionSpamModal(DiscordStyleModal, title="Mention Spam Config"):
    enabled = ui.TextInput(label="Enabled (yes/no)", placeholder="yes", style=disnake.TextInputStyle.short)
    max_mentions = ui.TextInput(label="Max Mentions", placeholder="5", style=disnake.TextInputStyle.short)
    action = ui.TextInput(label="Action (delete/timeout/kick/ban)", placeholder="timeout", style=disnake.TextInputStyle.short)
    duration = ui.TextInput(label="Duration (for timeout)", placeholder="5m", style=disnake.TextInputStyle.short, required=False)

    def __init__(self, cog, guild):
        super().__init__()
        self.cog = cog
        self.guild = guild

    async def on_submit(self, interaction:
        disnake.Interaction):
        automod = self.cog.get_automod_config(self.guild.id)
        automod["mention_spam"]["enabled"] = self.enabled.value.lower() in ["yes", "true", "1", "y"]
        automod["mention_spam"]["max_mentions"] = int(self.max_mentions.value or 5)
        automod["mention_spam"]["action"] = self.action.value.lower()
        if self.duration.value:
            automod["mention_spam"]["duration"] = self.duration.value
        self.cog.save_automod_config(self.guild.id, automod)
        await interaction.response.send_message("✅ Mention spam filter configured!", ephemeral=True)


class BadWordsModal(DiscordStyleModal, title="Bad Words Filter Config"):
    enabled = ui.TextInput(label="Enabled (yes/no)", placeholder="yes", style=disnake.TextInputStyle.short)
    words = ui.TextInput(label="Bad Words (comma-separated)", placeholder="word1, word2, word3", style=disnake.TextInputStyle.paragraph)
    action = ui.TextInput(label="Action (delete/timeout/kick/ban)", placeholder="delete", style=disnake.TextInputStyle.short)

    def __init__(self, cog, guild):
        super().__init__()
        self.cog = cog
        self.guild = guild

    async def on_submit(self, interaction:
        disnake.Interaction):
        automod = self.cog.get_automod_config(self.guild.id)
        automod["bad_words"]["enabled"] = self.enabled.value.lower() in ["yes", "true", "1", "y"]
        if self.words.value:
            automod["bad_words"]["words"] = [w.strip() for w in self.words.value.split(",")]
        automod["bad_words"]["action"] = self.action.value.lower()
        self.cog.save_automod_config(self.guild.id, automod)
        await interaction.response.send_message("✅ Bad words filter configured!", ephemeral=True)


# --------------------------------------------------------------------------- #
#                     Admin Panel view – for admin-only actions                #
# --------------------------------------------------------------------------- #

class AdminPanelView(ui.View):
    """
    A view for admin-only actions: Server configuration, role management, etc.
    """

    def __init__(self, cog: "Administration"):
        super().__init__(timeout=300)
        self.cog = cog

    async def interaction_check(self, interaction:
        disnake.Interaction) -> bool:
        """Allow only users that pass the admin check."""
        return await check_admin_interaction(interaction)
    
    @ui.button(label="Kick", style=disnake.ButtonStyle.danger, emoji="🔨", row=0)
    async def kick_btn(self, button: ui.Button, interaction: disnake.Interaction):
        await interaction.response.send_modal(KickModal(self.cog))
    
    @ui.button(label="Ban User", style=disnake.ButtonStyle.danger, emoji="⛔", row=0)
    async def ban_btn(self, button: ui.Button, interaction: disnake.Interaction):
        await interaction.response.send_modal(BanModal(self.cog))
    
    @ui.button(label="Unban User", style=disnake.ButtonStyle.success, emoji="✅", row=0)
    async def unban_btn(self, button: ui.Button, interaction: disnake.Interaction):
        await interaction.response.send_modal(UnbanModal(self.cog))
    
    @ui.button(label="Timeout", style=disnake.ButtonStyle.secondary, emoji="⏰", row=1)
    async def timeout_btn(self, button: ui.Button, interaction: disnake.Interaction):
        await interaction.response.send_modal(TimeoutModal(self.cog))
    
    @ui.button(label="Remove Timeout", style=disnake.ButtonStyle.success, emoji="🔓", row=1)
    async def untimeout_btn(self, button: ui.Button, interaction: disnake.Interaction):
        await interaction.response.send_modal(UntimeoutModal(self.cog))
    
    @ui.button(label="Shadow Ban", style=disnake.ButtonStyle.secondary, emoji="👻", row=1)
    async def shadowban_btn(self, button: ui.Button, interaction: disnake.Interaction):
        await interaction.response.send_modal(ShadowBanModal(self.cog))
    
    @ui.button(label="Remove Shadow Ban", style=disnake.ButtonStyle.success, emoji="🌟", row=2)
    async def unshadowban_btn(self, button: ui.Button, interaction: disnake.Interaction):
        await interaction.response.send_modal(UnshadowBanModal(self.cog))
    
    @ui.button(label="User History", style=disnake.ButtonStyle.secondary, emoji="📋", row=2)
    async def user_history_btn(self, button: ui.Button, interaction: disnake.Interaction):
        await interaction.response.send_modal(UserHistoryModal(self.cog))
    
    @ui.button(label="Active Punishments", style=disnake.ButtonStyle.secondary, emoji="📜", row=2)
    async def active_punishments_btn(self, button: ui.Button, interaction: disnake.Interaction):
        guild = interaction.guild
        active_punishments = self.cog.get_active_punishments(guild.id)
        
        if not active_punishments:
            return await interaction.response.send_message(
                "✅ No active punishments in this server!", ephemeral=True
            )
        
        embed = disnake.Embed(
            title="📜 Active Punishments",
            description=f"Currently active bans, timeouts, and shadow bans in **{guild.name}**",
            color=disnake.Color.red(),
            timestamp=datetime.utcnow()
        )
        
        for user_id_str, punishments in active_punishments.items():
            user = guild.get_member(int(user_id_str)) or await self.cog.bot.fetch_user(int(user_id_str))
            user_name = str(user) if user else f"Unknown User ({user_id_str})"
            
            punishment_list = []
            for p in punishments:
                p_type = p["type"].replace("_", " ").title()
                case_id = p["case_id"]
                expires = p.get("expires_at")
                
                if expires:
                    expires_dt = datetime.fromisoformat(expires)
                    expires_str = f" (expires <t:{int(expires_dt.timestamp())}:R>)"
                else:
                    expires_str = ""
                
                punishment_list.append(f"• {p_type} (Case #{case_id}){expires_str}")
            
            embed.add_field(
                name=user_name,
                value="\n".join(punishment_list),
                inline=False
            )
        
        # Create view with admin version (includes unban)
        view = AdminActivePunishmentsView(self.cog, active_punishments, guild)
        await interaction.response.send_message(embed=embed, view=view, ephemeral=True)

    async def on_timeout(self):
        """Disable all buttons once the view expires."""
        for item in self.children:
            item.disabled = True


# --------------------------------------------------------------------------- #
#                     Admin Active Punishments View                           #
# --------------------------------------------------------------------------- #

class AdminActivePunishmentsView(ui.View):
    """View for admins to manage all active punishments including bans."""
    
    def __init__(self, cog: "Administration", active_punishments: dict, guild: disnake.Guild):
        super().__init__(timeout=180)
        self.cog = cog
        self.active_punishments = active_punishments
        self.guild = guild
    
    @ui.button(label="Unban User", style=disnake.ButtonStyle.danger, emoji="🔓", row=0)
    async def unban_user_btn(self, button: ui.Button, interaction: disnake.Interaction):
        await interaction.response.send_modal(UnbanModal(self.cog))
    
    @ui.button(label="Remove Timeout", style=disnake.ButtonStyle.primary, emoji="⏰", row=0)
    async def untimeout_user_btn(self, button: ui.Button, interaction: disnake.Interaction):
        await interaction.response.send_modal(UntimeoutModal(self.cog))
    
    @ui.button(label="Remove Shadow Ban", style=disnake.ButtonStyle.success, emoji="🌟", row=0)
    async def unshadowban_user_btn(self, button: ui.Button, interaction: disnake.Interaction):
        await interaction.response.send_modal(UnshadowBanModal(self.cog))


# --------------------------------------------------------------------------- #
#                     Config Panel view – for configuration                   #
# --------------------------------------------------------------------------- #

class ConfigPanelView(ui.View):
    """
    A view for server configuration: log channels, shadow ban, automod, etc.
    """

    def __init__(self, cog: "Administration"):
        super().__init__(timeout=300)
        self.cog = cog

    async def interaction_check(self, interaction:
        disnake.Interaction) -> bool:
        """Allow only users that pass the admin check."""
        return await check_admin_interaction(interaction)
    
    @ui.button(label="Set Staff Roles", style=disnake.ButtonStyle.primary, emoji="👥", row=0)
    async def set_staff_roles_btn(self, button: ui.Button, interaction: disnake.Interaction):
        class StaffRolesModal(DiscordStyleModal, title="Set Admin & Mod Roles"):
            admin_roles = ui.TextInput(
                label="Admin Role IDs or Names",
                placeholder="e.g. Admin, 123456789 (comma-separated)",
                style=disnake.TextInputStyle.paragraph,
                required=False
            )
            mod_roles = ui.TextInput(
                label="Moderator Role IDs or Names",
                placeholder="e.g. Moderator, 987654321 (comma-separated)",
                style=disnake.TextInputStyle.paragraph,
                required=False
            )
            
            async def on_submit(self, modal_inter:
                disnake.Interaction):
                guild = modal_inter.guild
                config = self.cog.load_config(guild.id)
                
                # Parse admin roles
                admin_role_ids = []
                if self.admin_roles.value.strip():
                    for role_input in self.admin_roles.value.split(","):
                        role_input = role_input.strip()
                        role = None
                        if role_input.isdigit():
                            role = guild.get_role(int(role_input))
                        else:
                            role = disnake.utils.get(guild.roles, name=role_input)
                        if role:
                            admin_role_ids.append(role.id)
                
                # Parse mod roles
                mod_role_ids = []
                if self.mod_roles.value.strip():
                    for role_input in self.mod_roles.value.split(","):
                        role_input = role_input.strip()
                        role = None
                        if role_input.isdigit():
                            role = guild.get_role(int(role_input))
                        else:
                            role = disnake.utils.get(guild.roles, name=role_input)
                        if role:
                            mod_role_ids.append(role.id)
                
                # Save to config
                config["admin_roles"] = admin_role_ids
                config["mod_roles"] = mod_role_ids
                self.cog.save_config(guild.id, config)
                
                embed = disnake.Embed(
                    title="✅ Staff Roles Configured",
                    color=disnake.Color.green()
                )
                
                admin_mentions = [f"<@&{rid}>" for rid in admin_role_ids] if admin_role_ids else ["None set"]
                mod_mentions = [f"<@&{rid}>" for rid in mod_role_ids] if mod_role_ids else ["None set"]
                
                embed.add_field(
                    name="👑 Admin Roles",
                    value=", ".join(admin_mentions),
                    inline=False
                )
                embed.add_field(
                    name="🛡️ Moderator Roles",
                    value=", ".join(mod_mentions),
                    inline=False
                )
                embed.set_footer(text="These roles will have access to /admin and /mod commands respectively")
                
                await modal_inter.response.send_message(embed=embed, ephemeral=True)
        
        modal = StaffRolesModal()
        modal.cog = self.cog
        await interaction.response.send_modal(modal)
    
    @ui.button(label="Server Info", style=disnake.ButtonStyle.secondary, emoji="📊", row=0)
    async def server_info_btn(self, button: ui.Button, interaction: disnake.Interaction):
        guild = interaction.guild
        embed = disnake.Embed(
            title=f"📊 {guild.name} Server Information",
            color=disnake.Color.blue(),
            timestamp=datetime.utcnow()
        )
        embed.set_thumbnail(url=guild.icon.url if guild.icon else None)
        embed.add_field(name="Owner", value=guild.owner.mention, inline=True)
        embed.add_field(name="Created", value=f"<t:{int(guild.created_at.timestamp())}:R>", inline=True)
        embed.add_field(name="Members", value=str(guild.member_count), inline=True)
        embed.add_field(name="Roles", value=str(len(guild.roles)), inline=True)
        embed.add_field(name="Channels", value=str(len(guild.channels)), inline=True)
        embed.add_field(name="Boosts", value=f"{guild.premium_subscription_count} (Level {guild.premium_tier})", inline=True)
        await interaction.response.send_message(embed=embed, ephemeral=True)
    
    @ui.button(label="Set Log Channel", style=disnake.ButtonStyle.secondary, emoji="📝", row=0)
    async def set_log_channel_btn(self, button: ui.Button, interaction: disnake.Interaction):
        class LogChannelModal(DiscordStyleModal, title="Set Log Channel"):
            channel = ui.TextInput(
                label="Log Channel ID or Name",
                placeholder="e.g. mod-logs or 123456789",
                style=disnake.TextInputStyle.short,
                required=True
            )
            
            async def on_submit(self, modal_inter:
                disnake.Interaction):
                guild = modal_inter.guild
                
                # Resolve channel
                log_ch = None
                if self.channel.value.isdigit():
                    log_ch = guild.get_channel(int(self.channel.value))
                else:
                    log_ch = disnake.utils.get(guild.text_channels, name=self.channel.value)
                
                if not log_ch or not isinstance(log_ch, disnake.TextChannel):
                    return await modal_inter.response.send_message("❌ Invalid text channel!", ephemeral=True)
                
                # Save config
                config = self.cog.load_config(guild.id)
                config["log_channel"] = log_ch.id
                self.cog.save_config(guild.id, config)
                
                embed = disnake.Embed(
                    title="✅ Log Channel Set",
                    description=f"Moderation logs will be sent to {log_ch.mention}",
                    color=disnake.Color.green()
                )
                await modal_inter.response.send_message(embed=embed, ephemeral=True)
        
        modal = LogChannelModal()
        modal.cog = self.cog
        await interaction.response.send_modal(modal)
    
    @ui.button(label="Configure Shadow Ban", style=disnake.ButtonStyle.secondary, emoji="👻", row=1)
    async def config_shadowban_btn(self, button: ui.Button, interaction: disnake.Interaction):
        guild = interaction.guild
        config = self.cog.load_config(guild.id)
        
        text_channel_id = config.get("shadowban_text_channel")
        voice_channel_id = config.get("shadowban_voice_channel")
        
        text_channel = guild.get_channel(text_channel_id) if text_channel_id else None
        voice_channel = guild.get_channel(voice_channel_id) if voice_channel_id else None
        
        embed = disnake.Embed(
            title="👻 Shadow Ban Configuration",
            description="Shadow banned users can only see these channels:",
            color=disnake.Color.dark_gray()
        )
        embed.add_field(
            name="Text Channel",
            value=text_channel.mention if text_channel else "❌ Not set",
            inline=False
        )
        embed.add_field(
            name="Voice Channel",
            value=voice_channel.mention if voice_channel else "❌ Not set",
            inline=False
        )
        
        # Create a view with channel selectors
        class ConfigView(ui.View):
            def __init__(self, cog, guild):
                super().__init__(timeout=120)
                self.cog = cog
                self.guild = guild
                self.selected_text = None
                self.selected_voice = None
                
                # Add text channel selector
                text_select = ui.ChannelSelect(
                    placeholder="Select Text Channel for Shadow Ban",
                    channel_types=[disnake.ChannelType.text],
                    min_values=1,
                    max_values=1,
                    row=0
                )
                text_select.callback = self.text_channel_selected
                self.add_item(text_select)
                
                # Add voice channel selector
                voice_select = ui.ChannelSelect(
                    placeholder="Select Voice Channel for Shadow Ban",
                    channel_types=[disnake.ChannelType.voice],
                    min_values=1,
                    max_values=1,
                    row=1
                )
                voice_select.callback = self.voice_channel_selected
                self.add_item(voice_select)
            
            async def text_channel_selected(self, inter:
                disnake.Interaction):
                self.selected_text = inter.data['values'][0]
                await inter.response.defer()
            
            async def voice_channel_selected(self, inter:
                disnake.Interaction):
                self.selected_voice = inter.data['values'][0]
                await inter.response.defer()
            
            @ui.button(label="✅ Save Configuration", style=disnake.ButtonStyle.success, row=2)
            async def save_btn(self, button: ui.Button, inter: disnake.Interaction):
                if not self.selected_text or not self.selected_voice:
                    return await inter.response.send_message(
                        "❌ Please select both a text channel and a voice channel first!",
                        ephemeral=True
                    )
                
                text_ch = self.guild.get_channel(int(self.selected_text))
                voice_ch = self.guild.get_channel(int(self.selected_voice))
                
                # Save config
                config = self.cog.load_config(self.guild.id)
                config["shadowban_text_channel"] = text_ch.id
                config["shadowban_voice_channel"] = voice_ch.id
                self.cog.save_config(self.guild.id, config)
                
                # Update permissions for existing shadow ban role
                shadow_role = disnake.utils.get(self.guild.roles, name="Shadow Banned")
                if shadow_role:
                    for channel in self.guild.channels:
                        if channel.id == text_ch.id or channel.id == voice_ch.id:
                            await channel.set_permissions(shadow_role, view_channel=True, send_messages=True, connect=True)
                        else:
                            await channel.set_permissions(shadow_role, view_channel=False)
                
                embed = disnake.Embed(
                    title="✅ Shadow Ban Configured",
                    description="Shadow banned users will only see:",
                    color=disnake.Color.green()
                )
                embed.add_field(name="Text Channel", value=text_ch.mention)
                embed.add_field(name="Voice Channel", value=voice_ch.mention)
                
                # Disable all items
                for item in self.children:
                    item.disabled = True
                
                await inter.response.edit_message(embed=embed, view=self)
        
        embed.add_field(
            name="How to Configure",
            value="Use the dropdowns below to select channels, then click Save.",
            inline=False
        )
        await interaction.response.send_message(embed=embed, view=ConfigView(self.cog, interaction.guild), ephemeral=True)
    
    @ui.button(label="Automod Settings", style=disnake.ButtonStyle.danger, emoji="🤖", row=1)
    async def automod_settings_btn(self, button: ui.Button, interaction: disnake.Interaction):
        guild = interaction.guild
        automod = self.cog.get_automod_config(guild.id)
        
        embed = disnake.Embed(
            title="🤖 Automod Configuration",
            description=f"Automatic moderation settings for **{guild.name}**",
            color=disnake.Color.red() if automod.get("enabled") else disnake.Color.grayed_out(),
            timestamp=datetime.utcnow()
        )
        
        status = "✅ Enabled" if automod.get("enabled") else "❌ Disabled"
        embed.add_field(name="Status", value=status, inline=False)
        
        # Feature status
        features = []
        if automod.get("spam_detection", {}).get("enabled"):
            spam = automod["spam_detection"]
            features.append(f"🚫 **Spam Detection**: {spam['max_messages']} msgs/{spam['time_window']}s → {spam['action']}")
        
        if automod.get("link_filter", {}).get("enabled"):
            link = automod["link_filter"]
            features.append(f"🔗 **Link Filter**: {len(link.get('whitelist', []))} whitelisted → {link['action']}")
        
        if automod.get("caps_filter", {}).get("enabled"):
            caps = automod["caps_filter"]
            features.append(f"🔠 **Caps Filter**: >{caps['percentage']}% caps → {caps['action']}")
        
        if automod.get("emoji_spam", {}).get("enabled"):
            emoji = automod["emoji_spam"]
            features.append(f"😀 **Emoji Spam**: >{emoji['max_emojis']} emojis → {emoji['action']}")
        
        if automod.get("mention_spam", {}).get("enabled"):
            mention = automod["mention_spam"]
            features.append(f"@️ **Mention Spam**: >{mention['max_mentions']} mentions → {mention['action']}")
        
        if automod.get("bad_words", {}).get("enabled"):
            bad = automod["bad_words"]
            features.append(f"🚨 **Bad Words**: {len(bad.get('words', []))} words blocked → {bad['action']}")
        
        if features:
            embed.add_field(name="Active Features", value="\n".join(features), inline=False)
        else:
            embed.add_field(name="Active Features", value="*No features enabled*", inline=False)
        
        # Show button to configure
        view = AutomodConfigView(self.cog, guild)
        await interaction.response.send_message(embed=embed, view=view, ephemeral=True)
    
    @ui.button(label="View All Settings", style=disnake.ButtonStyle.primary, emoji="⚙️", row=2)
    async def view_all_config_btn(self, button: ui.Button, interaction: disnake.Interaction):
        guild = interaction.guild
        config = self.cog.load_config(guild.id)
        
        embed = disnake.Embed(
            title="⚙️ Server Configuration",
            description=f"Current settings for **{guild.name}**",
            color=disnake.Color.blurple(),
            timestamp=datetime.utcnow()
        )
        
        # Log channel
        log_channel_id = config.get("log_channel")
        log_channel = guild.get_channel(log_channel_id) if log_channel_id else None
        embed.add_field(
            name="📝 Log Channel",
            value=log_channel.mention if log_channel else "❌ Not set",
            inline=False
        )
        
        # Shadow ban channels
        text_channel_id = config.get("shadowban_text_channel")
        voice_channel_id = config.get("shadowban_voice_channel")
        text_channel = guild.get_channel(text_channel_id) if text_channel_id else None
        voice_channel = guild.get_channel(voice_channel_id) if voice_channel_id else None
        embed.add_field(
            name="👻 Shadow Ban Text Channel",
            value=text_channel.mention if text_channel else "❌ Not set",
            inline=True
        )
        embed.add_field(
            name="👻 Shadow Ban Voice Channel",
            value=voice_channel.mention if voice_channel else "❌ Not set",
            inline=True
        )
        
        # Automod status
        automod = self.cog.get_automod_config(guild.id)
        automod_status = "✅ Enabled" if automod.get("enabled") else "❌ Disabled"
        embed.add_field(
            name="🤖 Automod",
            value=automod_status,
            inline=True
        )
        
        # Admin and mod roles
        admin_role_ids = config.get("admin_roles", [])
        mod_role_ids = config.get("mod_roles", [])
        
        admin_mentions = [f"<@&{rid}>" for rid in admin_role_ids if guild.get_role(rid)]
        mod_mentions = [f"<@&{rid}>" for rid in mod_role_ids if guild.get_role(rid)]
        
        embed.add_field(
            name="👑 Admin Roles",
            value=", ".join(admin_mentions) if admin_mentions else "❌ Not set (using permissions)",
            inline=False
        )
        embed.add_field(
            name="🛡️ Moderator Roles",
            value=", ".join(mod_mentions) if mod_mentions else "❌ Not set (using permissions)",
            inline=False
        )
        
        embed.set_footer(text=f"Requested by {interaction.user}")
        await interaction.response.send_message(embed=embed, ephemeral=True)

    async def on_timeout(self):
        """Disable all buttons once the view expires."""
        for item in self.children:
            item.disabled = True


# --------------------------------------------------------------------------- #
#                         The Cog itself (dual commands)                     #
# --------------------------------------------------------------------------- #

class Administration(commands.Cog):
    """
    Administration suite – now available through a single `/admin` command.
    """

    async def _bulk_purge_recent_messages(
        self,
        channel,
        amount: int,
        *,
        before=None,
        exclude_message_id: Optional[int] = None,
    ) -> int:
        """Bulk-delete recent messages without falling back to slow old-message deletes."""
        cutoff = datetime.now(timezone.utc) - timedelta(days=14) + timedelta(seconds=5)
        deleted_count = 0
        before_cursor = before
        chunk_size = 50

        while deleted_count < amount:
            fetch_limit = min(chunk_size, amount - deleted_count)
            fetched = []
            async for message in channel.history(
                limit=fetch_limit,
                before=before_cursor,
                after=cutoff,
                oldest_first=False,
            ):
                fetched.append(message)

            if not fetched:
                break

            before_cursor = fetched[-1]
            to_delete = [
                message for message in fetched
                if message.id != exclude_message_id
            ]

            if len(to_delete) >= 2:
                await channel.delete_messages(to_delete)
                deleted_count += len(to_delete)
            elif len(to_delete) == 1:
                await to_delete[0].delete()
                deleted_count += 1

            if len(fetched) < fetch_limit:
                break

            await asyncio.sleep(0.25)

        return deleted_count

    @commands.slash_command(
        name="purge",
        description="Bulk delete recent messages in this channel (default 10, max 500)."
    )
    @is_admin()
    async def purge(self, ctx, amount:
        Optional[int] = 10):
        original_amount = amount if amount is not None else 10
        amount = max(1, min(original_amount, 500))
        is_slash = hasattr(ctx, 'interaction') and ctx.interaction is not None
        try:
            if is_slash:
                await ctx.response.defer(ephemeral=True)
            if original_amount > 500:
                notice = f"⚠️ You requested {original_amount}, but only 100 messages can be deleted at once."
            else:
                notice = None
            if original_amount > 500:
                notice = f"Warning: You requested {original_amount}, but this command is capped at 500 messages per run."

            command_message_id = None
            if not is_slash and getattr(ctx, "message", None):
                command_message_id = ctx.message.id
                try:
                    await ctx.message.delete()
                except Exception:
                    command_message_id = None

            deleted_count = await self._bulk_purge_recent_messages(
                ctx.channel,
                amount,
                exclude_message_id=command_message_id,
            )
            deleted = [None] * deleted_count
            if deleted_count == 0:
                msg = "❌ No messages could be deleted. (Messages may be too old or I lack permissions.)"
            else:
                msg = f"🧹 Deleted {len(deleted)} messages."
            if notice:
                msg = notice + "\n" + msg
            if is_slash:
                await ctx.followup.send(msg, ephemeral=True)
            else:
                await ctx.send(msg, delete_after=5)
        except disnake.Forbidden:
            err = "❌ I do not have permission to delete messages in this channel."
            if is_slash:
                await ctx.followup.send(err, ephemeral=True)
            else:
                await ctx.send(err)
        except Exception as e:
            err = f"❌ An error occurred: {e}"
            if is_slash:
                await ctx.followup.send(err, ephemeral=True)
            else:
                await ctx.send(err)


    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.base_dir = "Servers"
        self._post_ready_init_task: Optional[asyncio.Task] = None

    async def cog_load(self):
        if self.bot.is_ready():
            self.ensure_all_guild_files()
            return

        # Do not block cog loading on readiness; this can stall startup.
        self._post_ready_init_task = asyncio.create_task(self._initialize_guild_files_after_ready())

    async def _initialize_guild_files_after_ready(self):
        try:
            await self.bot.wait_until_ready()
            self.ensure_all_guild_files()
        except asyncio.CancelledError:
            return

    def cog_unload(self):
        task = self._post_ready_init_task
        if task and not task.done():
            task.cancel()

    # ------------------------------------------------------------------- #
    #   Multi-Server Data File Helpers                                     #
    # ------------------------------------------------------------------- #
    def get_guild_dir(self, guild_id: int) -> str:
        """Get the directory path for a specific guild."""
        return os.path.join(self.base_dir, str(guild_id))

    def get_config_path(self, guild_id: int) -> str:
        """Get the admin config file path for a guild."""
        return os.path.join(self.get_guild_dir(guild_id), "admin_config.json")

    def get_logs_path(self, guild_id: int) -> str:
        """Get the admin logs file path for a guild."""
        return os.path.join(self.get_guild_dir(guild_id), "admin_logs.json")

    def ensure_guild_files(self, guild_id: int):
        """Create guild folder and necessary JSON files."""
        guild_dir = self.get_guild_dir(guild_id)
        os.makedirs(guild_dir, exist_ok=True)

        config_path = self.get_config_path(guild_id)
        if not os.path.isfile(config_path):
            with open(config_path, "w", encoding="utf-8") as f:
                json.dump(dict(DEFAULT_ADMIN_CONFIG), f, indent=4)
        else:
            try:
                with open(config_path, "r", encoding="utf-8") as f:
                    current_config = json.load(f)
            except Exception:
                current_config = {}

            normalized_config = _normalize_admin_config(current_config)
            if normalized_config != current_config:
                with open(config_path, "w", encoding="utf-8") as f:
                    json.dump(normalized_config, f, indent=4)

        logs_path = self.get_logs_path(guild_id)
        if not os.path.isfile(logs_path):
            with open(logs_path, "w", encoding="utf-8") as f:
                json.dump({"cases": [], "active_punishments": {}}, f, indent=4)

    def ensure_all_guild_files(self):
        """Backfill admin/log files for every guild the bot can currently see."""
        for guild in self.bot.guilds:
            self.ensure_guild_files(guild.id)

    def load_config(self, guild_id: int) -> dict:
        """Return the stored config for a guild."""
        self.ensure_guild_files(guild_id)
        config_path = self.get_config_path(guild_id)
        
        with open(config_path, "r", encoding="utf-8") as f:
            return _normalize_admin_config(json.load(f))

    def save_config(self, guild_id: int, config: dict):
        """Persist config for a guild."""
        self.ensure_guild_files(guild_id)
        config_path = self.get_config_path(guild_id)
        
        with open(config_path, "w", encoding="utf-8") as f:
            json.dump(_normalize_admin_config(config), f, indent=4)

    def get_next_case_id(self, guild_id: int) -> int:
        """Get the next case ID for a guild."""
        self.ensure_guild_files(guild_id)
        logs_path = self.get_logs_path(guild_id)
        
        with open(logs_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        
        cases = data.get("cases", [])
        if not cases:
            return 1
        
        return max(case.get("case_id", 0) for case in cases) + 1

    def save_case(self, guild_id: int, case_data: dict):
        """Save a moderation case to the logs."""
        self.ensure_guild_files(guild_id)
        logs_path = self.get_logs_path(guild_id)
        
        with open(logs_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        
        if "cases" not in data:
            data["cases"] = []
        
        data["cases"].append(case_data)
        
        with open(logs_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=4)

    def add_active_punishment(self, guild_id: int, user_id: int, punishment_type: str, case_id: int, expires_at: str = None):
        """Track active punishments (bans, timeouts, shadow bans)."""
        self.ensure_guild_files(guild_id)
        logs_path = self.get_logs_path(guild_id)
        
        with open(logs_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        
        if "active_punishments" not in data:
            data["active_punishments"] = {}
        
        user_str = str(user_id)
        if user_str not in data["active_punishments"]:
            data["active_punishments"][user_str] = []
        
        data["active_punishments"][user_str].append({
            "type": punishment_type,
            "case_id": case_id,
            "expires_at": expires_at
        })
        
        with open(logs_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=4)

    def remove_active_punishment(self, guild_id: int, user_id: int, punishment_type: str):
        """Remove an active punishment when it's lifted."""
        self.ensure_guild_files(guild_id)
        logs_path = self.get_logs_path(guild_id)
        
        with open(logs_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        
        user_str = str(user_id)
        
        if "active_punishments" in data and user_str in data["active_punishments"]:
            # Remove the punishment of this type
            data["active_punishments"][user_str] = [
                p for p in data["active_punishments"][user_str]
                if p["type"] != punishment_type
            ]
            
            # Clean up empty lists
            if not data["active_punishments"][user_str]:
                del data["active_punishments"][user_str]
        
        with open(logs_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=4)

    def get_user_cases(self, guild_id: int, user_id: int) -> list:
        """Get all moderation cases for a specific user."""
        self.ensure_guild_files(guild_id)
        logs_path = self.get_logs_path(guild_id)
        
        with open(logs_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        
        cases = data.get("cases", [])
        return [case for case in cases if case.get("target_id") == user_id]

    def get_active_punishments(self, guild_id: int) -> dict:
        """Get all active punishments for a guild."""
        self.ensure_guild_files(guild_id)
        logs_path = self.get_logs_path(guild_id)
        
        with open(logs_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        
        return data.get("active_punishments", {})

    def get_admin_config(self, guild_id: int) -> dict:
        """Get admin configuration for a guild (wrapper around load_config)."""
        return self.load_config(guild_id)

    async def log_action(
        self,
        guild: disnake.Guild,
        action: str,
        moderator: disnake.Member,
        target: Union[disnake.Member, disnake.Role, str],
        reason: str = None,
        duration: str = None,
        extra_info: dict = None
    ):
        """Sends a nicely‑formatted embed to the configured log channel and saves to database."""
        config = self.load_config(guild.id)
        log_channel_id = config.get("log_channel")
        
        # Get case ID
        case_id = self.get_next_case_id(guild.id)
        
        # Prepare case data
        case_data = {
            "case_id": case_id,
            "action": action,
            "moderator_id": moderator.id,
            "moderator_name": str(moderator),
            "timestamp": datetime.utcnow().isoformat(),
            "reason": reason or "No reason provided"
        }
        
        # Handle different target types
        if isinstance(target, disnake.Member):
            case_data["target_id"] = target.id
            case_data["target_name"] = str(target)
            case_data["target_type"] = "member"
        elif isinstance(target, disnake.Role):
            case_data["target_id"] = target.id
            case_data["target_name"] = target.name
            case_data["target_type"] = "role"
        else:
            case_data["target_name"] = str(target)
            case_data["target_type"] = "string"
        
        if duration:
            case_data["duration"] = duration
        
        if extra_info:
            case_data.update(extra_info)
        
        # Save case to logs
        self.save_case(guild.id, case_data)
        
        # Track active punishments
        if isinstance(target, disnake.Member):
            if "Banned" in action:
                self.add_active_punishment(guild.id, target.id, "ban", case_id)
            elif "Timeout" in action and "Removed" not in action:
                expires_at = (datetime.utcnow() + timedelta(seconds=parse_duration_seconds(duration))).isoformat() if duration else None
                self.add_active_punishment(guild.id, target.id, "timeout", case_id, expires_at)
            elif "Shadow Banned" in action:
                self.add_active_punishment(guild.id, target.id, "shadow_ban", case_id)
            elif "Unbanned" in action:
                self.remove_active_punishment(guild.id, target.id, "ban")
            elif "Timeout Removed" in action:
                self.remove_active_punishment(guild.id, target.id, "timeout")
            elif "Shadow Ban Removed" in action:
                self.remove_active_punishment(guild.id, target.id, "shadow_ban")

        # Send to log channel
        if log_channel_id:
            log_channel = guild.get_channel(log_channel_id)
            if log_channel:
                embed = disnake.Embed(
                    title=f"🔨 {action}",
                    description=f"**Case #{case_id}**",
                    color=disnake.Color.blue(),
                    timestamp=datetime.utcnow(),
                )
                embed.add_field(
                    name="Moderator", value=f"{moderator.mention} (`{moderator.id}`)", inline=True
                )
                if isinstance(target, disnake.Member):
                    embed.add_field(
                        name="Target", value=f"{target.mention} (`{target.id}`)", inline=True
                    )
                elif isinstance(target, disnake.Role):
                    embed.add_field(
                        name="Target Role",
                        value=f"{target.mention} (`{target.id}`)",
                        inline=True,
                    )
                else:
                    embed.add_field(name="Target", value=str(target), inline=True)

                if reason:
                    embed.add_field(name="Reason", value=reason, inline=False)
                
                if duration:
                    embed.add_field(name="Duration", value=duration, inline=True)
                
                if extra_info:
                    for key, value in extra_info.items():
                        embed.add_field(name=key.replace("_", " ").title(), value=str(value), inline=True)

                embed.set_footer(text=f"Case #{case_id} • Guild: {guild.name}")

                try:
                    await log_channel.send(embed=embed)
                except Exception:
                    pass  # never fail the whole command because of logging

    # ------------------------------------------------------------------- #
    #   Utility: Resolve a member from a mention, ID or name               #
    # ------------------------------------------------------------------- #
    async def _resolve_member(
        self, guild: disnake.Guild, query: str
    ) -> Union[disnake.Member, None]:
        """Attempts to turn *query* into a `disnake.Member`."""
        query = query.strip()
        if query.startswith("<@") and query.endswith(">"):
            query = query.replace("<@", "").replace("!", "").replace(">", "")

        member = None
        # try ID
        if query.isdigit():
            member = guild.get_member(int(query))
        # fallback to a name search (case‑insensitive)
        if not member:
            member = disnake.utils.find(
                lambda m: m.name.lower() == query.lower()
                or f"{m.name}#{m.discriminator}" == query,
                guild.members,
            )
        return member

    # ------------------------------------------------------------------- #
    #   Shadow Ban Helper Methods                                         #
    # ------------------------------------------------------------------- #
    async def get_or_create_shadow_role(self, guild:
        disnake.Guild) -> disnake.Role:
        """Get or create the 'Shadow Banned' role with proper permissions."""
        shadow_role = disnake.utils.get(guild.roles, name="Shadow Banned")
        
        if not shadow_role:
            # Create the role
            shadow_role = await guild.create_role(
                name="Shadow Banned",
                color=disnake.Color.dark_gray(),
                reason="Shadow ban system role"
            )
            
            # Deny access to all channels except configured shadow ban channels
            config = self.load_config(guild.id)
            text_channel_id = config.get("shadowban_text_channel")
            voice_channel_id = config.get("shadowban_voice_channel")
            
            for channel in guild.channels:
                # Allow only shadow ban channels
                if channel.id == text_channel_id or channel.id == voice_channel_id:
                    await channel.set_permissions(shadow_role, view_channel=True, send_messages=True, connect=True)
                else:
                    # Deny all other channels
                    await channel.set_permissions(shadow_role, view_channel=False)
        
        return shadow_role

    # ------------------------------------------------------------------- #
    #   Automod System                                                    #
    # ------------------------------------------------------------------- #
    
    def get_automod_config(self, guild_id: int) -> dict:
        """Get automod configuration for a guild."""
        config = self.load_config(guild_id)
        
        # Default automod config
        default_automod = {
            "enabled": False,
            "spam_detection": {
                "enabled": False,
                "max_messages": 5,
                "time_window": 5,  # seconds
                "action": "timeout",  # timeout, kick, ban
                "duration": "10m"
            },
            "link_filter": {
                "enabled": False,
                "whitelist": [],
                "action": "delete"  # delete, timeout, kick, ban
            },
            "caps_filter": {
                "enabled": False,
                "percentage": 70,
                "min_length": 10,
                "action": "delete"
            },
            "emoji_spam": {
                "enabled": False,
                "max_emojis": 10,
                "action": "delete"
            },
            "mention_spam": {
                "enabled": False,
                "max_mentions": 5,
                "action": "timeout",
                "duration": "5m"
            },
            "bad_words": {
                "enabled": False,
                "words": [],
                "action": "delete"
            },
            "ignored_roles": [],
            "ignored_channels": [],
            "log_actions": True
        }
        
        return config.get("automod", default_automod)
    
    def save_automod_config(self, guild_id: int, automod_config: dict):
        """Save automod configuration for a guild."""
        config = self.load_config(guild_id)
        config["automod"] = automod_config
        self.save_config(guild_id, config)
    
    # Message tracking for spam detection
    message_cache = {}
    
    @commands.Cog.listener()
    async def on_message(self, message:
        disnake.Message):
        """Automod message handler."""
        # Ignore bots and DMs
        if message.author.bot or not message.guild:
            return
        
        guild = message.guild
        member = message.author
        
        # Check if member is moderator or admin
        if (
            member.guild_permissions.manage_messages
            or member.guild_permissions.administrator
            or is_bot_owner(member)
        ):
            return
        
        automod = self.get_automod_config(guild.id)
        
        if not automod.get("enabled", False):
            return
        
        # Check ignored roles
        ignored_roles = automod.get("ignored_roles", [])
        if any(role.id in ignored_roles for role in member.roles):
            return
        
        # Check ignored channels
        ignored_channels = automod.get("ignored_channels", [])
        if message.channel.id in ignored_channels:
            return
        
        delete_message = False
        action_to_take = None
        reason = None
        duration = None
        
        # 1. Spam Detection
        if automod.get("spam_detection", {}).get("enabled", False):
            spam_config = automod["spam_detection"]
            
            # Initialize cache for this guild/user
            cache_key = f"{guild.id}_{member.id}"
            if cache_key not in self.message_cache:
                self.message_cache[cache_key] = []
            
            # Add current message timestamp
            now = datetime.utcnow()
            self.message_cache[cache_key].append(now)
            
            # Clean old messages outside time window
            time_window = spam_config.get("time_window", 5)
            self.message_cache[cache_key] = [
                ts for ts in self.message_cache[cache_key]
                if (now - ts).total_seconds() <= time_window
            ]
            
            # Check if spam threshold exceeded
            max_messages = spam_config.get("max_messages", 5)
            if len(self.message_cache[cache_key]) > max_messages:
                delete_message = True
                action_to_take = spam_config.get("action", "timeout")
                duration = spam_config.get("duration", "10m")
                reason = f"Automod: Spam detected ({len(self.message_cache[cache_key])} messages in {time_window}s)"
        
        # 2. Link Filter
        if not action_to_take and automod.get("link_filter", {}).get("enabled", False):
            link_config = automod["link_filter"]
            
            # Check for links
            url_pattern = re.compile(r'http[s]?://(?:[a-zA-Z]|[0-9]|[$-_@.&+]|[!*\\(\\),]|(?:%[0-9a-fA-F][0-9a-fA-F]))+')
            links = url_pattern.findall(message.content)
            
            if links:
                whitelist = link_config.get("whitelist", [])
                blocked = any(not any(wl in link for wl in whitelist) for link in links)
                
                if blocked:
                    delete_message = True
                    action_to_take = link_config.get("action", "delete")
                    reason = "Automod: Unauthorized link detected"
        
        # 3. Caps Filter
        if not action_to_take and automod.get("caps_filter", {}).get("enabled", False):
            caps_config = automod["caps_filter"]
            min_length = caps_config.get("min_length", 10)
            
            if len(message.content) >= min_length:
                caps_count = sum(1 for c in message.content if c.isupper())
                total_letters = sum(1 for c in message.content if c.isalpha())
                
                if total_letters > 0:
                    caps_percentage = (caps_count / total_letters) * 100
                    threshold = caps_config.get("percentage", 70)
                    
                    if caps_percentage >= threshold:
                        delete_message = True
                        action_to_take = caps_config.get("action", "delete")
                        reason = f"Automod: Excessive caps ({int(caps_percentage)}%)"
        
        # 4. Emoji Spam
        if not action_to_take and automod.get("emoji_spam", {}).get("enabled", False):
            emoji_config = automod["emoji_spam"]
            
            # Count custom emojis
            custom_emoji_pattern = re.compile(r'<a?:\w+:\d+>')
            custom_emojis = custom_emoji_pattern.findall(message.content)
            
            # Count unicode emojis (basic check)
            emoji_chars = sum(1 for c in message.content if ord(c) > 0x1F300)
            
            total_emojis = len(custom_emojis) + emoji_chars
            max_emojis = emoji_config.get("max_emojis", 10)
            
            if total_emojis > max_emojis:
                delete_message = True
                action_to_take = emoji_config.get("action", "delete")
                reason = f"Automod: Emoji spam ({total_emojis} emojis)"
        
        # 5. Mention Spam
        if not action_to_take and automod.get("mention_spam", {}).get("enabled", False):
            mention_config = automod["mention_spam"]
            total_mentions = len(message.mentions) + len(message.role_mentions)
            max_mentions = mention_config.get("max_mentions", 5)
            
            if total_mentions > max_mentions:
                delete_message = True
                action_to_take = mention_config.get("action", "timeout")
                duration = mention_config.get("duration", "5m")
                reason = f"Automod: Mention spam ({total_mentions} mentions)"
        
        # 6. Bad Words Filter
        if not action_to_take and automod.get("bad_words", {}).get("enabled", False):
            bad_words_config = automod["bad_words"]
            bad_words = bad_words_config.get("words", [])
            
            message_lower = message.content.lower()
            for bad_word in bad_words:
                if bad_word.lower() in message_lower:
                    delete_message = True
                    action_to_take = bad_words_config.get("action", "delete")
                    reason = f"Automod: Inappropriate language"
                    break
        
        # Execute actions
        if delete_message:
            try:
                await message.delete()
            except:
                pass
        
        if action_to_take and action_to_take != "delete":
            try:
                if action_to_take == "timeout" and duration:
                    # Parse duration
                    seconds = parse_duration_seconds(duration)
                    if seconds > 0:
                        timeout_until = datetime.utcnow() + timedelta(seconds=seconds)
                        await member.timeout(until=timeout_until, reason=reason)
                        await self.log_action(guild, "Automod Timeout", guild.me, member, reason, duration)
                
                elif action_to_take == "kick":
                    await member.kick(reason=reason)
                    await self.log_action(guild, "Automod Kick", guild.me, member, reason)
                
                elif action_to_take == "ban":
                    await member.ban(reason=reason, delete_message_days=1)
                    await self.log_action(guild, "Automod Ban", guild.me, member, reason)
                
                # Notify user
                try:
                    await member.send(f"⚠️ **Automod Action in {guild.name}**\n{reason}")
                except:
                    pass
                
            except Exception as e:
                print(f"Automod action failed: {e}")
        
        # Log to channel if enabled
        if delete_message and automod.get("log_actions", True):
            config = self.load_config(guild.id)
            log_channel_id = config.get("log_channel")
            
            if log_channel_id:
                log_channel = guild.get_channel(log_channel_id)
                if log_channel:
                    embed = disnake.Embed(
                        title="🤖 Automod Action",
                        description=f"Message deleted from {member.mention}",
                        color=disnake.Color.orange(),
                        timestamp=datetime.utcnow()
                    )
                    embed.add_field(name="Reason", value=reason or "Automod trigger", inline=False)
                    embed.add_field(name="Content", value=message.content[:1000] if message.content else "*No content*", inline=False)
                    
                    if action_to_take and action_to_take != "delete":
                        embed.add_field(name="Action Taken", value=action_to_take.title(), inline=True)
                    
                    try:
                        await log_channel.send(embed=embed)
                    except:
                        pass

    # ------------------------------------------------------------------- #
    #   Moderator panel command                                           #
    # ------------------------------------------------------------------- #
    # The /mod command and ModPanelView have been moved to modules/mod.py
    
    # ------------------------------------------------------------------- #
    #   Admin panel command                                               #
    # ------------------------------------------------------------------- #
    @commands.slash_command(
        name="admin",
        description="Open the administration panel (all moderation actions)",
    )
    @is_admin()
    async def admin(self, ctx):
        """Shows all moderation and administration actions."""
        embed = disnake.Embed(
            title="⚙️ Administration Panel",
            description=(
                "Complete moderation and ban management panel for admins.\n"
                "**Use `/adminconfig` for server configuration and automod settings.**"
            ),
            color=disnake.Color.blurple(),
            timestamp=datetime.utcnow(),
        )
        embed.set_footer(
            text=f"Requested by {ctx.author}", icon_url=ctx.author.display_avatar.url
        )

        view = AdminPanelView(self)
        await ctx.send(embed=embed, view=view, ephemeral=True)
    
    # ------------------------------------------------------------------- #
    #   Configuration panel command                                       #
    # ------------------------------------------------------------------- #
    # The /mod command and ModPanelView have been moved to modules/mod.py
        await ctx.send(embed=embed, view=view, ephemeral=True)
    
    # ------------------------------------------------------------------- #
    #   Shadow ban configuration command                                  #
    # ------------------------------------------------------------------- #
    @commands.slash_command(
        name="shadowban_config",
        description="Configure shadow ban channels (admin only)",
    )
    @is_admin()
    async def shadowban_config(
        self,
        ctx,
        text_channel: disnake.TextChannel,
        voice_channel: disnake.VoiceChannel
    ):
        # ...existing code...
        """Configure which channels shadow banned users can see."""
        guild = ctx.guild
        config = self.load_config(guild.id)
        
        config["shadowban_text_channel"] = text_channel.id
        config["shadowban_voice_channel"] = voice_channel.id
        self.save_config(guild.id, config)
        
        # Update shadow ban role permissions if it exists
        shadow_role = disnake.utils.get(guild.roles, name="Shadow Banned")
        if shadow_role:
            for channel in guild.channels:
                if channel.id == text_channel.id or channel.id == voice_channel.id:
                    await channel.set_permissions(shadow_role, view_channel=True, send_messages=True, connect=True)
                else:
                    await channel.set_permissions(shadow_role, view_channel=False)
        
        embed = disnake.Embed(
            title="✅ Shadow Ban Configuration Updated",
            description="Shadow banned users will now only see these channels:",
            color=disnake.Color.green()
        )
        embed.add_field(name="Text Channel", value=text_channel.mention, inline=False)
        embed.add_field(name="Voice Channel", value=voice_channel.mention, inline=False)
        
        await ctx.send(embed=embed)

    @commands.slash_command(
        name="adminconfig",
        description="Configure admin and moderator roles for this server"
    )
    async def adminconfig(self, ctx):
        """Configure admin/mod roles and server settings. Only server owner or users with Administrator permission can use this."""
        # Check if user is server owner or has Administrator permission
        if not (
            ctx.author.guild_permissions.administrator
            or ctx.author.id == ctx.guild.owner_id
            or is_bot_owner(ctx.author)
        ):
            return await ctx.send(
                "❌ Only the server owner or users with Administrator permission can configure admin settings.", 
                ephemeral=True
            )
        
        embed = disnake.Embed(
            title="⚙️ Server Administration Configuration",
            description="Configure admin roles, moderator roles, and server settings.",
            color=disnake.Color.blue()
        )
        
        # Create the config panel view
        view = ConfigPanelView(self)
        await ctx.send(embed=embed, view=view)


# --------------------------------------------------------------------------- #
#                              Helper Functions                              #
# --------------------------------------------------------------------------- #
def parse_duration_seconds(duration_str: str) -> int:
    """Parse duration string like '1h', '30m', '2d' into seconds."""
    if not duration_str:
        return 0
    
    units = {"s": 1, "m": 60, "h": 3600, "d": 86400}
    match = re.match(r"(\d+)([smhd])", duration_str.lower())
    
    if match:
        value, unit = match.groups()
        return int(value) * units.get(unit, 0)
    
    return 0


# --------------------------------------------------------------------------- #
#                              Cog setup                                     #
# --------------------------------------------------------------------------- #
def setup(bot: commands.Bot):
    bot.add_cog(Administration(bot))
    print("[OK] Administration cog loaded")
