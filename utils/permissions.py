
import disnake
from disnake.ext import commands
import json
import os
from typing import List

# This module now reads per-guild admin configuration from
# Servers/{guild_id}/admin_config.json written by Administration cog.

BASE_DIR = "Servers"
BOT_OWNER_IDS = {1482252830407528502, 1511833091717464176}
DEFAULT_ADMIN_CONFIG = {
    "admin_roles": [],
    "mod_roles": [],
}

def is_bot_owner_id(user_id: int) -> bool:
    return int(user_id) in BOT_OWNER_IDS

def is_bot_owner(user) -> bool:
    return bool(user and is_bot_owner_id(getattr(user, "id", 0)))

def _get_guild_dir(guild_id: int) -> str:
    return os.path.join(BASE_DIR, str(guild_id))

def _get_admin_config_path(guild_id: int) -> str:
    return os.path.join(_get_guild_dir(guild_id), "admin_config.json")

def _load_admin_config(guild_id: int) -> dict:
    """Load per-guild admin config; returns empty dict if missing/corrupt."""
    path = _get_admin_config_path(guild_id)
    if not os.path.isfile(path):
        return dict(DEFAULT_ADMIN_CONFIG)
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = json.load(f)
    except Exception:
        raw = {}

    cfg = dict(DEFAULT_ADMIN_CONFIG)
    if isinstance(raw, dict):
        cfg.update(raw)

    cfg["admin_roles"] = [
        int(role_id) for role_id in cfg.get("admin_roles", []) if str(role_id).isdigit()
    ]
    cfg["mod_roles"] = [
        int(role_id) for role_id in cfg.get("mod_roles", []) if str(role_id).isdigit()
    ]
    return cfg

def get_admin_role_ids(guild_id: int) -> List[int]:
    """Return list of admin role IDs from per-guild config."""
    cfg = _load_admin_config(guild_id)
    return cfg.get("admin_roles", [])

def get_mod_role_ids(guild_id: int) -> List[int]:
    """Return list of moderator role IDs from per-guild config."""
    cfg = _load_admin_config(guild_id)
    return cfg.get("mod_roles", [])

def has_admin_permissions(member: disnake.Member) -> bool:
    """
    Check if a member has admin permissions.
    Returns True if:
    - Member has Administrator permission
    - Member is the server owner
    - Member has any configured admin role
    """
    # Bot owner/developer override across all guilds.
    if is_bot_owner(member):
        return True

    # Server owner always has permissions
    if member.guild.owner_id == member.id:
        return True
    
    # Check for Administrator permission
    if member.guild_permissions.administrator:
        return True
    
    # Check for configured admin roles from per-guild admin config
    admin_role_ids = get_admin_role_ids(member.guild.id)
    if admin_role_ids:
        for role_id in admin_role_ids:
            role = member.guild.get_role(role_id)
            if role and role in member.roles:
                return True
    
    return False

def has_mod_permissions(member: disnake.Member) -> bool:
    """
    Check if a member has moderator permissions.
    Returns True if:
    - Member has admin permissions (admins can do everything mods can)
    - Member has kick_members permission
    - Member has moderate_members permission
    - Member has any configured moderator role
    """
    # Admins automatically have mod permissions
    if has_admin_permissions(member):
        return True
    
    # Check for kick or moderate permissions
    if member.guild_permissions.kick_members or member.guild_permissions.moderate_members:
        return True
    
    # Check for configured moderator roles
    mod_role_ids = get_mod_role_ids(member.guild.id)
    if mod_role_ids:
        for role_id in mod_role_ids:
            role = member.guild.get_role(role_id)
            if role and role in member.roles:
                return True
    
    return False

def is_admin():
    """
    Decorator to check if a user has admin permissions.
    Works with both hybrid commands and regular commands.
    """
    async def predicate(ctx) -> bool:
        if is_bot_owner(getattr(ctx, "author", None)):
            return True

        if not isinstance(ctx.author, disnake.Member):
            raise commands.NoPrivateMessage("This command cannot be used in private messages.")
        
        if not has_admin_permissions(ctx.author):
            raise commands.MissingPermissions(["administrator or admin role"])
        
        return True
    
    return commands.check(predicate)

async def check_admin_interaction(interaction: disnake.Interaction) -> bool:
    """
    Check if an interaction user has admin permissions.
    Use this for button/select interactions.
    Returns True if user has permissions, False otherwise.
    Sends an error message if user lacks permissions.
    """
    if is_bot_owner(getattr(interaction, "user", None)):
        return True

    if not isinstance(interaction.user, disnake.Member):
        await interaction.response.send_message(
            "❌ This command cannot be used in private messages.",
            ephemeral=True
        )
        return False
    
    if not has_admin_permissions(interaction.user):
        await interaction.response.send_message(
            "❌ You need administrator permissions or the admin role to use this!",
            ephemeral=True
        )
        return False
    
    return True

