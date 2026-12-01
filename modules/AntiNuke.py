# AntiNuke.py
import disnake
import os
import json
import asyncio
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Union, Any
from pathlib import Path
from collections import defaultdict

from disnake.ext import commands
from disnake import ui

# Add the parent directory to the path so we can import utils.permissions
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from utils.permissions import is_admin
from utils.permissions import is_bot_owner


# --------------------------------------------------------------------------- #
#                         Configuration Management                           #
# --------------------------------------------------------------------------- #

CONFIG_PATH = Path("modules/AntiNukeConfig.json")

DEFAULT_CONFIG = {
    "enabled": True,
    "ban_limit": 3,
    "kick_limit": 3,
    "channel_delete_limit": 2,
    "channel_create_limit": 10,
    "role_delete_limit": 2,
    "role_create_limit": 10,
    "webhook_create_limit": 2,
    "emoji_create_limit": 2,
    "bot_add_limit": 2,
    "strict_mode": True,
    "quarantine_new_bots": True,
    "trusted_bots": [],
    "instant_channel_delete": True,
    "instant_role_delete": True,
    "instant_bot_role_grant": True,
    "emergency_lockdown_on_trigger": True,
    "cross_action_limit": 2,
    "new_bot_watch_seconds": 300,
    "dangerous_role_update_limit": 1,
    "dangerous_role_grant_limit": 1,
    "guild_update_limit": 1,
    "auto_backup_enabled": True,
    "auto_backup_interval_minutes": 30,
    "auto_restore_on_trigger": True,
    "auto_restore_delay_seconds": 3,
    "max_recovery_backups": 5,
    "auto_message_backup_enabled": True,
    "auto_message_backup_interval_hours": 6,
    "max_message_recovery_backups": 2,
    "auto_restore_messages_on_trigger": True,
    "interval": 10,  # seconds
    "punishment": "ban",  # ban, kick, warn
    "modlog_channel": None,
    "whitelist": [],  # list of user IDs
    "whitelist_roles": [],  # list of role IDs
    "lockdown": False,
    "auto_recovery": True,
    "reset_on_punish": True
}


def load_antinuke_config() -> Dict:
    """Load anti-nuke configuration from JSON file."""
    if CONFIG_PATH.exists():
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            try:
                data = json.load(f)
                # Return guilds dictionary
                return data.get("guilds", {})
            except json.JSONDecodeError:
                return {}
    return {}


def save_antinuke_config(guilds: Dict) -> None:
    """Save anti-nuke configuration to JSON file."""
    data = {"guilds": guilds}
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


def get_guild_config(guild_id: int) -> Dict:
    """Get configuration for a specific guild."""
    guilds = load_antinuke_config()
    gid = str(guild_id)
    if gid not in guilds:
        guilds[gid] = DEFAULT_CONFIG.copy()
        save_antinuke_config(guilds)
    return guilds[gid]


def update_guild_config(guild_id: int, updates: Dict) -> Dict:
    """Update configuration for a specific guild."""
    guilds = load_antinuke_config()
    gid = str(guild_id)
    if gid not in guilds:
        guilds[gid] = DEFAULT_CONFIG.copy()
    guilds[gid].update(updates)
    save_antinuke_config(guilds)
    return guilds[gid]


# --------------------------------------------------------------------------- #
#                            Action Tracking                                  #
# --------------------------------------------------------------------------- #

class ActionTracker:
    """Track user actions for rate limiting."""
    
    def __init__(self):
        self.ban_actions: Dict[int, List[datetime]] = defaultdict(list)
        self.kick_actions: Dict[int, List[datetime]] = defaultdict(list)
        self.channel_delete_actions: Dict[int, List[datetime]] = defaultdict(list)
        self.channel_create_actions: Dict[int, List[datetime]] = defaultdict(list)
        self.role_delete_actions: Dict[int, List[datetime]] = defaultdict(list)
        self.role_create_actions: Dict[int, List[datetime]] = defaultdict(list)
        self.webhook_actions: Dict[int, List[datetime]] = defaultdict(list)
        self.emoji_actions: Dict[int, List[datetime]] = defaultdict(list)
        self.bot_add_actions: Dict[int, List[datetime]] = defaultdict(list)
        self.dangerous_role_update_actions: Dict[int, List[datetime]] = defaultdict(list)
        self.dangerous_role_grant_actions: Dict[int, List[datetime]] = defaultdict(list)
        self.guild_update_actions: Dict[int, List[datetime]] = defaultdict(list)
        self.signal_actions: Dict[int, List[datetime]] = defaultdict(list)
    
    def _clean_old_actions(self, action_list: List[datetime], interval: int) -> List[datetime]:
        """Remove actions older than the interval."""
        cutoff = datetime.now() - timedelta(seconds=interval)
        return [t for t in action_list if t > cutoff]
    
    def record_action(self, action_type: str, user_id: int, interval: int) -> int:
        """Record an action and return the count within the interval."""
        action_map = {
            "ban": self.ban_actions,
            "kick": self.kick_actions,
            "channel_delete": self.channel_delete_actions,
            "channel_create": self.channel_create_actions,
            "role_delete": self.role_delete_actions,
            "role_create": self.role_create_actions,
            "webhook": self.webhook_actions,
            "emoji": self.emoji_actions,
            "bot_add": self.bot_add_actions,
            "dangerous_role_update": self.dangerous_role_update_actions,
            "dangerous_role_grant": self.dangerous_role_grant_actions,
            "guild_update": self.guild_update_actions,
        }
        
        tracker = action_map.get(action_type)
        if tracker is None:
            return 0
        
        tracker[user_id].append(datetime.now())
        tracker[user_id] = self._clean_old_actions(tracker[user_id], interval)
        return len(tracker[user_id])
    
    def get_count(self, action_type: str, user_id: int, interval: int) -> int:
        """Get the count of actions within the interval."""
        action_map = {
            "ban": self.ban_actions,
            "kick": self.kick_actions,
            "channel_delete": self.channel_delete_actions,
            "channel_create": self.channel_create_actions,
            "role_delete": self.role_delete_actions,
            "role_create": self.role_create_actions,
            "webhook": self.webhook_actions,
            "emoji": self.emoji_actions,
            "bot_add": self.bot_add_actions,
            "dangerous_role_update": self.dangerous_role_update_actions,
            "dangerous_role_grant": self.dangerous_role_grant_actions,
            "guild_update": self.guild_update_actions,
        }
        
        tracker = action_map.get(action_type)
        if tracker is None:
            return 0
        
        tracker[user_id] = self._clean_old_actions(tracker.get(user_id, []), interval)
        return len(tracker[user_id])
    
    def reset_user(self, action_type: str, user_id: int) -> None:
        """Reset all actions for a user."""
        action_map = {
            "ban": self.ban_actions,
            "kick": self.kick_actions,
            "channel_delete": self.channel_delete_actions,
            "channel_create": self.channel_create_actions,
            "role_delete": self.role_delete_actions,
            "role_create": self.role_create_actions,
            "webhook": self.webhook_actions,
            "emoji": self.emoji_actions,
            "bot_add": self.bot_add_actions,
            "dangerous_role_update": self.dangerous_role_update_actions,
            "dangerous_role_grant": self.dangerous_role_grant_actions,
            "guild_update": self.guild_update_actions,
        }
        
        tracker = action_map.get(action_type)
        if tracker and user_id in tracker:
            del tracker[user_id]
    
    def reset_all(self, user_id: int) -> None:
        """Reset all actions for a user."""
        for tracker in [self.ban_actions, self.kick_actions, self.channel_delete_actions,
                        self.channel_create_actions, self.role_delete_actions, self.role_create_actions,
                        self.webhook_actions, self.emoji_actions, self.bot_add_actions,
                        self.dangerous_role_update_actions, self.dangerous_role_grant_actions,
                        self.guild_update_actions, self.signal_actions]:
            if user_id in tracker:
                del tracker[user_id]

    def record_signal(self, user_id: int, interval: int) -> int:
        """Record any suspicious signal across action types."""
        self.signal_actions[user_id].append(datetime.now())
        self.signal_actions[user_id] = self._clean_old_actions(self.signal_actions[user_id], interval)
        return len(self.signal_actions[user_id])


# Global action tracker
action_tracker = ActionTracker()


# --------------------------------------------------------------------------- #
#                            AntiNuke Cog                                     #
# --------------------------------------------------------------------------- #

