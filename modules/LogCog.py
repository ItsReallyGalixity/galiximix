import disnake
from disnake.ext import commands
from disnake import ui
import json
import os
from datetime import datetime
from typing import Optional, List, Dict, Any
from pathlib import Path
from collections import defaultdict
import asyncio
from utils.permissions import has_admin_permissions

LOG_CONFIG_PATH = Path("modules/LogConfig.json")

# Default configuration
DEFAULT_CONFIG = {
    "enabled": True,
    "modlog": None,
    "messagelog": None,
    "vclog": None,
    "serverlog": None,
    "joinlog": None,
    "leavelog": None,
    "modlog_ignore_bots": True,
    "messagelog_ignore_bots": True,
    "messagelog_ignore_channels": [],
    "serverlog_ignore_channels": [],
    "show_usernames": True,
    "log_timestamps": True,
    "log_format": "embed",
    "categories": {
        "message_delete": True,
        "message_edit": True,
        "member_join": True,
        "member_leave": True,
        "member_update": True,
        "role_create": True,
        "role_delete": True,
        "role_update": True,
        "channel_create": True,
        "channel_delete": True,
        "channel_update": True,
        "voice_join": True,
        "voice_leave": True,
        "voice_move": True,
        "emoji_update": True,
        "sticker_update": True,
        "guild_update": True,
        "invite_create": True,
        "invite_delete": True,
        "ban": True,
        "unban": True,
    }
}


def load_config() -> Dict:
    """Load logging configuration from JSON file."""
    if not LOG_CONFIG_PATH.exists():
        return {"guilds": {}}
    try:
        with open(LOG_CONFIG_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"guilds": {}}