class AntiNuke(commands.Cog):
    """Anti-Nuke protection system similar to Wick."""
    
    def __init__(self, bot):
        self.bot = bot
        self.logger = bot.logger if hasattr(bot, 'logger') else None
        self._punished_users = set()
        self._recent_bot_adds: Dict[int, Dict[int, datetime]] = defaultdict(dict)
        self._last_auto_backup: Dict[int, datetime] = {}
        self._last_msg_backup: Dict[int, datetime] = {}
        self._restore_locks = set()
        self._restoring_guilds = set()
        self._auto_backup_task: Optional[asyncio.Task] = None

    async def cog_load(self):
        if self._auto_backup_task is None or self._auto_backup_task.done():
            self._auto_backup_task = asyncio.create_task(self.auto_backup_worker())

    async def cog_unload(self):
        if self._auto_backup_task and not self._auto_backup_task.done():
            self._auto_backup_task.cancel()

    def begin_maintenance(self, guild_id: int) -> None:
        """Temporarily suppress AntiNuke while trusted bot maintenance runs."""
        self._restoring_guilds.add(int(guild_id))

    def end_maintenance(self, guild_id: int) -> None:
        self._restoring_guilds.discard(int(guild_id))

    def is_maintenance_active(self, guild_id: int) -> bool:
        return int(guild_id) in self._restoring_guilds

    DANGEROUS_PERMISSION_NAMES = {
        "administrator",
        "manage_guild",
        "manage_roles",
        "manage_channels",
        "manage_webhooks",
        "ban_members",
        "kick_members",
        "manage_messages",
        "manage_emojis",
        "manage_emojis_and_stickers",
        "manage_guild_expressions",
    }

    def _permission_value(self, permissions: disnake.Permissions, name: str) -> bool:
        return bool(getattr(permissions, name, False))

    def has_dangerous_permissions(self, permissions: disnake.Permissions) -> bool:
        """Return True if a permission set can meaningfully damage the guild."""
        return any(self._permission_value(permissions, name) for name in self.DANGEROUS_PERMISSION_NAMES)

    def member_has_dangerous_permissions(self, member: disnake.Member) -> bool:
        return self.has_dangerous_permissions(member.guild_permissions)

    def role_gained_dangerous_permissions(self, before: disnake.Role, after: disnake.Role) -> bool:
        """Detect a role edit that newly grants destructive permissions."""
        for name in self.DANGEROUS_PERMISSION_NAMES:
            if not self._permission_value(before.permissions, name) and self._permission_value(after.permissions, name):
                return True
        return False

    def member_gained_dangerous_role(self, before: disnake.Member, after: disnake.Member) -> bool:
        before_role_ids = {role.id for role in before.roles}
        for role in after.roles:
            if role.id not in before_role_ids and self.has_dangerous_permissions(role.permissions):
                return True
        return False

    def remember_recent_bot(self, guild_id: int, bot_id: int) -> None:
        self._recent_bot_adds[guild_id][bot_id] = datetime.now()

    def is_recent_bot(self, guild_id: int, bot_id: int, config: Dict) -> bool:
        joined_at = self._recent_bot_adds.get(guild_id, {}).get(bot_id)
        if not joined_at:
            return False
        return (datetime.now() - joined_at).total_seconds() <= config.get("new_bot_watch_seconds", 300)

    async def fetch_audit_actor(
        self,
        guild: disnake.Guild,
        action: disnake.AuditLogAction,
        *,
        target_id: Optional[int] = None,
        attempts: int = 4,
        delay: float = 0.35,
    ) -> Optional[disnake.AuditLogEntry]:
        """Fetch the newest matching audit-log entry, retrying for Discord audit lag."""
        for attempt in range(attempts):
            try:
                async for entry in guild.audit_logs(action=action, limit=5):
                    if not entry.user:
                        continue
                    if entry.user.id == getattr(self.bot.user, "id", None):
                        continue
                    if guild.id in self._restoring_guilds:
                        return None
                    if target_id is not None and getattr(entry.target, "id", None) != target_id:
                        continue
                    return entry
            except Exception as e:
                if self.logger:
                    self.logger.warning("AntiNuke audit lookup failed in %s: %s", guild.id, e)

            if attempt < attempts - 1:
                await asyncio.sleep(delay)
        return None

    async def emergency_lockdown(self, guild: disnake.Guild, reason: str) -> None:
        """Best-effort emergency lockdown to slow damage while punishment happens."""
        try:
            everyone = guild.default_role
            perms = everyone.permissions
            changed = False
            for name in (
                "send_messages",
                "create_public_threads",
                "create_private_threads",
                "connect",
                "add_reactions",
            ):
                if hasattr(perms, name) and getattr(perms, name):
                    setattr(perms, name, False)
                    changed = True
            if changed:
                await everyone.edit(permissions=perms, reason=f"Anti-Nuke lockdown: {reason}")
        except Exception as e:
            if self.logger:
                self.logger.warning("AntiNuke lockdown failed in %s: %s", guild.id, e)

    async def quarantine_bot(self, member: disnake.Member, config: Dict, reason: str) -> bool:
        """Remove an untrusted bot as quickly as Discord permissions allow."""
        if not member.bot:
            return False
        if member.id in config.get("trusted_bots", []):
            return False

        try:
            await member.ban(reason=f"Anti-Nuke bot quarantine: {reason}")
            return True
        except Exception:
            try:
                await member.kick(reason=f"Anti-Nuke bot quarantine: {reason}")
                return True
            except Exception as e:
                if self.logger:
                    self.logger.warning("Failed to quarantine bot %s in %s: %s", member.id, member.guild.id, e)
        return False

    async def maybe_trigger(
        self,
        guild: disnake.Guild,
        offender_id: int,
        action_key: str,
        action_label: str,
        config: Dict,
        *,
        instant: bool = False,
    ) -> int:
        """Record an action and punish when threshold/instant mode requires it."""
        interval = config.get("interval", 10)
        limit = config.get(f"{action_key}_limit", 1)
        if config.get("strict_mode", True):
            limit = min(limit, 1 if instant else limit)

        count = action_tracker.record_action(action_key, offender_id, interval)
        signal_count = action_tracker.record_signal(offender_id, interval)
        cross_limit = config.get("cross_action_limit", 2)
        # `count > limit`: punish only when the allowance is EXCEEDED, not on
        # the exact limit. `instant` still overrides for genuinely instant
        # threats (mass-ban bursts, etc.).
        if instant or count > limit or signal_count >= cross_limit:
            if config.get("emergency_lockdown_on_trigger", True):
                await self.emergency_lockdown(guild, action_label)
            offender = guild.get_member(offender_id)
            if offender:
                await self.apply_punishment(guild, offender, action_label, config)
            if config.get("auto_restore_on_trigger", True):
                self.schedule_auto_restore(guild, action_label, config)
        return count

    async def auto_backup_worker(self) -> None:
        """Periodically create structural + rolling message/file recovery backups for protected guilds."""
        await self.bot.wait_until_ready()
        while not self.bot.is_closed():
            try:
                now = datetime.now()
                for guild in list(self.bot.guilds):
                    config = get_guild_config(guild.id)
                    if not config.get("enabled", True) or not config.get("auto_backup_enabled", True):
                        continue

                    interval = max(5, int(config.get("auto_backup_interval_minutes", 30)))
                    last = self._last_auto_backup.get(guild.id)
                    if not last or (now - last).total_seconds() >= interval * 60:
                        path = await self.create_recovery_backup(guild, "scheduled")
                        if path:
                            self._last_auto_backup[guild.id] = now
                            await self.rotate_recovery_backups(guild.id, int(config.get("max_recovery_backups", 5)))

                    # Rolling message + file recovery archive (less frequent to protect disk & API limits)
                    if config.get("auto_message_backup_enabled", True):
                        msg_interval_h = max(1, int(config.get("auto_message_backup_interval_hours", 6)))
                        last_msg = self._last_msg_backup.get(guild.id)
                        if not last_msg or (now - last_msg).total_seconds() >= msg_interval_h * 3600:
                            mpath = await self.create_message_recovery_backup(guild, "scheduled")
                            if mpath:
                                self._last_msg_backup[guild.id] = now
                                await self.rotate_message_recovery_backups(
                                    guild.id, int(config.get("max_message_recovery_backups", 2))
                                )
            except asyncio.CancelledError:
                raise
            except Exception as e:
                if self.logger:
                    self.logger.warning("AntiNuke auto-backup worker failed: %s", e)
            await asyncio.sleep(60)

    async def create_recovery_backup(self, guild: disnake.Guild, reason: str) -> Optional[Path]:
        """Create a Galix backup with live server blueprint for nuke recovery."""
        backup_cog = self.bot.get_cog("BackupRestore")
        if not backup_cog:
            if self.logger:
                self.logger.warning("Cannot create AntiNuke recovery backup: BackupRestore cog is not loaded")
            return None

        try:
            from modules.backup_restore import BackupEngine, BackupFormat

            engine = BackupEngine(self.bot)
            server_blueprint = await backup_cog._snapshot_guild_structure(guild)
            extra_payload = {
                "server_blueprint": server_blueprint,
                "guild_structure": server_blueprint,
                "recovery_backup": True,
                "recovery_reason": reason,
            }
            return await asyncio.to_thread(
                engine.create_backup,
                guild.id,
                BackupFormat.JSON,
                6,
                None,
                extra_payload,
            )
        except Exception as e:
            if self.logger:
                self.logger.warning("Failed to create AntiNuke recovery backup for %s: %s", guild.id, e)
            return None

    async def create_message_recovery_backup(self, guild: disnake.Guild, reason: str) -> Optional[Path]:
        """Create a rolling ZIP archive of all messages & sent files for nuke recovery."""
        backup_cog = self.bot.get_cog("BackupRestore")
        if not backup_cog or not hasattr(backup_cog, "_snapshot_messages_and_files"):
            return None

        try:
            from modules.backup_restore import BackupConfig, BackupEngine, BackupFormat

            bcfg = BackupConfig.get_guild_config(guild.id)
            max_mb = int(bcfg.get("max_attachment_mb", 25) or 25)
            msg_archive, blobs = await backup_cog._snapshot_messages_and_files(
                guild,
                limit_per_channel=None,
                max_attachment_mb=max_mb,
            )
            engine = BackupEngine(self.bot)
            extra_payload = {
                "_filename_prefix": "messages",
                "messages_archive": msg_archive,
                "_attachment_blobs": blobs,
                "recovery_backup": True,
                "recovery_reason": reason,
            }
            return await asyncio.to_thread(
                engine.create_backup,
                guild.id,
                BackupFormat.ZIP,
                int(bcfg.get("compression_level", 6) or 6),
                None,
                extra_payload,
            )
        except Exception as e:
            if self.logger:
                self.logger.warning("Failed to create AntiNuke message recovery backup for %s: %s", guild.id, e)
            return None

    async def rotate_recovery_backups(self, guild_id: int, keep: int) -> None:
        """Keep recent normal backups; never touches pre_restore files."""
        try:
            from modules.backup_restore import BackupEngine

            engine = BackupEngine(self.bot)
            backups_dir = engine._get_backups_dir(guild_id)
            backups = sorted(
                [p for p in backups_dir.iterdir() if p.is_file() and p.name.startswith("backup_") and p.suffix.lower() in {".json", ".zip"}],
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )
            for old in backups[max(1, keep):]:
                try:
                    old.unlink()
                except Exception:
                    pass
        except Exception as e:
            if self.logger:
                self.logger.warning("Failed rotating AntiNuke recovery backups for %s: %s", guild_id, e)

    async def rotate_message_recovery_backups(self, guild_id: int, keep: int) -> None:
        """Keep only the newest N rolling message/file recovery archives for a guild."""
        try:
            from modules.backup_restore import BackupEngine

            engine = BackupEngine(self.bot)
            backups_dir = engine._get_backups_dir(guild_id)
            archives = sorted(
                [p for p in backups_dir.iterdir() if p.is_file() and p.name.startswith("messages_") and p.suffix.lower() == ".zip"],
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )
            for old in archives[max(1, keep):]:
                try:
                    old.unlink()
                except Exception:
                    pass
        except Exception as e:
            if self.logger:
                self.logger.warning("Failed rotating AntiNuke message backups for %s: %s", guild_id, e)

    @staticmethod
    def _find_latest_message_backup(backups_dir: Path, backup_cog) -> Optional[Path]:
        """Return the newest local ZIP backup containing messages_archive.json."""
        candidates = sorted(
            [p for p in backups_dir.iterdir() if p.is_file() and p.suffix.lower() == ".zip"],
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        for p in candidates:
            if backup_cog._load_messages_archive_from_backup(p) is not None:
                return p
        return None

    def schedule_auto_restore(self, guild: disnake.Guild, reason: str, config: Dict) -> None:
        if guild.id in self._restore_locks:
            return
        self._restore_locks.add(guild.id)
        delay = max(0, int(config.get("auto_restore_delay_seconds", 3)))
        asyncio.create_task(self.auto_restore_latest_backup(guild, reason, delay))

    async def auto_restore_latest_backup(self, guild: disnake.Guild, reason: str, delay: int) -> None:
        """Restore the latest known-good structural backup (and messages/files for recreated channels) after a nuke trigger."""
        try:
            if delay:
                await asyncio.sleep(delay)

            backup_cog = self.bot.get_cog("BackupRestore")
            if not backup_cog:
                return

            from modules.backup_restore import BackupEngine

            engine = BackupEngine(self.bot)
            backups_dir = engine._get_backups_dir(guild.id)
            backups = sorted(
                [p for p in backups_dir.iterdir() if p.is_file() and p.name.startswith("backup_") and p.suffix.lower() in {".json", ".zip"}],
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )
            if not backups:
                await self.log_antinuke(
                    guild,
                    disnake.Embed(
                        title="🛡️ Auto-Restore Failed",
                        description="No recovery backup exists yet.",
                        color=disnake.Color.red(),
                        timestamp=datetime.utcnow(),
                    ),
                )
                return

            config = get_guild_config(guild.id)
            backup_path = backups[0]
            structure_payload = await asyncio.to_thread(backup_cog._load_guild_structure_from_backup, backup_path)
            success = await asyncio.to_thread(engine.restore_backup, guild.id, backup_path, False)
            stats = None
            msg_stats = None
            msg_backup_name = None
            if success and structure_payload:
                self.begin_maintenance(guild.id)
                try:
                    # HEAL, don't wipe: auto-recovery only *fills the gaps* the
                    # nuke left — it never deletes channels/roles the attacker
                    # didn't touch (that would be doing the nuke's job for it).
                    stats = await backup_cog._apply_guild_structure(guild, structure_payload, keep_channel_id=None, heal=True)

                    # Surgically restore messages & sent files ONLY into text channels
                    # that were deleted by the nuke and just recreated above.
                    recreated = set(stats.get("created_text_channel_names") or [])
                    if (
                        recreated
                        and config.get("auto_restore_messages_on_trigger", True)
                        and hasattr(backup_cog, "_restore_messages_and_files")
                    ):
                        msg_backup_path = await asyncio.to_thread(self._find_latest_message_backup, backups_dir, backup_cog)
                        if msg_backup_path:
                            msg_backup_name = msg_backup_path.name
                            msg_stats = await backup_cog._restore_messages_and_files(
                                guild,
                                msg_backup_path,
                                only_channel_names=recreated,
                            )
                finally:
                    self.end_maintenance(guild.id)

            embed = disnake.Embed(
                title="🛡️ Auto-Restore Complete" if success else "🛡️ Auto-Restore Failed",
                color=disnake.Color.green() if success else disnake.Color.red(),
                timestamp=datetime.utcnow(),
            )
            embed.add_field(name="Trigger", value=reason)
            embed.add_field(name="Backup", value=backup_path.name)
            if stats:
                embed.add_field(
                    name="Structure",
                    value=(
                        f"Channels deleted/created: {stats['channels_deleted']}/{stats['channels_created']}\n"
                        f"Roles deleted/created/reordered: {stats['roles_deleted']}/{stats['roles_created']}/{stats['role_positions_updated']}\n"
                        f"Role errors: {stats['roles_delete_failed'] + stats['roles_create_failed'] + stats['role_positions_failed']}\n"
                        f"Member roles reassigned: {stats.get('member_roles_restored', 0)}"
                        f" (failed {stats.get('member_roles_failed', 0)})\n"
                        f"Emojis: {stats.get('emojis_restored', 0)} · stickers: {stats.get('stickers_restored', 0)}"
                        f" · AutoMod: {stats.get('automod_restored', 0)} · events: {stats.get('events_restored', 0)}"
                        f" · webhooks: {stats.get('webhooks_restored', 0)} · settings: {stats.get('settings_restored', 0)}"
                    ),
                    inline=False,
                )
                if msg_stats:
                    embed.add_field(
                        name="Messages & Files Healed",
                        value=(
                            f"Archive: `{msg_backup_name}`\n"
                            f"Channels healed: {msg_stats['channels_restored']} · threads: {msg_stats['threads_restored']}\n"
                            f"Messages restored: {msg_stats['messages_restored']} (failed: {msg_stats['messages_failed']})\n"
                            f"Files restored: {msg_stats['files_restored']} (skipped: {msg_stats['files_skipped']})"
                        ),
                        inline=False,
                    )
                if stats.get("role_blockers"):
                    embed.add_field(
                        name="Notes",
                        value="\n".join(str(b) for b in stats["role_blockers"][:5])[:1024],
                        inline=False,
                    )
                if stats.get("role_create_failures"):
                    embed.add_field(
                        name="Role Create Failures",
                        value="\n".join(stats["role_create_failures"][:8])[:1024],
                        inline=False,
                    )
            await self.log_antinuke(guild, embed)
        except Exception as e:
            if self.logger:
                self.logger.exception("AntiNuke auto-restore failed for guild %s", guild.id)
            try:
                await self.log_antinuke(
                    guild,
                    disnake.Embed(
                        title="🛡️ Auto-Restore Error",
                        description=str(e)[:1000],
                        color=disnake.Color.red(),
                        timestamp=datetime.utcnow(),
                    ),
                )
            except Exception:
                pass
        finally:
            self._restore_locks.discard(guild.id)
    
    async def log_antinuke(self, guild:
        disnake.Guild, embed: disnake.Embed) -> None:
        """Log anti-nuke actions to the modlog channel."""
        config = get_guild_config(guild.id)
        channel_id = config.get("modlog_channel")
        
        if channel_id:
            channel = guild.get_channel(int(channel_id))
            if channel:
                try:
                    await channel.send(embed=embed)
                except Exception as e:
                    print(f"Failed to send anti-nuke log: {e}")
    
    def is_whitelisted(self, member: disnake.Member, config: Dict) -> bool:
        """Check if a user is whitelisted."""
        if getattr(member, "id", None) == getattr(self.bot.user, "id", None):
            return True
        if not isinstance(member, disnake.Member):
            return False
        
        # Check if user is owner
        if member.id == member.guild.owner_id or is_bot_owner(member):
            return True
        
        # Check whitelist users
        whitelist = config.get("whitelist", [])
        if member.id in whitelist:
            return True
        
        # Check whitelist roles
        whitelist_roles = config.get("whitelist_roles", [])
        if any(role.id in whitelist_roles for role in member.roles):
            return True
        
        return False

    def is_actor_whitelisted(self, guild: disnake.Guild, user: Any, config: Dict) -> bool:
        """Check whitelist status for audit-log users."""
        if not user:
            return False
        if user.id == getattr(self.bot.user, "id", None):
            return True
        member = guild.get_member(user.id)
        if member:
            return self.is_whitelisted(member, config)
        return user.id == guild.owner_id or user.id in config.get("whitelist", [])
    
    async def apply_punishment(self, guild:
        disnake.Guild, offender: disnake.Member, 
                               action_type: str, config: Dict) -> None:
        """Apply punishment to the offender."""
        if offender.id in self._punished_users:
            return
        self._punished_users.add(offender.id)

        punishment = config.get("punishment", "ban")
        interval = config.get("interval", 10)
        
        # Reset their actions
        if config.get("reset_on_punish", True):
            action_tracker.reset_all(offender.id)
        
        embed = disnake.Embed(
            title="🛡️ Anti-Nuke Triggered",
            color=disnake.Color.red(),
            timestamp=datetime.utcnow()
        )
        embed.add_field(name="User", value=f"{offender.mention} (`{offender.id}`)")
        embed.add_field(name="Action", value=action_type)
        embed.add_field(name="Punishment", value=punishment.capitalize())
        
        try:
            if punishment == "ban":
                try:
                    await offender.ban(reason=f"Anti-Nuke: {action_type} spam detected")
                    embed.add_field(name="Result", value="✅ Successfully banned", inline=False)
                except Exception as e:
                    try:
                        await offender.kick(reason=f"Anti-Nuke fallback kick: {action_type} spam detected")
                        embed.add_field(name="Result", value=f"⚠️ Ban failed, kicked instead: {str(e)}", inline=False)
                    except Exception as kick_error:
                        embed.add_field(name="Result", value=f"❌ Failed to ban/kick: {str(e)} / {kick_error}", inline=False)
            
            elif punishment == "kick":
                try:
                    await offender.kick(reason=f"Anti-Nuke: {action_type} spam detected")
                    embed.add_field(name="Result", value="✅ Successfully kicked", inline=False)
                except Exception as e:
                    embed.add_field(name="Result", value=f"❌ Failed to kick: {str(e)}", inline=False)
            
            elif punishment == "warn":
                try:
                    await offender.send(
                        f"⚠️ Warning: Your {action_type} activity in **{guild.name}** triggered the anti-nuke system.\n"
                        "Please stop the suspicious activity or you may face further action."
                    )
                    embed.add_field(name="Result", value="✅ Warning sent", inline=False)
                except Exception:
                    embed.add_field(name="Result", value="⚠️ Could not DM warning", inline=False)
        
        except Exception as e:
            embed.add_field(name="Error", value=str(e), inline=False)
        
        await self.log_antinuke(guild, embed)
    
    # ----------------------------------------------------------------------- #
    #                       Configuration Commands                            #
    # ----------------------------------------------------------------------- #
    
    @commands.group(name="antinuke", aliases=["an"], invoke_without_command=True)
    @commands.has_permissions(administrator=True)
    async def antinuke(self, ctx):
        """Anti-Nuke protection system."""
        config = get_guild_config(ctx.guild.id)
        enabled = config.get("enabled", True)
        
        embed = disnake.Embed(
            title="🛡️ Anti-Nuke Settings",
            description=f"**Status:** {'✅ Enabled' if enabled else '❌ Disabled'}",
            color=disnake.Color.blurple() if enabled else disnake.Color.red(),
            timestamp=datetime.utcnow()
        )
        
        embed.add_field(name="Ban Limit", value=config.get("ban_limit", 3))
        embed.add_field(name="Kick Limit", value=config.get("kick_limit", 3))
        embed.add_field(name="Channel Delete Limit", value=config.get("channel_delete_limit", 2))
        embed.add_field(name="Channel Create Limit", value=config.get("channel_create_limit", 10))
        embed.add_field(name="Role Delete Limit", value=config.get("role_delete_limit", 2))
        embed.add_field(name="Role Create Limit", value=config.get("role_create_limit", 10))
        embed.add_field(name="Webhook Limit", value=config.get("webhook_create_limit", 2))
        embed.add_field(name="Emoji Limit", value=config.get("emoji_create_limit", 2))
        embed.add_field(name="Bot Add Limit", value=config.get("bot_add_limit", 2))
        embed.add_field(name="Interval", value=f"{config.get('interval', 10)} seconds")
        embed.add_field(name="Punishment", value=config.get("punishment", "ban").capitalize())
        embed.add_field(name="Whitelisted Users", value=str(len(config.get("whitelist", []))))
        embed.add_field(name="Whitelisted Roles", value=str(len(config.get("whitelist_roles", []))))
        
        channel_id = config.get("modlog_channel")
        if channel_id:
            channel = ctx.guild.get_channel(int(channel_id))
            embed.add_field(name="Log Channel", value=channel.mention if channel else "#deleted")
        else:
            embed.add_field(name="Log Channel", value="Not set")
        
        await ctx.send(embed=embed)
    
    @antinuke.command(name="enable")
    @commands.has_permissions(administrator=True)
    async def antinuke_enable(self, ctx):
        """Enable anti-nuke protection."""
        update_guild_config(ctx.guild.id, {"enabled": True})
        await ctx.send("✅ Anti-Nuke protection enabled!", delete_after=10)
    
    @antinuke.command(name="disable")
    @commands.has_permissions(administrator=True)
    async def antinuke_disable(self, ctx):
        """Disable anti-nuke protection."""
        update_guild_config(ctx.guild.id, {"enabled": False})
        await ctx.send("❌ Anti-Nuke protection disabled!", delete_after=10)
    
    @antinuke.command(name="limit")
    @commands.has_permissions(administrator=True)
    async def antinuke_limit(self, ctx, action_type:
        str, limit: int):
        """Set action limits. Action types: ban, kick, channel_delete, channel_create, role_delete, role_create, webhook, emoji, bot_add"""
        valid_types = ["ban", "kick", "channel_delete", "channel_create", "role_delete", 
                       "role_create", "webhook", "emoji", "bot_add"]
        
        if action_type.lower() not in valid_types:
            return await ctx.send(f"Invalid action type. Valid types: {', '.join(valid_types)}")
        
        config_key = f"{action_type.lower()}_limit"
        update_guild_config(ctx.guild.id, {config_key: limit})
        
        # Also update interval if needed
        config = get_guild_config(ctx.guild.id)
        
        await ctx.send(f"✅ Set **{action_type}** limit to **{limit}** per **{config.get('interval', 10)}** seconds", delete_after=10)
    
    @antinuke.command(name="interval")
    @commands.has_permissions(administrator=True)
    async def antinuke_interval(self, ctx, seconds:
        int):
        """Set the time interval for action counting."""
        if seconds < 1:
            return await ctx.send("Interval must be at least 1 second.")
        
        update_guild_config(ctx.guild.id, {"interval": seconds})
        await ctx.send(f"✅ Set interval to **{seconds}** seconds", delete_after=10)
    
    @antinuke.command(name="punishment", aliases=["punish"])
    @commands.has_permissions(administrator=True)
    async def antinuke_punishment(self, ctx, punishment:
        str):
        """Set the punishment type. Options: ban, kick, warn"""
        valid_punishments = ["ban", "kick", "warn"]
        
        if punishment.lower() not in valid_punishments:
            return await ctx.send(f"Invalid punishment. Valid: {', '.join(valid_punishments)}")
        
        update_guild_config(ctx.guild.id, {"punishment": punishment.lower()})
        await ctx.send(f"✅ Set punishment to **{punishment.lower()}**", delete_after=10)

    @antinuke.command(name="harden")
    @commands.has_permissions(administrator=True)
    async def antinuke_harden(self, ctx):
        """Enable strict first-hit anti-nuke detection for high-risk actions."""
        update_guild_config(ctx.guild.id, {
            "enabled": True,
            "strict_mode": True,
            "quarantine_new_bots": True,
            "instant_channel_delete": True,
            "instant_role_delete": True,
            "instant_bot_role_grant": True,
            "emergency_lockdown_on_trigger": True,
            "cross_action_limit": 2,
            "channel_delete_limit": 1,
            "role_delete_limit": 1,
            "webhook_create_limit": 1,
            "dangerous_role_update_limit": 1,
            "dangerous_role_grant_limit": 1,
            "guild_update_limit": 1,
            "bot_add_limit": 2,
            "interval": 10,
            "punishment": "ban",
            "auto_backup_enabled": True,
            "auto_backup_interval_minutes": 15,
            "auto_restore_on_trigger": True,
            "auto_restore_delay_seconds": 3,
            "max_recovery_backups": 12,
        })
        await ctx.send(
            "✅ Anti-Nuke hardened mode enabled: first-hit role/channel delete detection, "
            "permission-escalation detection, webhook detection, bot-add protection, and cross-action scoring."
        )

    @antinuke.command(name="recovery")
    @commands.has_permissions(administrator=True)
    async def antinuke_recovery(self, ctx, mode: str = "status", arg: str = None):
        """Manage AntiNuke auto-backup/auto-restore. Modes: status, on, off, backup, msgbackup, messages <on|off>, interval <min>."""
        config = get_guild_config(ctx.guild.id)
        mode = mode.lower()

        if mode == "on":
            update_guild_config(ctx.guild.id, {
                "auto_backup_enabled": True,
                "auto_restore_on_trigger": True,
                "auto_message_backup_enabled": True,
                "auto_restore_messages_on_trigger": True,
            })
            return await ctx.send("✅ AntiNuke recovery enabled (structure + messages & files).", delete_after=10)

        if mode == "off":
            update_guild_config(ctx.guild.id, {
                "auto_backup_enabled": False,
                "auto_restore_on_trigger": False,
                "auto_message_backup_enabled": False,
                "auto_restore_messages_on_trigger": False,
            })
            return await ctx.send("❌ AntiNuke recovery disabled.", delete_after=10)

        if mode == "messages":
            sub = (arg or "").lower()
            if sub in ("on", "true", "enable"):
                update_guild_config(ctx.guild.id, {
                    "auto_message_backup_enabled": True,
                    "auto_restore_messages_on_trigger": True,
                })
                return await ctx.send("✅ AntiNuke message & file auto-backup/auto-restore enabled.", delete_after=10)
            if sub in ("off", "false", "disable"):
                update_guild_config(ctx.guild.id, {
                    "auto_message_backup_enabled": False,
                    "auto_restore_messages_on_trigger": False,
                })
                return await ctx.send("❌ AntiNuke message & file auto-backup/auto-restore disabled.", delete_after=10)
            return await ctx.send("Usage: `!antinuke recovery messages on` or `!antinuke recovery messages off`")

        if mode == "interval":
            minutes = int(arg) if (arg and arg.isdigit()) else None
            if minutes is None or minutes < 5:
                return await ctx.send("Recovery backup interval must be at least 5 minutes.")
            update_guild_config(ctx.guild.id, {"auto_backup_interval_minutes": minutes})
            return await ctx.send(f"✅ Recovery backup interval set to {minutes} minutes.", delete_after=10)

        if mode == "backup":
            status_msg = await ctx.send("🔄 Creating recovery backup (structure + messages & files)...")
            path = await self.create_recovery_backup(ctx.guild, "manual")
            mpath = None
            if config.get("auto_message_backup_enabled", True):
                mpath = await self.create_message_recovery_backup(ctx.guild, "manual")
            if path:
                self._last_auto_backup[ctx.guild.id] = datetime.now()
                await self.rotate_recovery_backups(ctx.guild.id, int(config.get("max_recovery_backups", 5)))
                msg_part = ""
                if mpath:
                    self._last_msg_backup[ctx.guild.id] = datetime.now()
                    await self.rotate_message_recovery_backups(ctx.guild.id, int(config.get("max_message_recovery_backups", 2)))
                    msg_part = f"\n💬 Message & file archive: `{mpath.name}`"
                return await status_msg.edit(content=f"✅ Structure recovery backup created: `{path.name}`{msg_part}")
            return await status_msg.edit(content="❌ Recovery backup failed. Make sure the BackupRestore cog is loaded.")

        if mode == "msgbackup":
            status_msg = await ctx.send("🔄 Creating message & file recovery archive...")
            mpath = await self.create_message_recovery_backup(ctx.guild, "manual")
            if mpath:
                self._last_msg_backup[ctx.guild.id] = datetime.now()
                await self.rotate_message_recovery_backups(ctx.guild.id, int(config.get("max_message_recovery_backups", 2)))
                return await status_msg.edit(content=f"✅ Message & file recovery archive created: `{mpath.name}`")
            return await status_msg.edit(content="❌ Message & file recovery backup failed.")

        await ctx.send(
            "**AntiNuke Recovery**\n"
            f"Structure auto-backup: `{config.get('auto_backup_enabled', True)}` (every `{config.get('auto_backup_interval_minutes', 30)} min`, keep `{config.get('max_recovery_backups', 5)}`)\n"
            f"Messages & files auto-backup: `{config.get('auto_message_backup_enabled', True)}` (every `{config.get('auto_message_backup_interval_hours', 6)} hr`, keep `{config.get('max_message_recovery_backups', 2)}`)\n"
            f"Auto-restore structure: `{config.get('auto_restore_on_trigger', True)}` (delay `{config.get('auto_restore_delay_seconds', 3)}s`)\n"
            f"Auto-restore messages & files (recreated channels only): `{config.get('auto_restore_messages_on_trigger', True)}`"
        )
    
    @antinuke.command(name="logchannel", aliases=["modlog"])
    @commands.has_permissions(administrator=True)
    async def antinuke_logchannel(self, ctx, channel:
        disnake.TextChannel = None):
        """Set the modlog channel for anti-nuke alerts."""
        if channel is None:
            update_guild_config(ctx.guild.id, {"modlog_channel": None})
            return await ctx.send("✅ Cleared modlog channel", delete_after=10)
        
        update_guild_config(ctx.guild.id, {"modlog_channel": str(channel.id)})
        await ctx.send(f"✅ Set modlog channel to {channel.mention}", delete_after=10)
    
    @antinuke.command(name="whitelist")
    @commands.has_permissions(administrator=True)
    async def antinuke_whitelist(self, ctx, member:
        disnake.Member):
        """Whitelist a user from anti-nuke checks."""
        config = get_guild_config(ctx.guild.id)
        whitelist = config.get("whitelist", [])
        
        if member.id in whitelist:
            return await ctx.send(f"{member.mention} is already whitelisted.")
        
        whitelist.append(member.id)
        update_guild_config(ctx.guild.id, {"whitelist": whitelist})
        await ctx.send(f"✅ Added {member.mention} to whitelist", delete_after=10)
    
    @antinuke.command(name="unwhitelist")
    @commands.has_permissions(administrator=True)
    async def antinuke_unwhitelist(self, ctx, member:
        disnake.Member):
        """Remove a user from the whitelist."""
        config = get_guild_config(ctx.guild.id)
        whitelist = config.get("whitelist", [])
        
        if member.id not in whitelist:
            return await ctx.send(f"{member.mention} is not whitelisted.")
        
        whitelist.remove(member.id)
        update_guild_config(ctx.guild.id, {"whitelist": whitelist})
        await ctx.send(f"✅ Removed {member.mention} from whitelist", delete_after=10)
    
    @antinuke.command(name="whitelistrole")
    @commands.has_permissions(administrator=True)
    async def antinuke_whitelist_role(self, ctx, role:
        disnake.Role):
        """Whitelist a role from anti-nuke checks."""
        config = get_guild_config(ctx.guild.id)
        whitelist_roles = config.get("whitelist_roles", [])
        
        if role.id in whitelist_roles:
            return await ctx.send(f"{role.mention} is already whitelisted.")
        
        whitelist_roles.append(role.id)
        update_guild_config(ctx.guild.id, {"whitelist_roles": whitelist_roles})
        await ctx.send(f"✅ Added {role.mention} to whitelist", delete_after=10)
    
    @antinuke.command(name="unwhitelistrole")
    @commands.has_permissions(administrator=True)
    async def antinuke_unwhitelist_role(self, ctx, role:
        disnake.Role):
        """Remove a role from the whitelist."""
        config = get_guild_config(ctx.guild.id)
        whitelist_roles = config.get("whitelist_roles", [])
        
        if role.id not in whitelist_roles:
            return await ctx.send(f"{role.mention} is not whitelisted.")
        
        whitelist_roles.remove(role.id)
        update_guild_config(ctx.guild.id, {"whitelist_roles": whitelist_roles})
        await ctx.send(f"✅ Removed {role.mention} from whitelist", delete_after=10)

    @antinuke.command(name="trustbot")
    @commands.has_permissions(administrator=True)
    async def antinuke_trust_bot(self, ctx, bot_member: disnake.Member):
        """Trust a bot so it is not auto-quarantined on join."""
        if not bot_member.bot:
            return await ctx.send("That member is not a bot.")

        config = get_guild_config(ctx.guild.id)
        trusted = config.get("trusted_bots", [])
        if bot_member.id not in trusted:
            trusted.append(bot_member.id)
            update_guild_config(ctx.guild.id, {"trusted_bots": trusted})
        await ctx.send(f"✅ Trusted bot {bot_member.mention}.", delete_after=10)

    @antinuke.command(name="untrustbot")
    @commands.has_permissions(administrator=True)
    async def antinuke_untrust_bot(self, ctx, bot_member: disnake.Member):
        """Remove a bot from the trusted bot list."""
        config = get_guild_config(ctx.guild.id)
        trusted = config.get("trusted_bots", [])
        if bot_member.id in trusted:
            trusted.remove(bot_member.id)
            update_guild_config(ctx.guild.id, {"trusted_bots": trusted})
        await ctx.send(f"✅ Untrusted bot {bot_member.mention}.", delete_after=10)
    
    @antinuke.command(name="reset")
    @commands.has_permissions(administrator=True)
    async def antinuke_reset(self, ctx, member:
        disnake.Member = None):
        """Reset action tracking for a user or all users."""
        global action_tracker
        if member:
            action_tracker.reset_all(member.id)
            await ctx.send(f"✅ Reset tracking for {member.mention}", delete_after=10)
        else:
            # Reset all (by creating new tracker)
            action_tracker = ActionTracker()
            await ctx.send("✅ Reset all action tracking", delete_after=10)
    
    @antinuke.command(name="lockdown")
    @commands.has_permissions(administrator=True)
    async def antinuke_lockdown(self, ctx):
        """Toggle server lockdown mode."""
        config = get_guild_config(ctx.guild.id)
        current = config.get("lockdown", False)
        update_guild_config(ctx.guild.id, {"lockdown": not current})
        
        if not current:
            # Enable lockdown - remove all permissions from @everyone
            everyone_role = ctx.guild.default_role
            try:
                await everyone_role.edit(permissions=disnake.Permissions.none())
                await ctx.send("🔒 Server is now in **lockdown**. Only admins can speak.")
            except Exception as e:
                await ctx.send(f"❌ Failed to enable lockdown: {e}", delete_after=10)
        else:
            # Disable lockdown - restore default permissions
            everyone_role = ctx.guild.default_role
            try:
                await everyone_role.edit(permissions=disnake.Permissions.all())
                await ctx.send("🔓 Server lockdown lifted!")
            except Exception as e:
                await ctx.send(f"❌ Failed to disable lockdown: {e}", delete_after=10)
    
    @antinuke.command(name="settings")
    @commands.has_permissions(administrator=True)
    async def antinuke_settings(self, ctx):
        """Show detailed anti-nuke settings."""
        config = get_guild_config(ctx.guild.id)
        
        embed = disnake.Embed(
            title="🛡️ Anti-Nuke Detailed Settings",
            color=disnake.Color.blurple(),
            timestamp=datetime.utcnow()
        )
        
        # Limits section
        embed.add_field(
            name="📊 Limits",
            value=f"""
**Ban:** {config.get('ban_limit', 3)}
**Kick:** {config.get('kick_limit', 3)}
**Channel Delete:** {config.get('channel_delete_limit', 2)}
**Channel Create:** {config.get('channel_create_limit', 10)}
**Role Delete:** {config.get('role_delete_limit', 2)}
**Role Create:** {config.get('role_create_limit', 10)}
**Webhook:** {config.get('webhook_create_limit', 2)}
**Emoji:** {config.get('emoji_create_limit', 2)}
**Bot Add:** {config.get('bot_add_limit', 1)}
            """,
            inline=True
        )
        
        # Other settings
        embed.add_field(
            name="⚙️ Other Settings",
            value=f"""
**Status:** {'✅ Enabled' if config.get('enabled', True) else '❌ Disabled'}
**Lockdown:** {'🔒 Active' if config.get('lockdown', False) else '🔓 Inactive'}
**Interval:** {config.get('interval', 10)} seconds
**Punishment:** {config.get('punishment', 'ban').capitalize()}
**Reset on Punish:** {'Yes' if config.get('reset_on_punish', True) else 'No'}
            """,
            inline=True
        )
        
        # Whitelist info
        whitelist = config.get("whitelist", [])
        whitelist_roles = config.get("whitelist_roles", [])
        
        whitelist_info = []
        for uid in whitelist[:5]:
            member = ctx.guild.get_member(uid)
            if member:
                whitelist_info.append(f"• {member.mention}")
            else:
                whitelist_info.append(f"• `Unknown ({uid})`")
        
        if len(whitelist) > 5:
            whitelist_info.append(f"• ... and {len(whitelist) - 5} more")
        
        role_info = []
        for rid in whitelist_roles[:5]:
            role = ctx.guild.get_role(rid)
            if role:
                role_info.append(f"• {role.mention}")
            else:
                role_info.append(f"• `Unknown ({rid})`")
        
        if len(whitelist_roles) > 5:
            role_info.append(f"• ... and {len(whitelist_roles) - 5} more")
        
        embed.add_field(
            name="👥 Whitelist",
            value=f"**Users ({len(whitelist)}):**\n" + ("\n".join(whitelist_info) if whitelist_info else "None"),
            inline=True
        )
        embed.add_field(
            name="🎭 Whitelisted Roles",
            value="**Roles ({len(whitelist_roles)}):**\n" + ("\n".join(role_info) if role_info else "None"),
            inline=True
        )
        
        await ctx.send(embed=embed)
    
    @antinuke.command(name="test")
    @commands.has_permissions(administrator=True)
    async def antinuke_test(self, ctx):
        """Send a test anti-nuke alert."""
        embed = disnake.Embed(
            title="🛡️ Anti-Nuke Test",
            description="This is a test alert. If you see this, the anti-nuke system is working correctly!",
            color=disnake.Color.green(),
            timestamp=datetime.utcnow()
        )
        await self.log_antinuke(ctx.guild, embed)
        await ctx.send("✅ Test alert sent to the modlog channel!", delete_after=10)
    
    # ----------------------------------------------------------------------- #
    #                       Event Listeners                                   #
    # ----------------------------------------------------------------------- #
    
    @commands.Cog.listener()
    async def on_member_ban(self, guild:
        disnake.Guild, user: Union[disnake.Member, disnake.User]):
        """Detect mass banning."""
        if self.is_maintenance_active(guild.id):
            return
        config = get_guild_config(guild.id)
        if not config.get("enabled", True):
            return
        
        # Get the audit log to find who banned
        async for entry in guild.audit_logs(action=disnake.AuditLogAction.ban, limit=1):
            if entry.target.id == user.id and entry.user:
                # Check if user is whitelisted
                member = guild.get_member(entry.user.id)
                if member and self.is_whitelisted(member, config):
                    return
                
                # Check rate limit
                limit = config.get("ban_limit", 3)
                interval = config.get("interval", 10)
                count = action_tracker.record_action("ban", entry.user.id, interval)
                
                if count >= limit:
                    # Punish the offender
                    offender = guild.get_member(entry.user.id)
                    if offender:
                        await self.apply_punishment(guild, offender, "Mass Ban", config)
                else:
                    # Log the action
                    embed = disnake.Embed(
                        title="⚠️ Ban Detected",
                        color=disnake.Color.orange(),
                        timestamp=datetime.utcnow()
                    )
                    embed.add_field(name="User", value=f"{entry.user.mention} (`{entry.user.id}`)")
                    embed.add_field(name="Banned", value=f"{user.mention} (`{user.id}`)")
                    embed.add_field(name="Count", value=f"{count}/{limit} in {interval}s")
                    await self.log_antinuke(guild, embed)
                break
    
    @commands.Cog.listener()
    async def on_member_remove(self, member:
        disnake.Member):
        """Detect kicks (member leaving can be a kick)."""
        if self.is_maintenance_active(member.guild.id):
            return
        config = get_guild_config(member.guild.id)
        if not config.get("enabled", True):
            return
        
        # Check audit log to see if this was a kick
        async for entry in member.guild.audit_logs(action=disnake.AuditLogAction.kick, limit=1):
            if entry.target.id == member.id and entry.user:
                # Check if user is whitelisted
                if self.is_whitelisted(entry.user, config):
                    return
                
                # Check rate limit
                limit = config.get("kick_limit", 3)
                interval = config.get("interval", 10)
                count = action_tracker.record_action("kick", entry.user.id, interval)
                
                if count >= limit:
                    offender = member.guild.get_member(entry.user.id)
                    if offender:
                        await self.apply_punishment(member.guild, offender, "Mass Kick", config)
                else:
                    embed = disnake.Embed(
                        title="⚠️ Kick Detected",
                        color=disnake.Color.orange(),
                        timestamp=datetime.utcnow()
                    )
                    embed.add_field(name="User", value=f"{entry.user.mention} (`{entry.user.id}`)")
                    embed.add_field(name="Kicked", value=f"{member.mention} (`{member.id}`)")
                    embed.add_field(name="Count", value=f"{count}/{limit} in {interval}s")
                    await self.log_antinuke(member.guild, embed)
                break
    
    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel):
        """Detect mass channel deletion."""
        if self.is_maintenance_active(channel.guild.id):
            return
        config = get_guild_config(channel.guild.id)
        if not config.get("enabled", True):
            return
        
        async for entry in channel.guild.audit_logs(action=disnake.AuditLogAction.channel_delete, limit=1):
            if entry.user:
                if self.is_whitelisted(entry.user, config):
                    return
                
                limit = config.get("channel_delete_limit", 2)
                interval = config.get("interval", 10)
                count = action_tracker.record_action("channel_delete", entry.user.id, interval)
                
                if count >= limit:
                    offender = channel.guild.get_member(entry.user.id)
                    if offender:
                        await self.apply_punishment(channel.guild, offender, "Mass Channel Delete", config)
                else:
                    embed = disnake.Embed(
                        title="⚠️ Channel Delete Detected",
                        color=disnake.Color.orange(),
                        timestamp=datetime.utcnow()
                    )
                    embed.add_field(name="User", value=f"{entry.user.mention} (`{entry.user.id}`)")
                    embed.add_field(name="Channel", value=channel.name)
                    embed.add_field(name="Count", value=f"{count}/{limit} in {interval}s")
                    await self.log_antinuke(channel.guild, embed)
                break
    
    @commands.Cog.listener()
    async def on_guild_channel_create(self, channel):
        """Detect mass channel creation."""
        if self.is_maintenance_active(channel.guild.id):
            return
        config = get_guild_config(channel.guild.id)
        if not config.get("enabled", True):
            return
        
        async for entry in channel.guild.audit_logs(action=disnake.AuditLogAction.channel_create, limit=1):
            if entry.user:
                if self.is_whitelisted(entry.user, config):
                    return
                
                limit = config.get("channel_create_limit", 10)
                interval = config.get("interval", 10)
                count = action_tracker.record_action("channel_create", entry.user.id, interval)
                
                if count >= limit:
                    offender = channel.guild.get_member(entry.user.id)
                    if offender:
                        await self.apply_punishment(channel.guild, offender, "Mass Channel Create", config)
                else:
                    embed = disnake.Embed(
                        title="⚠️ Channel Create Detected",
                        color=disnake.Color.orange(),
                        timestamp=datetime.utcnow()
                    )
                    embed.add_field(name="User", value=f"{entry.user.mention} (`{entry.user.id}`)")
                    embed.add_field(name="Channel", value=channel.name)
                    embed.add_field(name="Count", value=f"{count}/{limit} in {interval}s")
                    await self.log_antinuke(channel.guild, embed)
                break
    
    @commands.Cog.listener()
    async def on_guild_role_delete(self, role:
        disnake.Role):
        """Detect mass role deletion."""
        if self.is_maintenance_active(role.guild.id):
            return
        config = get_guild_config(role.guild.id)
        if not config.get("enabled", True):
            return
        
        async for entry in role.guild.audit_logs(action=disnake.AuditLogAction.role_delete, limit=1):
            if entry.user:
                if self.is_whitelisted(entry.user, config):
                    return
                
                limit = config.get("role_delete_limit", 2)
                interval = config.get("interval", 10)
                count = action_tracker.record_action("role_delete", entry.user.id, interval)
                
                if count >= limit:
                    offender = role.guild.get_member(entry.user.id)
                    if offender:
                        await self.apply_punishment(role.guild, offender, "Mass Role Delete", config)
                else:
                    embed = disnake.Embed(
                        title="⚠️ Role Delete Detected",
                        color=disnake.Color.orange(),
                        timestamp=datetime.utcnow()
                    )
                    embed.add_field(name="User", value=f"{entry.user.mention} (`{entry.user.id}`)")
                    embed.add_field(name="Role", value=role.name)
                    embed.add_field(name="Count", value=f"{count}/{limit} in {interval}s")
                    await self.log_antinuke(role.guild, embed)
                break
    
    @commands.Cog.listener()
    async def on_guild_role_create(self, role:
        disnake.Role):
        """Detect mass role creation."""
        if self.is_maintenance_active(role.guild.id):
            return
        config = get_guild_config(role.guild.id)
        if not config.get("enabled", True):
            return
        
        async for entry in role.guild.audit_logs(action=disnake.AuditLogAction.role_create, limit=1):
            if entry.user:
                if self.is_whitelisted(entry.user, config):
                    return
                
                limit = config.get("role_create_limit", 10)
                interval = config.get("interval", 10)
                count = action_tracker.record_action("role_create", entry.user.id, interval)
                
                if count >= limit:
                    offender = role.guild.get_member(entry.user.id)
                    if offender:
                        await self.apply_punishment(role.guild, offender, "Mass Role Create", config)
                else:
                    embed = disnake.Embed(
                        title="⚠️ Role Create Detected",
                        color=disnake.Color.orange(),
                        timestamp=datetime.utcnow()
                    )
                    embed.add_field(name="User", value=f"{entry.user.mention} (`{entry.user.id}`)")
                    embed.add_field(name="Role", value=role.name)
                    embed.add_field(name="Count", value=f"{count}/{limit} in {interval}s")
                    await self.log_antinuke(role.guild, embed)
                break
    
    @commands.Cog.listener()
    async def on_webhook_create(self, webhook:
        disnake.Webhook):
        """Detect mass webhook creation."""
        if not webhook.guild:
            return
        if self.is_maintenance_active(webhook.guild.id):
            return
        
        config = get_guild_config(webhook.guild.id)
        if not config.get("enabled", True):
            return
        
        # Webhooks don't have audit logs with user info easily, skip for now
        # This would require additional handling
    
    @commands.Cog.listener()
    async def on_guild_emojis_update(self, guild:
        disnake.Guild, before, after):
        """Detect mass emoji creation/deletion."""
        if self.is_maintenance_active(guild.id):
            return
        config = get_guild_config(guild.id)
        if not config.get("enabled", True):
            return
        
        # Check for new emojis
        new_emojis = set(after) - set(before)
        if new_emojis:
            async for entry in guild.audit_logs(action=disnake.AuditLogAction.emoji_create, limit=1):
                if entry.user:
                    if self.is_whitelisted(entry.user, config):
                        return
                    
                    limit = config.get("emoji_create_limit", 2)
                    interval = config.get("interval", 10)
                    count = action_tracker.record_action("emoji", entry.user.id, interval)
                    
                    if count >= limit:
                        offender = guild.get_member(entry.user.id)
                        if offender:
                            await self.apply_punishment(guild, offender, "Mass Emoji Create", config)
                    else:
                        embed = disnake.Embed(
                            title="⚠️ Emoji Create Detected",
                            color=disnake.Color.orange(),
                            timestamp=datetime.utcnow()
                        )
                        embed.add_field(name="User", value=f"{entry.user.mention} (`{entry.user.id}`)")
                        embed.add_field(name="Count", value=f"{count}/{limit} in {interval}s")
                        await self.log_antinuke(guild, embed)
                    break
    
    @commands.Cog.listener()
    async def on_member_join(self, member:
        disnake.Member):
        """Detect when a bot is added to the server."""
        if self.is_maintenance_active(member.guild.id):
            return
        # Only check for bots
        if not member.bot:
            return
        
        config = get_guild_config(member.guild.id)
        if not config.get("enabled", True):
            return
        
        # Check audit log to see who added the bot
        async for entry in member.guild.audit_logs(action=disnake.AuditLogAction.bot_add, limit=1):
            if entry.target.id == member.id and entry.user:
                # Check if user is whitelisted
                if self.is_whitelisted(entry.user, config):
                    return
                
                # Check rate limit. `limit` is how many are ALLOWED in the
                # window — the punishment fires only when it's EXCEEDED, so
                # bot_add_limit=3 means "add up to 3 bots in `interval`s; the
                # 4th is a nuke". (Was `>=`, which banned on the very first.)
                limit = config.get("bot_add_limit", 2)
                interval = config.get("interval", 10)
                count = action_tracker.record_action("bot_add", entry.user.id, interval)

                if count > limit:
                    offender = member.guild.get_member(entry.user.id)
                    if offender:
                        await self.apply_punishment(member.guild, offender, "Mass Bot Add", config)
                else:
                    embed = disnake.Embed(
                        title="🤖 Bot Added",
                        color=disnake.Color.orange(),
                        timestamp=datetime.utcnow()
                    )
                    embed.add_field(name="Added By", value=f"{entry.user.mention} (`{entry.user.id}`)")
                    embed.add_field(name="Bot", value=f"{member.mention} (`{member.id}`)")
                    embed.add_field(name="Count", value=f"{count}/{limit} in {interval}s")
                    await self.log_antinuke(member.guild, embed)
                break
    
    @commands.Cog.listener()
    async def on_guild_update(self, before:
        disnake.Guild, after: disnake.Guild):
        """Detect changes to server settings (name, icon, etc.)."""
        if self.is_maintenance_active(after.id):
            return
        config = get_guild_config(after.id)
        if not config.get("enabled", True):
            return
        
        # Check for name changes
        if before.name != after.name:
            # Log the change
            async for entry in after.audit_logs(action=disnake.AuditLogAction.guild_update, limit=1):
                if entry.user and entry.before and entry.after:
                    if "name" in str(entry.changes):
                        embed = disnake.Embed(
                            title="⚠️ Server Name Changed",
                            color=disnake.Color.orange(),
                            timestamp=datetime.utcnow()
                        )
                        embed.add_field(name="Changed By", value=f"{entry.user.mention} (`{entry.user.id}`)")
                        embed.add_field(name="Old Name", value=before.name)
                        embed.add_field(name="New Name", value=after.name)
                        await self.log_antinuke(after, embed)
                        break
        
        # Check for icon changes
        if before.icon != after.icon:
            async for entry in after.audit_logs(action=disnake.AuditLogAction.guild_update, limit=1):
                if entry.user:
                    embed = disnake.Embed(
                        title="⚠️ Server Icon Changed",
                        color=disnake.Color.orange(),
                        timestamp=datetime.utcnow()
                    )
                    embed.add_field(name="Changed By", value=f"{entry.user.mention} (`{entry.user.id}`)")
                    await self.log_antinuke(after, embed)
                    break

    # ----------------------------------------------------------------------- #
    #                       Hardened Fast-Response Layer                       #
    # ----------------------------------------------------------------------- #

    @commands.Cog.listener("on_member_join")
    async def antinuke_quarantine_untrusted_bot(self, member: disnake.Member):
        """Immediately remove untrusted bots before they can start a nuke chain."""
        if self.is_maintenance_active(member.guild.id):
            return
        if not member.bot:
            return

        config = get_guild_config(member.guild.id)
        if not config.get("enabled", True) or not config.get("quarantine_new_bots", True):
            return
        if member.id in config.get("trusted_bots", []):
            return

        self.remember_recent_bot(member.guild.id, member.id)

        entry = await self.fetch_audit_actor(
            member.guild,
            disnake.AuditLogAction.bot_add,
            target_id=member.id,
        )
        if entry and entry.user and self.is_actor_whitelisted(member.guild, entry.user, config):
            return

        quarantined = await self.quarantine_bot(member, config, "untrusted bot joined")
        # The bot is already removed — the immediate threat is neutralised.
        # Only escalate to punishing the *person* who added it if they exceed
        # the bot_add allowance (i.e. they're actually spamming bot adds), not
        # for a single one. (Was instant=True → banned on one untrusted bot.)
        if entry and entry.user:
            await self.maybe_trigger(
                member.guild,
                entry.user.id,
                "bot_add",
                "Untrusted Bot Add",
                config,
            )

        embed = disnake.Embed(
            title="🛡️ Untrusted Bot Quarantined",
            color=disnake.Color.red(),
            timestamp=datetime.utcnow(),
        )
        embed.add_field(name="Bot", value=f"{member.mention} (`{member.id}`)")
        embed.add_field(name="Added By", value=f"{entry.user.mention} (`{entry.user.id}`)" if entry and entry.user else "Unknown")
        embed.add_field(name="Removed", value="Yes" if quarantined else "Failed")
        await self.log_antinuke(member.guild, embed)

    @commands.Cog.listener("on_guild_role_update")
    async def antinuke_dangerous_role_update(self, before: disnake.Role, after: disnake.Role):
        """Detect roles being edited into destructive/admin roles."""
        if self.is_maintenance_active(after.guild.id):
            return
        config = get_guild_config(after.guild.id)
        if not config.get("enabled", True):
            return
        if not self.role_gained_dangerous_permissions(before, after):
            return

        entry = await self.fetch_audit_actor(
            after.guild,
            disnake.AuditLogAction.role_update,
            target_id=after.id,
        )
        if not entry or not entry.user or self.is_actor_whitelisted(after.guild, entry.user, config):
            return

        await self.maybe_trigger(
            after.guild,
            entry.user.id,
            "dangerous_role_update",
            "Dangerous Role Permission Grant",
            config,
            instant=config.get("strict_mode", True),
        )

        try:
            await after.edit(permissions=before.permissions, reason="Anti-Nuke rollback: dangerous role permission grant")
        except Exception:
            pass

        embed = disnake.Embed(
            title="🛡️ Dangerous Role Edit Detected",
            color=disnake.Color.red(),
            timestamp=datetime.utcnow(),
        )
        embed.add_field(name="User", value=f"{entry.user.mention} (`{entry.user.id}`)")
        embed.add_field(name="Role", value=f"{after.name} (`{after.id}`)")
        embed.add_field(name="Rollback", value="Attempted")
        await self.log_antinuke(after.guild, embed)

    @commands.Cog.listener("on_member_update")
    async def antinuke_dangerous_role_grant(self, before: disnake.Member, after: disnake.Member):
        """Detect dangerous roles being assigned to users or bots."""
        if self.is_maintenance_active(after.guild.id):
            return
        config = get_guild_config(after.guild.id)
        if not config.get("enabled", True):
            return
        if not self.member_gained_dangerous_role(before, after):
            return

        entry = await self.fetch_audit_actor(
            after.guild,
            disnake.AuditLogAction.member_role_update,
            target_id=after.id,
        )
        if not entry or not entry.user or self.is_actor_whitelisted(after.guild, entry.user, config):
            return

        instant = config.get("strict_mode", True) or after.bot
        await self.maybe_trigger(
            after.guild,
            entry.user.id,
            "dangerous_role_grant",
            "Dangerous Role Grant",
            config,
            instant=instant,
        )

        before_role_ids = {role.id for role in before.roles}
        dangerous_added = [
            role for role in after.roles
            if role.id not in before_role_ids and self.has_dangerous_permissions(role.permissions)
        ]
        for role in dangerous_added:
            try:
                await after.remove_roles(role, reason="Anti-Nuke rollback: dangerous role grant")
            except Exception:
                pass

        embed = disnake.Embed(
            title="🛡️ Dangerous Role Grant Detected",
            color=disnake.Color.red(),
            timestamp=datetime.utcnow(),
        )
        embed.add_field(name="Granted By", value=f"{entry.user.mention} (`{entry.user.id}`)")
        embed.add_field(name="Target", value=f"{after.mention} (`{after.id}`)")
        embed.add_field(name="Roles", value=", ".join(role.name for role in dangerous_added)[:1024] or "Unknown")
        await self.log_antinuke(after.guild, embed)

    @commands.Cog.listener("on_member_update")
    async def antinuke_block_bot_role_grant(self, before: disnake.Member, after: disnake.Member):
        """Remove bots that receive dangerous permissions after joining."""
        if self.is_maintenance_active(after.guild.id):
            return
        if not after.bot:
            return

        config = get_guild_config(after.guild.id)
        if not config.get("enabled", True) or not config.get("instant_bot_role_grant", True):
            return
        if after.id in config.get("trusted_bots", []):
            return
        if not self.member_has_dangerous_permissions(after):
            return

        before_roles = {role.id for role in before.roles}
        after_roles = {role.id for role in after.roles}
        if not (after_roles - before_roles):
            return

        entry = await self.fetch_audit_actor(
            after.guild,
            disnake.AuditLogAction.member_role_update,
            target_id=after.id,
        )
        if entry and entry.user and self.is_actor_whitelisted(after.guild, entry.user, config):
            return

        quarantined = await self.quarantine_bot(after, config, "dangerous role granted to bot")
        if entry and entry.user:
            await self.maybe_trigger(
                after.guild,
                entry.user.id,
                "bot_add",
                "Dangerous Bot Role Grant",
                config,
                instant=True,
            )

        embed = disnake.Embed(
            title="🛡️ Dangerous Bot Role Grant Blocked",
            color=disnake.Color.red(),
            timestamp=datetime.utcnow(),
        )
        embed.add_field(name="Bot", value=f"{after.mention} (`{after.id}`)")
        embed.add_field(name="Changed By", value=f"{entry.user.mention} (`{entry.user.id}`)" if entry and entry.user else "Unknown")
        embed.add_field(name="Removed", value="Yes" if quarantined else "Failed")
        await self.log_antinuke(after.guild, embed)

    @commands.Cog.listener("on_guild_channel_delete")
    async def antinuke_instant_channel_delete(self, channel):
        """Punish on first channel deletion when strict instant mode is enabled."""
        if self.is_maintenance_active(channel.guild.id):
            return
        config = get_guild_config(channel.guild.id)
        if not config.get("enabled", True) or not config.get("instant_channel_delete", True):
            return

        entry = await self.fetch_audit_actor(
            channel.guild,
            disnake.AuditLogAction.channel_delete,
            target_id=channel.id,
        )
        if not entry or not entry.user or self.is_actor_whitelisted(channel.guild, entry.user, config):
            return

        await self.maybe_trigger(
            channel.guild,
            entry.user.id,
            "channel_delete",
            "Instant Channel Delete",
            config,
            instant=True,
        )

    @commands.Cog.listener("on_guild_role_delete")
    async def antinuke_instant_role_delete(self, role: disnake.Role):
        """Punish on first role deletion when strict instant mode is enabled."""
        if self.is_maintenance_active(role.guild.id):
            return
        config = get_guild_config(role.guild.id)
        if not config.get("enabled", True) or not config.get("instant_role_delete", True):
            return

        entry = await self.fetch_audit_actor(
            role.guild,
            disnake.AuditLogAction.role_delete,
            target_id=role.id,
        )
        if not entry or not entry.user or self.is_actor_whitelisted(role.guild, entry.user, config):
            return

        await self.maybe_trigger(
            role.guild,
            entry.user.id,
            "role_delete",
            "Instant Role Delete",
            config,
            instant=True,
        )

    @commands.Cog.listener("on_webhook_create")
    async def antinuke_webhook_create_guard(self, webhook: disnake.Webhook):
        """Audit and punish webhook creation, which the old listener skipped."""
        if not webhook.guild:
            return
        if self.is_maintenance_active(webhook.guild.id):
            return

        config = get_guild_config(webhook.guild.id)
        if not config.get("enabled", True):
            return

        entry = await self.fetch_audit_actor(
            webhook.guild,
            disnake.AuditLogAction.webhook_create,
            target_id=webhook.id,
        )
        if not entry or not entry.user or self.is_actor_whitelisted(webhook.guild, entry.user, config):
            return

        count = await self.maybe_trigger(
            webhook.guild,
            entry.user.id,
            "webhook",
            "Webhook Create",
            config,
            instant=config.get("strict_mode", True),
        )
        if config.get("strict_mode", True):
            try:
                await webhook.delete(reason="Anti-Nuke cleanup: suspicious webhook create")
            except Exception:
                pass

        embed = disnake.Embed(
            title="⚠️ Webhook Create Detected",
            color=disnake.Color.red() if config.get("strict_mode", True) else disnake.Color.orange(),
            timestamp=datetime.utcnow(),
        )
        embed.add_field(name="User", value=f"{entry.user.mention} (`{entry.user.id}`)")
        embed.add_field(name="Webhook", value=webhook.name)
        embed.add_field(name="Count", value=f"{count}/{config.get('webhook_create_limit', 2)} in {config.get('interval', 10)}s")
        await self.log_antinuke(webhook.guild, embed)


def setup(bot):
    bot.add_cog(AntiNuke(bot))