def save_config(config: Dict) -> None:
    """Save configuration to JSON file."""
    with open(LOG_CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(config, f, indent=2)


class LogCog(commands.Cog):
    """
    Advanced Logging cog: Allows admins to set log channels for various events.
    
    Features:
    - Multiple log channels (mod, message, vc, server, join, leave)
    - Event filtering (ignore bots, ignore channels)
    - Enable/disable specific events
    - Rich embeds with user info
    - UI-based settings
    """
    
    def __init__(self, bot):
        self.bot = bot
        self.config = load_config()
        self._message_cache = defaultdict(dict)  # For edit tracking
    
    def get_guild_config(self, guild_id: int) -> Dict:
        """Get or create configuration for a guild."""
        gid = str(guild_id)
        if gid not in self.config["guilds"]:
            self.config["guilds"][gid] = DEFAULT_CONFIG.copy()
            self.config["guilds"][gid]["categories"] = DEFAULT_CONFIG["categories"].copy()
            save_config(self.config)
        return self.config["guilds"][gid]
    
    def update_guild_config(self, guild_id: int, updates: Dict) -> Dict:
        """Update configuration for a guild."""
        gid = str(guild_id)
        if gid not in self.config["guilds"]:
            self.config["guilds"][gid] = DEFAULT_CONFIG.copy()
        self.config["guilds"][gid].update(updates)
        save_config(self.config)
        return self.config["guilds"][gid]
    
    async def _send_log(self, guild:
        disnake.Guild, channel_type: str, embed: disnake.Embed) -> None:
        """Send a log embed to the appropriate channel."""
        cfg = self.get_guild_config(guild.id)
        channel_id = cfg.get(channel_type)
        
        if not channel_id:
            return
        
        channel = guild.get_channel(int(channel_id))
        if channel:
            try:
                await channel.send(embed=embed)
            except Exception:
                pass
    
    def _format_timestamp(self, dt: datetime) -> str:
        """Format timestamp for logs."""
        return dt.strftime("%Y-%m-%d %H:%M:%S UTC")
    
    def _get_member_info(self, member: disnake.Member) -> Dict[str, Any]:
        """Get formatted member info for logs."""
        return {
            "name": str(member),
            "id": member.id,
            "mention": member.mention,
            "avatar": member.display_avatar.url if member.display_avatar else None,
            "created_at": self._format_timestamp(member.created_at),
            "joined_at": self._format_timestamp(member.joined_at) if hasattr(member, 'joined_at') else None,
        }
    
    # ----------------- Configuration Commands -----------------
    
    @commands.slash_command(name="set_modlog", description="Set the mod log channel.")
    async def set_modlog(self, ctx, channel:
        disnake.TextChannel = None):
        """Set the mod log channel."""
        if not await self._check_permissions(ctx):
            return
        
        cfg = self.get_guild_config(ctx.guild.id)
        
        if channel is None:
            cfg["modlog"] = None
            await ctx.send("✅ Mod log channel cleared.", ephemeral=True)
        else:
            cfg["modlog"] = channel.id
            await ctx.send(f"✅ Mod log channel set to {channel.mention}", ephemeral=True)
        
        save_config(self.config)
    
    @commands.slash_command(name="set_messagelog", description="Set the message log channel.")
    async def set_messagelog(self, ctx, channel:
        disnake.TextChannel = None):
        """Set the message log channel."""
        if not await self._check_permissions(ctx):
            return
        
        cfg = self.get_guild_config(ctx.guild.id)
        
        if channel is None:
            cfg["messagelog"] = None
            await ctx.send("✅ Message log channel cleared.", ephemeral=True)
        else:
            cfg["messagelog"] = channel.id
            await ctx.send(f"✅ Message log channel set to {channel.mention}", ephemeral=True)
        
        save_config(self.config)
    
    @commands.slash_command(name="set_vclog", description="Set the voice channel log channel.")
    async def set_vclog(self, ctx, channel:
        disnake.TextChannel = None):
        """Set the voice channel log channel."""
        if not await self._check_permissions(ctx):
            return
        
        cfg = self.get_guild_config(ctx.guild.id)
        
        if channel is None:
            cfg["vclog"] = None
            await ctx.send("✅ VC log channel cleared.", ephemeral=True)
        else:
            cfg["vclog"] = channel.id
            await ctx.send(f"✅ VC log channel set to {channel.mention}", ephemeral=True)
        
        save_config(self.config)
    
    @commands.slash_command(name="set_serverlog", description="Set the server log channel.")
    async def set_serverlog(self, ctx, channel:
        disnake.TextChannel = None):
        """Set the server log channel."""
        if not await self._check_permissions(ctx):
            return
        
        cfg = self.get_guild_config(ctx.guild.id)
        
        if channel is None:
            cfg["serverlog"] = None
            await ctx.send("✅ Server log channel cleared.", ephemeral=True)
        else:
            cfg["serverlog"] = channel.id
            await ctx.send(f"✅ Server log channel set to {channel.mention}", ephemeral=True)
        
        save_config(self.config)
    
    @commands.slash_command(name="set_joinlog", description="Set the member join log channel.")
    async def set_joinlog(self, ctx, channel:
        disnake.TextChannel = None):
        """Set the join log channel."""
        if not await self._check_permissions(ctx):
            return
        
        cfg = self.get_guild_config(ctx.guild.id)
        
        if channel is None:
            cfg["joinlog"] = None
            await ctx.send("✅ Join log channel cleared.", ephemeral=True)
        else:
            cfg["joinlog"] = channel.id
            await ctx.send(f"✅ Join log channel set to {channel.mention}", ephemeral=True)
        
        save_config(self.config)
    
    @commands.slash_command(name="set_leavelog", description="Set the member leave log channel.")
    async def set_leavelog(self, ctx, channel:
        disnake.TextChannel = None):
        """Set the leave log channel."""
        if not await self._check_permissions(ctx):
            return
        
        cfg = self.get_guild_config(ctx.guild.id)
        
        if channel is None:
            cfg["leavelog"] = None
            await ctx.send("✅ Leave log channel cleared.", ephemeral=True)
        else:
            cfg["leavelog"] = channel.id
            await ctx.send(f"✅ Leave log channel set to {channel.mention}", ephemeral=True)
        
        save_config(self.config)
    
    @commands.slash_command(name="view_logs", description="View current log channel settings.")
    async def view_logs(self, ctx):
        """View all log channel settings."""
        if not await self._check_permissions(ctx):
            return
        
        cfg = self.get_guild_config(ctx.guild.id)
        
        embed = disnake.Embed(
            title="📝 Log Channel Settings",
            color=disnake.Color.blurple(),
            timestamp=datetime.utcnow()
        )
        
        channels = {
            "modlog": "🔨 Mod Log",
            "messagelog": "💬 Message Log",
            "vclog": "🎤 VC Log",
            "serverlog": "⚙️ Server Log",
            "joinlog": "✅ Join Log",
            "leavelog": "❌ Leave Log"
        }
        
        for key, name in channels.items():
            channel_id = cfg.get(key)
            if channel_id:
                channel = ctx.guild.get_channel(int(channel_id))
                value = channel.mention if channel else "#deleted"
            else:
                value = "❌ Not set"
            embed.add_field(name=name, value=value, inline=True)
        
        embed.add_field(
            name="⚙️ Settings",
            value=f"Ignore Bots: {'✅ Yes' if cfg.get('modlog_ignore_bots') else '❌ No'}\n"
                  f"Message Ignore Bots: {'✅ Yes' if cfg.get('messagelog_ignore_bots') else '❌ No'}",
            inline=False
        )
        
        await ctx.send(embed=embed, ephemeral=True)
    
    @commands.slash_command(name="logs", description="Open log settings panel.")
    async def logs_panel(self, ctx):
        """Open interactive log settings panel."""
        if not await self._check_permissions(ctx):
            return
        
        embed = disnake.Embed(
            title="⚙️ Logging System",
            description="Configure logging for your server",
            color=disnake.Color.blurple()
        )
        embed.add_field(name="Set Channels", value="Use commands to set log channels:\n"
                                                   "• `!set_modlog #channel`\n"
                                                   "• `!set_messagelog #channel`\n"
                                                   "• `!set_vclog #channel`\n"
                                                   "• `!set_serverlog #channel`\n"
                                                   "• `!set_joinlog #channel`\n"
                                                   "• `!set_leavelog #channel`", inline=False)
        embed.add_field(name="View Settings", value="Use `!view_logs` to see current settings", inline=False)
        
        await ctx.send(embed=embed, ephemeral=True)
    
    async def _check_permissions(self, ctx) -> bool:
        """Check if user has permission to use log commands."""
        if not isinstance(ctx.author, disnake.Member):
            await ctx.send("❌ This command can only be used in a server.", ephemeral=True)
            return False
        if ctx.author.id == ctx.guild.owner_id:
            return True
        if not has_admin_permissions(ctx.author):
            await ctx.send("❌ Only the server owner or an admin can use this command.", ephemeral=True)
            return False
        return True
    
    # ----------------- Event Listeners -----------------
    
    @commands.Cog.listener()
    async def on_message_delete(self, message:
        disnake.Message):
        """Log deleted messages."""
        if not message.guild:
            return
        
        cfg = self.get_guild_config(message.guild.id)
        if not cfg.get("enabled", True):
            return
        
        # Check if event is enabled
        if not cfg.get("categories", {}).get("message_delete", True):
            return
        
        # Check filters
        if cfg.get("messagelog_ignore_bots") and message.author.bot:
            return
        
        if message.channel.id in cfg.get("messagelog_ignore_channels", []):
            return
        
        channel_id = cfg.get("messagelog")
        if not channel_id:
            return
        
        channel = message.guild.get_channel(int(channel_id))
        if not channel:
            return
        
        embed = disnake.Embed(
            title="💬 Message Deleted",
            color=disnake.Color.orange(),
            timestamp=datetime.utcnow()
        )
        embed.set_author(
            name=str(message.author),
            icon_url=message.author.display_avatar.url if message.author.display_avatar else None
        )
        embed.add_field(name="Channel", value=message.channel.mention, inline=True)
        embed.add_field(name="Author", value=f"{message.author.mention} (`{message.author.id}`)", inline=True)
        
        if message.content:
            # Truncate if too long
            content = message.content[:1000] + "..." if len(message.content) > 1000 else message.content
            embed.add_field(name="Content", value=f"```{content}```", inline=False)
        else:
            embed.add_field(name="Content", value="*No text content*", inline=False)
        
        if message.attachments:
            attach_names = ", ".join([a.filename for a in message.attachments])
            embed.add_field(name="Attachments", value=attach_names, inline=False)
        
        await channel.send(embed=embed)
    
    @commands.Cog.listener()
    async def on_message_edit(self, before:
        disnake.Message, after: disnake.Message):
        """Log edited messages."""
        if not before.guild or before.content == after.content:
            return
        
        cfg = self.get_guild_config(before.guild.id)
        if not cfg.get("enabled", True):
            return
        
        if not cfg.get("categories", {}).get("message_edit", True):
            return
        
        if cfg.get("messagelog_ignore_bots") and before.author.bot:
            return
        
        if before.channel.id in cfg.get("messagelog_ignore_channels", []):
            return
        
        channel_id = cfg.get("messagelog")
        if not channel_id:
            return
        
        channel = before.guild.get_channel(int(channel_id))
        if not channel:
            return
        
        embed = disnake.Embed(
            title="✏️ Message Edited",
            color=disnake.Color.yellow(),
            timestamp=datetime.utcnow()
        )
        embed.set_author(
            name=str(before.author),
            icon_url=before.author.display_avatar.url if before.author.display_avatar else None
        )
        embed.add_field(name="Channel", value=before.channel.mention, inline=True)
        embed.add_field(name="Author", value=f"{before.author.mention} (`{before.author.id}`)", inline=True)
        
        # Show before/after
        before_content = before.content[:500] if before.content else "*Empty*"
        after_content = after.content[:500] if after.content else "*Empty*"
        
        embed.add_field(name="Before", value=f"```{before_content}```", inline=False)
        embed.add_field(name="After", value=f"```{after_content}```", inline=False)
        
        embed.add_field(name="Jump", value=f"[Go to message]({after.jump_url})", inline=False)
        
        await channel.send(embed=embed)
    
    @commands.Cog.listener()
    async def on_member_join(self, member:
        disnake.Member):
        """Log member joins."""
        if not member.guild:
            return
        
        cfg = self.get_guild_config(member.guild.id)
        if not cfg.get("enabled", True):
            return
        
        if not cfg.get("categories", {}).get("member_join", True):
            return
        
        # Check filters
        if cfg.get("modlog_ignore_bots") and member.bot:
            return
        
        channel_id = cfg.get("joinlog") or cfg.get("modlog")
        if not channel_id:
            return
        
        channel = member.guild.get_channel(int(channel_id))
        if not channel:
            return
        
        embed = disnake.Embed(
            title="✅ Member Joined",
            color=disnake.Color.green(),
            timestamp=datetime.utcnow()
        )
        embed.set_author(
            name=str(member),
            icon_url=member.display_avatar.url if member.display_avatar else None
        )
        embed.add_field(name="User", value=f"{member.mention}\n`{member.id}`", inline=True)
        embed.add_field(name="Account Created", value=self._format_timestamp(member.created_at), inline=True)
        
        # Check if this is an invite join (would need to track invites)
        # For now, just show basic info
        
        await channel.send(embed=embed)
    
    @commands.Cog.listener()
    async def on_member_remove(self, member:
        disnake.Member):
        """Log member leaves/kicks."""
        if not member.guild:
            return
        
        cfg = self.get_guild_config(member.guild.id)
        if not cfg.get("enabled", True):
            return
        
        if not cfg.get("categories", {}).get("member_leave", True):
            return
        
        # Try to determine if it was a kick
        async for entry in member.guild.audit_logs(action=disnake.AuditLogAction.kick, limit=1):
            if entry.target.id == member.id:
                # It was a kick, handled by on_member_ban/unban or a separate handler
                return
        
        channel_id = cfg.get("leavelog") or cfg.get("modlog")
        if not channel_id:
            return
        
        channel = member.guild.get_channel(int(channel_id))
        if not channel:
            return
        
        embed = disnake.Embed(
            title="❌ Member Left",
            color=disnake.Color.red(),
            timestamp=datetime.utcnow()
        )
        embed.set_author(
            name=str(member),
            icon_url=member.display_avatar.url if member.display_avatar else None
        )
        embed.add_field(name="User", value=f"{member.mention}\n`{member.id}`", inline=True)
        
        if hasattr(member, 'joined_at') and member.joined_at:
            embed.add_field(name="Joined At", value=self._format_timestamp(member.joined_at), inline=True)
        
        await channel.send(embed=embed)
    
    @commands.Cog.listener()
    async def on_member_update(self, before:
        disnake.Member, after: disnake.Member):
        """Log member updates (nickname, roles, etc.)."""
        if not before.guild:
            return
        
        cfg = self.get_guild_config(before.guild.id)
        if not cfg.get("enabled", True):
            return
        
        if not cfg.get("categories", {}).get("member_update", True):
            return
        
        if cfg.get("modlog_ignore_bots") and before.bot:
            return
        
        channel_id = cfg.get("modlog")
        if not channel_id:
            return
        
        channel = before.guild.get_channel(int(channel_id))
        if not channel:
            return
        
        changes = []
        
        # Check role changes
        if before.roles != after.roles:
            added_roles = set(after.roles) - set(before.roles)
            removed_roles = set(before.roles) - set(after.roles)
            
            if added_roles:
                role_names = ", ".join([r.mention for r in added_roles])
                changes.append(f"**Added roles:** {role_names}")
            if removed_roles:
                role_names = ", ".join([r.mention for r in removed_roles])
                changes.append(f"**Removed roles:** {role_names}")
        
        # Check nickname changes
        if before.nick != after.nick:
            changes.append(f"**Nickname:** {before.nick} → {after.nick}")
        
        # Check timeout changes
        # disnake calls discord.py's `timed_out_until` `current_timeout`
        if before.current_timeout != after.current_timeout:
            if after.current_timeout:
                changes.append(f"**Timed out until:** {self._format_timestamp(after.current_timeout)}")
            else:
                changes.append("**Timeout removed**")
        
        if not changes:
            return
        
        embed = disnake.Embed(
            title="👤 Member Updated",
            color=disnake.Color.blue(),
            timestamp=datetime.utcnow()
        )
        embed.set_author(
            name=str(after),
            icon_url=after.display_avatar.url if after.display_avatar else None
        )
        embed.add_field(name="User", value=f"{after.mention}\n`{after.id}`", inline=True)
        embed.add_field(name="Changes", value="\n".join(changes), inline=False)
        
        await channel.send(embed=embed)
    
    @commands.Cog.listener()
    async def on_guild_channel_create(self, channel):
        """Log channel creation."""
        if not channel.guild:
            return
        
        cfg = self.get_guild_config(channel.guild.id)
        if not cfg.get("enabled", True):
            return
        
        if not cfg.get("categories", {}).get("channel_create", True):
            return
        
        channel_id = cfg.get("serverlog")
        if not channel_id:
            return
        
        log_channel = channel.guild.get_channel(int(channel_id))
        if not log_channel:
            return
        
        embed = disnake.Embed(
            title="📝 Channel Created",
            color=disnake.Color.green(),
            timestamp=datetime.utcnow()
        )
        embed.add_field(name="Channel", value=f"{channel.mention}\n`{channel.name}`", inline=True)
        embed.add_field(name="Type", value=str(channel.type).capitalize(), inline=True)
        
        await log_channel.send(embed=embed)
    
    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel):
        """Log channel deletion."""
        if not channel.guild:
            return
        
        cfg = self.get_guild_config(channel.guild.id)
        if not cfg.get("enabled", True):
            return
        
        if not cfg.get("categories", {}).get("channel_delete", True):
            return
        
        channel_id = cfg.get("serverlog")
        if not channel_id:
            return
        
        log_channel = channel.guild.get_channel(int(channel_id))
        if not log_channel:
            return
        
        embed = disnake.Embed(
            title="🗑️ Channel Deleted",
            color=disnake.Color.red(),
            timestamp=datetime.utcnow()
        )
        embed.add_field(name="Channel Name", value=f"`{channel.name}`", inline=True)
        embed.add_field(name="Type", value=str(channel.type).capitalize(), inline=True)
        
        await log_channel.send(embed=embed)
    
    @commands.Cog.listener()
    async def on_guild_channel_update(self, before, after):
        """Log channel updates."""
        if not before.guild:
            return
        
        cfg = self.get_guild_config(before.guild.id)
        if not cfg.get("enabled", True):
            return
        
        if not cfg.get("categories", {}).get("channel_update", True):
            return
        
        changes = []
        
        if before.name != after.name:
            changes.append(f"**Name:** {before.name} → {after.name}")
        
        before_topic = getattr(before, "topic", None)
        after_topic = getattr(after, "topic", None)
        if before_topic != after_topic:
            changes.append(f"**Topic:** {before_topic or 'None'} -> {after_topic or 'None'}")
        
        if before.category != after.category:
            changes.append(f"**Category:** {before.category} → {after.category}")
        
        if not changes:
            return
        
        channel_id = cfg.get("serverlog")
        if not channel_id:
            return
        
        log_channel = before.guild.get_channel(int(channel_id))
        if not log_channel:
            return
        
        embed = disnake.Embed(
            title="✏️ Channel Updated",
            color=disnake.Color.yellow(),
            timestamp=datetime.utcnow()
        )
        embed.add_field(name="Channel", value=after.mention, inline=True)
        embed.add_field(name="Changes", value="\n".join(changes), inline=False)
        
        await log_channel.send(embed=embed)
    
    @commands.Cog.listener()
    async def on_guild_role_create(self, role:
        disnake.Role):
        """Log role creation."""
        if not role.guild:
            return
        
        cfg = self.get_guild_config(role.guild.id)
        if not cfg.get("enabled", True):
            return
        
        if not cfg.get("categories", {}).get("role_create", True):
            return
        
        channel_id = cfg.get("serverlog")
        if not channel_id:
            return
        
        log_channel = role.guild.get_channel(int(channel_id))
        if not log_channel:
            return
        
        embed = disnake.Embed(
            title="📝 Role Created",
            color=disnake.Color.green(),
            timestamp=datetime.utcnow()
        )
        embed.add_field(name="Role", value=f"{role.mention}\n`{role.name}`", inline=True)
        embed.add_field(name="Color", value=str(role.color), inline=True)
        
        await log_channel.send(embed=embed)
    
    @commands.Cog.listener()
    async def on_guild_role_delete(self, role:
        disnake.Role):
        """Log role deletion."""
        if not role.guild:
            return
        
        cfg = self.get_guild_config(role.guild.id)
        if not cfg.get("enabled", True):
            return
        
        if not cfg.get("categories", {}).get("role_delete", True):
            return
        
        channel_id = cfg.get("serverlog")
        if not channel_id:
            return
        
        log_channel = role.guild.get_channel(int(channel_id))
        if not log_channel:
            return
        
        embed = disnake.Embed(
            title="🗑️ Role Deleted",
            color=disnake.Color.red(),
            timestamp=datetime.utcnow()
        )
        embed.add_field(name="Role Name", value=f"`{role.name}`", inline=True)
        embed.add_field(name="Color", value=str(role.color), inline=True)
        
        await log_channel.send(embed=embed)
    
    @commands.Cog.listener()
    async def on_guild_role_update(self, before:
        disnake.Role, after: disnake.Role):
        """Log role updates."""
        if not before.guild:
            return
        
        cfg = self.get_guild_config(before.guild.id)
        if not cfg.get("enabled", True):
            return
        
        if not cfg.get("categories", {}).get("role_update", True):
            return
        
        changes = []
        
        if before.name != after.name:
            changes.append(f"**Name:** {before.name} → {after.name}")
        
        if before.color != after.color:
            changes.append(f"**Color:** {before.color} → {after.color}")
        
        if before.permissions != after.permissions:
            changes.append("**Permissions updated**")
        
        if before.hoist != after.hoist:
            changes.append(f"**Hoist:** {before.hoist} → {after.hoist}")
        
        if not changes:
            return
        
        channel_id = cfg.get("serverlog")
        if not channel_id:
            return
        
        log_channel = before.guild.get_channel(int(channel_id))
        if not log_channel:
            return
        
        embed = disnake.Embed(
            title="✏️ Role Updated",
            color=disnake.Color.yellow(),
            timestamp=datetime.utcnow()
        )
        embed.add_field(name="Role", value=after.mention, inline=True)
        embed.add_field(name="Changes", value="\n".join(changes), inline=False)
        
        await log_channel.send(embed=embed)
    
    @commands.Cog.listener()
    async def on_voice_state_update(self, member:
        disnake.Member, before: disnake.VoiceState, after: disnake.VoiceState):
        """Log voice channel updates."""
        if not member.guild:
            return
        
        cfg = self.get_guild_config(member.guild.id)
        if not cfg.get("enabled", True):
            return
        
        # Determine what happened
        if before.channel is None and after.channel is not None:
            # Joined voice
            if not cfg.get("categories", {}).get("voice_join", True):
                return
            event_type = "🎤 Joined Voice"
            color = disnake.Color.green()
            details = f"Channel: {after.channel.mention}"
        
        elif before.channel is not None and after.channel is None:
            # Left voice
            if not cfg.get("categories", {}).get("voice_leave", True):
                return
            event_type = "🔌 Left Voice"
            color = disnake.Color.red()
            details = f"Channel: {before.channel.mention}"
        
        elif before.channel != after.channel:
            # Moved voice
            if not cfg.get("categories", {}).get("voice_move", True):
                return
            event_type = "🔄 Voice Moved"
            color = disnake.Color.yellow()
            details = f"From: {before.channel.mention} → To: {after.channel.mention}"
        
        else:
            return
        
        channel_id = cfg.get("vclog")
        if not channel_id:
            return
        
        log_channel = member.guild.get_channel(int(channel_id))
        if not log_channel:
            return
        
        embed = disnake.Embed(
            title=event_type,
            color=color,
            timestamp=datetime.utcnow()
        )
        embed.set_author(
            name=str(member),
            icon_url=member.display_avatar.url if member.display_avatar else None
        )
        embed.add_field(name="User", value=f"{member.mention}", inline=True)
        embed.add_field(name="Details", value=details, inline=False)
        
        await log_channel.send(embed=embed)
    
    @commands.Cog.listener()
    async def on_member_ban(self, guild:
        disnake.Guild, user: disnake.User):
        """Log bans."""
        cfg = self.get_guild_config(guild.id)
        if not cfg.get("enabled", True):
            return
        
        if not cfg.get("categories", {}).get("ban", True):
            return
        
        channel_id = cfg.get("modlog")
        if not channel_id:
            return
        
        channel = guild.get_channel(int(channel_id))
        if not channel:
            return
        
        # Get ban reason from audit log
        async for entry in guild.audit_logs(action=disnake.AuditLogAction.ban, limit=1):
            if entry.target.id == user.id:
                reason = entry.reason or "No reason"
                moderator = entry.user
                break
        else:
            reason = "Unknown"
            moderator = None
        
        embed = disnake.Embed(
            title="🔨 Member Banned",
            color=disnake.Color.red(),
            timestamp=datetime.utcnow()
        )
        embed.add_field(name="User", value=f"{user.mention}\n`{user.id}`", inline=True)
        if moderator:
            embed.add_field(name="Moderator", value=f"{moderator.mention}", inline=True)
        embed.add_field(name="Reason", value=reason, inline=False)
        
        await channel.send(embed=embed)
    
    @commands.Cog.listener()
    async def on_member_unban(self, guild:
        disnake.Guild, user: disnake.User):
        """Log unbans."""
        cfg = self.get_guild_config(guild.id)
        if not cfg.get("enabled", True):
            return
        
        if not cfg.get("categories", {}).get("unban", True):
            return
        
        channel_id = cfg.get("modlog")
        if not channel_id:
            return
        
        channel = guild.get_channel(int(channel_id))
        if not channel:
            return
        
        embed = disnake.Embed(
            title="🔓 Member Unbanned",
            color=disnake.Color.green(),
            timestamp=datetime.utcnow()
        )
        embed.add_field(name="User", value=f"{user.mention}\n`{user.id}`", inline=True)
        
        await channel.send(embed=embed)
    
    @commands.Cog.listener()
    async def on_guild_emojis_update(self, guild:
        disnake.Guild, before, after):
        """Log emoji/sticker updates."""
        cfg = self.get_guild_config(guild.id)
        if not cfg.get("enabled", True):
            return
        
        if not cfg.get("categories", {}).get("emoji_update", True):
            return
        
        added = set(after) - set(before)
        removed = set(before) - set(after)
        
        if not added and not removed:
            return
        
        channel_id = cfg.get("serverlog")
        if not channel_id:
            return
        
        log_channel = guild.get_channel(int(channel_id))
        if not log_channel:
            return
        
        changes = []
        if added:
            changes.append(f"**Added:** {', '.join([str(e) for e in added])}")
        if removed:
            changes.append(f"**Removed:** {', '.join([str(e) for e in removed])}")
        
        embed = disnake.Embed(
            title="😀 Emojis Updated",
            color=disnake.Color.blue(),
            timestamp=datetime.utcnow()
        )
        embed.add_field(name="Changes", value="\n".join(changes), inline=False)
        
        await log_channel.send(embed=embed)
    
    @commands.Cog.listener()
    async def on_guild_update(self, before:
        disnake.Guild, after: disnake.Guild):
        """Log server updates."""
        cfg = self.get_guild_config(before.id)
        if not cfg.get("enabled", True):
            return
        
        if not cfg.get("categories", {}).get("guild_update", True):
            return
        
        changes = []
        
        if before.name != after.name:
            changes.append(f"**Name:** {before.name} → {after.name}")
        
        if before.icon != after.icon:
            changes.append("**Icon changed**")
        
        if before.banner != after.banner:
            changes.append("**Banner changed**")
        
        if before.splash != after.splash:
            changes.append("**Splash changed**")
        
        if before.verification_level != after.verification_level:
            changes.append(f"**Verification:** {before.verification_level} → {after.verification_level}")
        
        if before.explicit_content_filter != after.explicit_content_filter:
            changes.append(f"**Content Filter:** {before.explicit_content_filter} → {after.explicit_content_filter}")
        
        if not changes:
            return
        
        channel_id = cfg.get("serverlog")
        if not channel_id:
            return
        
        log_channel = before.get_channel(int(channel_id))
        if not log_channel:
            return
        
        embed = disnake.Embed(
            title="⚙️ Server Updated",
            color=disnake.Color.yellow(),
            timestamp=datetime.utcnow()
        )
        embed.add_field(name="Changes", value="\n".join(changes), inline=False)
        
        await log_channel.send(embed=embed)


def setup(bot):
    """Setup function for the cog."""
    bot.add_cog(LogCog(bot))

