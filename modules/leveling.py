"""
Advanced Leveling System

Features:
- XP-based leveling with message cooldowns
- Level roles (auto-role on level up)
- XP leaderboards (global and server)
- Level up notifications
- XP multipliers
- Economy/currency system
- Reward claiming system
- Profile/rank cards
- Customizable rank card backgrounds
- Customizable settings

Commands:
- !rank [user] - View rank/level card
- !leaderboard - View server XP leaderboard
- !levelup - Test level up notification
- !setlevel - Set user level (admin)
- !addxp - Add XP to user (admin)
- !resetlevel - Reset user level (admin)
- !levelroles - Manage level roles
- !xpsettings - Configure XP settings
- !rewards - Manage level rewards
- !claim - Claim level rewards
- !profile - View user profile
- !daily - Claim daily coins
- !balance - Check coin balance
- !pay - Transfer coins to another user
- !shop - View reward shop
- !buy - Buy items from shop
- !background - Manage rank card backgrounds
- !setbackground - Set your rank card background
- !deletebackground - Delete a background
"""

import os
import re
import json
import asyncio
import random
import math
import io
import base64
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Any
from pathlib import Path

import disnake
from disnake.ext import commands
from disnake import ui

# Try to import PIL for rank card generation
try:
    from PIL import Image, ImageDraw, ImageFont
    PIL_AVAILABLE = True
except ImportError:
    PIL_AVAILABLE = False

# Configuration paths
CONFIG_DIR = Path(__file__).parent / "config"
CONFIG_DIR.mkdir(parents=True, exist_ok=True)

LEVELS_CONFIG_PATH = CONFIG_DIR / "leveling_config.json"
ECONOMY_CONFIG_PATH = CONFIG_DIR / "economy_config.json"
BACKGROUNDS_DIR = Path(__file__).parent.parent / "Global" / "backgrounds"
BACKGROUNDS_DIR.mkdir(parents=True, exist_ok=True)

USER_PROFILE_PATH = Path(__file__).parent.parent / "Global" / "user_profiles.json"

# XP formula: XP required = 5 * (level ^ 2) + 50 * level + 100
def xp_for_level(level: int) -> int:
    """Calculate XP required to reach a level."""
    return 5 * (level ** 2) + 50 * level + 100

def level_from_xp(total_xp: int) -> int:
    """Calculate level from total XP."""
    level = 0
    while total_xp >= xp_for_level(level + 1):
        total_xp -= xp_for_level(level + 1)
        level += 1
    return level

def xp_progress(total_xp: int) -> tuple:
    """Get (current_level, xp_in_current_level, xp_for_next_level)."""
    level = 0
    remaining = total_xp
    while remaining >= xp_for_level(level + 1):
        remaining -= xp_for_level(level + 1)
        level += 1
    return level, remaining, xp_for_level(level + 1)


# --------------------------------------------------------------------------- #
#                           Configuration                                     #
# --------------------------------------------------------------------------- #

class LevelingConfig:
    """Leveling system configuration."""
    
    DEFAULT_CONFIG = {
        "xp_per_message": 15,  # XP gained per message
        "xp_cooldown_seconds": 60,  # Cooldown between XP gains
        "max_xp_per_message": 25,  # Random XP range: xp_per_message to max_xp_per_message
        "levelup_announce": True,  # Announce level ups
        "levelup_channel": None,  # Channel for level up announcements
        "levelup_dm": False,  # Send level up via DM
        "multipliers": {},  # {role_id: multiplier, channel_id: multiplier}
    }
    
    @staticmethod
    def load() -> Dict:
        if LEVELS_CONFIG_PATH.exists():
            try:
                with open(LEVELS_CONFIG_PATH, "r", encoding="utf-8") as f:
                    return json.load(f)
            except:
                return {"guilds": {}}
        return {"guilds": {}}
    
    @staticmethod
    def save(data: Dict):
        with open(LEVELS_CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
    
    @staticmethod
    def get_guild_config(guild_id: int) -> Dict:
        data = LevelingConfig.load()
        gid = str(guild_id)
        if gid not in data["guilds"]:
            data["guilds"][gid] = LevelingConfig.DEFAULT_CONFIG.copy()
            data["guilds"][gid]["level_roles"] = {}  # {level: role_id}
            data["guilds"][gid]["rewards"] = {}  # {level: {"role": role_id, "coins": amount}}
            LevelingConfig.save(data)
        return data["guilds"][gid]
    
    @staticmethod
    def update_guild_config(guild_id: int, updates: Dict) -> Dict:
        data = LevelingConfig.load()
        gid = str(guild_id)
        if gid not in data["guilds"]:
            data["guilds"][gid] = LevelingConfig.DEFAULT_CONFIG.copy()
            data["guilds"][gid]["level_roles"] = {}
            data["guilds"][gid]["rewards"] = {}
        data["guilds"][gid].update(updates)
        LevelingConfig.save(data)
        return data["guilds"][gid]


class EconomyConfig:
    """Economy system configuration."""
    
    DEFAULT_CONFIG = {
        "daily_cooldown_seconds": 86400,  # 24 hours
        "daily_min": 50,
        "daily_max": 150,
        "shop_items": {
            "xp_boost_small": {
                "name": "Small XP Boost",
                "price": 300,
                "description": "Inventory item for a future XP boost feature."
            },
            "rank_style_pack": {
                "name": "Rank Style Pack",
                "price": 500,
                "description": "Unlock cosmetic profile themes."
            },
            "lucky_token": {
                "name": "Lucky Token",
                "price": 200,
                "description": "A collectible token from the shop."
            }
        },  # {item_id: {"name": str, "price": int, "description": str}}
        "coinflip_multiplier": 2.0,
        "dice_multiplier": 5.0,
        "slots_double_multiplier": 2.0,
        "slots_triple_multiplier": 4.0,
        "slots_jackpot_multiplier": 7.0,
        "rob_bank_cooldown_seconds": 3600,
        "rob_bank_success_chance": 0.35,
        "rob_bank_min_reward": 150,
        "rob_bank_max_reward": 900,
        "rob_bank_min_fine": 75,
        "rob_bank_max_fine": 450,
        "rob_user_cooldown_seconds": 1800,
        "rob_user_success_chance": 0.45,
        "rob_user_min_target_coins": 150,
        "rob_user_min_steal": 50,
        "rob_user_max_steal": 600,
        "rob_user_min_fine": 30,
        "rob_user_max_fine": 250,
        "work_cooldown_seconds": 3600,  # 1 hour
        "work_jobs": {
            "mining": {"emoji": "⛏️", "min_pay": 75, "max_pay": 200},
            "farming": {"emoji": "🌾", "min_pay": 60, "max_pay": 150},
            "fishing": {"emoji": "🎣", "min_pay": 80, "max_pay": 180},
            "trading": {"emoji": "💹", "min_pay": 100, "max_pay": 250},
            "crafting": {"emoji": "🔨", "min_pay": 90, "max_pay": 220},
            "tutoring": {"emoji": "📚", "min_pay": 120, "max_pay": 300},
            "cleaning": {"emoji": "🧹", "min_pay": 50, "max_pay": 120},
            "delivery": {"emoji": "📦", "min_pay": 70, "max_pay": 180},
        },
        "work_skill_tree": {
            "xp_gain_min": 16,
            "xp_gain_max": 34,
            "base_xp_to_level": 100,
            "xp_growth_per_level": 35,
            "level_pay_bonus": 0.02,
            "upgrades": {
                "efficiency": {
                    "max_level": 10,
                    "pay_bonus_per_level": 0.05,
                    "description": "Increase pay from this job by 5% per level."
                },
                "fortune": {
                    "max_level": 8,
                    "bonus_chance_per_level": 0.04,
                    "bonus_multiplier": 0.35,
                    "description": "Chance to earn overtime bonus pay."
                },
                "discipline": {
                    "max_level": 8,
                    "cooldown_reduction_per_level": 0.04,
                    "max_total_reduction": 0.70,
                    "description": "Reduce cooldown for this job field."
                }
            }
        },
        "lootbox_tiers": {
            "common": {"emoji": "📦", "cost": 100, "rarity_chance": 0.60},
            "rare": {"emoji": "🟦", "cost": 250, "rarity_chance": 0.25},
            "epic": {"emoji": "🟪", "cost": 500, "rarity_chance": 0.12},
            "legendary": {"emoji": "🟨", "cost": 1000, "rarity_chance": 0.03},
        },
        "lootbox_rewards": {
            "common": {
                "coins": {"min": 30, "max": 80, "chance": 0.50},
                "xp_boost": {"amount": 50, "chance": 0.50}
            },
            "rare": {
                "coins": {"min": 100, "max": 250, "chance": 0.40},
                "xp_boost": {"amount": 150, "chance": 0.40},
                "rare_item": {"chance": 0.20}
            },
            "epic": {
                "coins": {"min": 300, "max": 600, "chance": 0.30},
                "xp_boost": {"amount": 300, "chance": 0.35},
                "epic_item": {"chance": 0.35}
            },
            "legendary": {
                "coins": {"min": 1000, "max": 2000, "chance": 0.30},
                "xp_boost": {"amount": 500, "chance": 0.30},
                "legendary_item": {"chance": 0.40}
            }
        },
    }

    DEFAULT_USER = {
        "coins": 0,
        "last_daily": None,
        "last_work": None,
        "last_work_jobs": {},
        "last_rob_user": None,
        "last_rob_bank": None,
        "work_skills": {},
        "inventory": {},
        "total_earned": 0,
        "total_spent": 0
    }

    @staticmethod
    def _ensure_structure(data: Dict) -> Dict:
        if not isinstance(data, dict):
            data = {}
        data.setdefault("guilds", {})
        global_cfg = data.setdefault("global", {})

        for key, value in EconomyConfig.DEFAULT_CONFIG.items():
            if key not in global_cfg:
                if isinstance(value, dict):
                    global_cfg[key] = value.copy()
                else:
                    global_cfg[key] = value

        return data

    @staticmethod
    def _ensure_user_entry(container: Dict, user_id: int) -> Dict:
        uid = str(user_id)
        if uid not in container:
            container[uid] = {
                "coins": EconomyConfig.DEFAULT_USER["coins"],
                "last_daily": EconomyConfig.DEFAULT_USER["last_daily"],
                "last_work": EconomyConfig.DEFAULT_USER["last_work"],
                "last_work_jobs": {},
                "last_rob_user": EconomyConfig.DEFAULT_USER["last_rob_user"],
                "last_rob_bank": EconomyConfig.DEFAULT_USER["last_rob_bank"],
                "work_skills": {},
                "inventory": {},
                "total_earned": EconomyConfig.DEFAULT_USER["total_earned"],
                "total_spent": EconomyConfig.DEFAULT_USER["total_spent"],
            }

        entry = container[uid]
        entry.setdefault("coins", EconomyConfig.DEFAULT_USER["coins"])
        entry.setdefault("last_daily", EconomyConfig.DEFAULT_USER["last_daily"])
        entry.setdefault("last_work", EconomyConfig.DEFAULT_USER["last_work"])
        entry.setdefault("last_work_jobs", {})
        entry.setdefault("last_rob_user", EconomyConfig.DEFAULT_USER["last_rob_user"])
        entry.setdefault("last_rob_bank", EconomyConfig.DEFAULT_USER["last_rob_bank"])
        entry.setdefault("work_skills", {})
        entry.setdefault("inventory", {})
        entry.setdefault("total_earned", EconomyConfig.DEFAULT_USER["total_earned"])
        entry.setdefault("total_spent", EconomyConfig.DEFAULT_USER["total_spent"])

        if not isinstance(entry.get("last_work_jobs"), dict):
            entry["last_work_jobs"] = {}
        if not isinstance(entry.get("work_skills"), dict):
            entry["work_skills"] = {}
        if not isinstance(entry.get("inventory"), dict):
            entry["inventory"] = {}

        return entry
    
    @staticmethod
    def load() -> Dict:
        if ECONOMY_CONFIG_PATH.exists():
            try:
                with open(ECONOMY_CONFIG_PATH, "r", encoding="utf-8") as f:
                    return EconomyConfig._ensure_structure(json.load(f))
            except:
                return EconomyConfig._ensure_structure({})
        return EconomyConfig._ensure_structure({})
    
    @staticmethod
    def save(data: Dict):
        data = EconomyConfig._ensure_structure(data)
        ECONOMY_CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with open(ECONOMY_CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
    
    @staticmethod
    def get_user_data(user_id: int, guild_id: int = None) -> Dict:
        data = EconomyConfig.load()
        
        if guild_id:
            gid = str(guild_id)
            if gid not in data["guilds"]:
                data["guilds"][gid] = {}
            user_data = EconomyConfig._ensure_user_entry(data["guilds"][gid], user_id)
            EconomyConfig.save(data)
            return user_data
        else:
            # Global user economy bucket (separate from global config)
            users = data.setdefault("users", {})
            user_data = EconomyConfig._ensure_user_entry(users, user_id)
            EconomyConfig.save(data)
            return user_data
    
    @staticmethod
    def update_user(user_id: int, guild_id: int, updates: Dict):
        data = EconomyConfig.load()
        gid = str(guild_id)
        if gid not in data["guilds"]:
            data["guilds"][gid] = {}
        user_data = EconomyConfig._ensure_user_entry(data["guilds"][gid], user_id)
        user_data.update(updates)
        EconomyConfig.save(data)

    @staticmethod
    def adjust_coins(user_id: int, guild_id: int, delta: int, *, earned: bool = False, spent: bool = False) -> Dict:
        data = EconomyConfig.load()
        gid = str(guild_id)
        if gid not in data["guilds"]:
            data["guilds"][gid] = {}
        user = EconomyConfig._ensure_user_entry(data["guilds"][gid], user_id)

        user["coins"] = max(0, int(user.get("coins", 0)) + int(delta))
        if earned and delta > 0:
            user["total_earned"] = int(user.get("total_earned", 0)) + int(delta)
        if spent and delta < 0:
            user["total_spent"] = int(user.get("total_spent", 0)) + abs(int(delta))

        EconomyConfig.save(data)
        return user

    @staticmethod
    def get_shop_items() -> Dict:
        data = EconomyConfig.load()
        return data.get("global", {}).get("shop_items", {})

    @staticmethod
    def set_shop_items(items: Dict):
        data = EconomyConfig.load()
        data.setdefault("global", {})["shop_items"] = items
        EconomyConfig.save(data)

    @staticmethod
    def get_global_setting(key: str, default: Any = None) -> Any:
        data = EconomyConfig.load()
        return data.get("global", {}).get(key, default)

    # ---- Marketplace (Black Market) ----
    @staticmethod
    def get_marketplace_listings(guild_id: int) -> Dict:
        """Get all marketplace listings for a guild {listing_id: listing_data}."""
        data = EconomyConfig.load()
        gid = str(guild_id)
        if gid not in data.get("guilds", {}):
            return {}
        return data["guilds"][gid].get("marketplace", {})

    @staticmethod
    def add_marketplace_listing(guild_id: int, seller_id: int, item_name: str, price: int, quantity: int) -> str:
        """Create a new marketplace listing. Returns listing_id."""
        data = EconomyConfig.load()
        gid = str(guild_id)
        if gid not in data.get("guilds", {}):
            data.setdefault("guilds", {})[gid] = {}
        
        marketplace = data["guilds"][gid].setdefault("marketplace", {})
        listing_id = str(int(datetime.utcnow().timestamp() * 1000000))  # Unique ID from timestamp
        
        marketplace[listing_id] = {
            "seller_id": seller_id,
            "item_name": item_name,
            "price": price,
            "quantity": quantity,
            "created_at": datetime.utcnow().isoformat()
        }
        
        EconomyConfig.save(data)
        return listing_id

    @staticmethod
    def remove_marketplace_listing(guild_id: int, listing_id: str) -> bool:
        """Remove a marketplace listing. Returns True if successful."""
        data = EconomyConfig.load()
        gid = str(guild_id)
        if gid in data.get("guilds", {}):
            marketplace = data["guilds"][gid].get("marketplace", {})
            if listing_id in marketplace:
                del marketplace[listing_id]
                EconomyConfig.save(data)
                return True
        return False

    @staticmethod
    def update_marketplace_listing(guild_id: int, listing_id: str, quantity_sold: int) -> bool:
        """Reduce quantity in a listing. Returns True if listing still exists."""
        data = EconomyConfig.load()
        gid = str(guild_id)
        if gid in data.get("guilds", {}):
            marketplace = data["guilds"][gid].get("marketplace", {})
            if listing_id in marketplace:
                marketplace[listing_id]["quantity"] -= quantity_sold
                if marketplace[listing_id]["quantity"] <= 0:
                    del marketplace[listing_id]
                EconomyConfig.save(data)
                return marketplace[listing_id]["quantity"] > 0 if listing_id in marketplace else False
        return False


# --------------------------------------------------------------------------- #
#                      User Profile & Backgrounds                            #
# --------------------------------------------------------------------------- #

DEFAULT_USER_PROFILE = {
    "background": "default",
    "backgrounds": [],  # List of uploaded background IDs
    "text_color": "#FFFFFF",
    "accent_color": "#FF6B6B",
    "bar_color": "#FF6B6B",
}

def load_user_profiles() -> Dict:
    """Load user profiles."""
    if USER_PROFILE_PATH.exists():
        try:
            with open(USER_PROFILE_PATH, "r", encoding="utf-8") as f:
                return json.load(f)
        except:
            return {"users": {}}
    return {"users": {}}

def save_user_profiles(data: Dict):
    """Save user profiles."""
    USER_PROFILE_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(USER_PROFILE_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)

def get_user_profile(user_id: int) -> Dict:
    """Get or create user profile."""
    data = load_user_profiles()
    uid = str(user_id)
    if uid not in data["users"]:
        data["users"][uid] = DEFAULT_USER_PROFILE.copy()
        save_user_profiles(data)
    return data["users"][uid]

def update_user_profile(user_id: int, updates: Dict):
    """Update user profile."""
    data = load_user_profiles()
    uid = str(user_id)
    if uid not in data["users"]:
        data["users"][uid] = DEFAULT_USER_PROFILE.copy()
    data["users"][uid].update(updates)
    save_user_profiles(data)

def save_background(user_id: int, image_data: bytes, filename: str) -> str:
    """Save a user uploaded background. Returns background ID."""
    bg_id = f"bg_{user_id}_{int(datetime.utcnow().timestamp())}"
    bg_path = BACKGROUNDS_DIR / f"{bg_id}.png"
    
    with open(bg_path, "wb") as f:
        f.write(image_data)
    
    # Add to user's backgrounds
    profile = get_user_profile(user_id)
    backgrounds = profile.get("backgrounds", [])
    backgrounds.append(bg_id)
    update_user_profile(user_id, {"backgrounds": backgrounds})
    
    return bg_id

def get_background_path(bg_id: str) -> Optional[Path]:
    """Get path to background image."""
    if bg_id == "default":
        return None
    
    bg_path = BACKGROUNDS_DIR / f"{bg_id}.png"
    if bg_path.exists():
        return bg_path
    return None

def delete_background(user_id: int, bg_id: str) -> bool:
    """Delete a user background."""
    profile = get_user_profile(user_id)
    backgrounds = profile.get("backgrounds", [])
    
    if bg_id not in backgrounds:
        return False
    
    bg_path = BACKGROUNDS_DIR / f"{bg_id}.png"
    if bg_path.exists():
        bg_path.unlink()
    
    backgrounds.remove(bg_id)
    update_user_profile(user_id, {"backgrounds": backgrounds})
    
    # If deleted background was active, reset to default
    if profile.get("background") == bg_id:
        update_user_profile(user_id, {"background": "default"})
    
    return True


# --------------------------------------------------------------------------- #
#                           Rank Card Generator                               #
# --------------------------------------------------------------------------- #

def generate_rank_card(
    user: disnake.Member,
    xp: int,
    level: int,
    current_xp: int,
    next_xp: int,
    avatar_bytes: bytes = None,
) -> Optional[io.BytesIO]:
    """Generate a modern rank card image with custom background and avatar."""
    if not PIL_AVAILABLE:
        return None

    def parse_hex_color(hex_color: str, fallback=(255, 107, 107)):
        try:
            value = hex_color.lstrip("#")
            if len(value) != 6:
                return fallback
            return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))
        except Exception:
            return fallback

    def load_font(size: int, bold: bool = False):
        font_candidates = [
            str(Path(__file__).parent.parent / "fonts" / "Montserrat-Bold.ttf") if bold else str(Path(__file__).parent.parent / "fonts" / "Montserrat-Regular.ttf"),
            str(Path(__file__).parent.parent / "fonts" / "Poppins-Bold.ttf") if bold else str(Path(__file__).parent.parent / "fonts" / "Poppins-Regular.ttf"),
            "arialbd.ttf" if bold else "arial.ttf",
        ]
        for candidate in font_candidates:
            try:
                return ImageFont.truetype(candidate, size)
            except Exception:
                continue
        return ImageFont.load_default()

    profile = get_user_profile(user.id)
    bg_id = profile.get("background", "default")
    text_rgb = parse_hex_color(profile.get("text_color", "#FFFFFF"), fallback=(245, 248, 255))
    accent_rgb = parse_hex_color(profile.get("accent_color", "#FF6B6B"), fallback=(255, 107, 107))

    width, height = 920, 260
    resample = Image.Resampling.LANCZOS if hasattr(Image, "Resampling") else Image.LANCZOS

    if bg_id == "default":
        base = Image.new("RGB", (width, height), (16, 23, 37))
        bg_draw = ImageDraw.Draw(base)
        top = (16, 23, 37)
        bottom = (30, 46, 69)
        for y in range(height):
            t = y / max(1, height - 1)
            color = (
                int(top[0] * (1 - t) + bottom[0] * t),
                int(top[1] * (1 - t) + bottom[1] * t),
                int(top[2] * (1 - t) + bottom[2] * t),
            )
            bg_draw.line([(0, y), (width, y)], fill=color)

        decor = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        decor_draw = ImageDraw.Draw(decor)
        decor_draw.ellipse([(-120, -180), (260, 200)], fill=(255, 255, 255, 20))
        decor_draw.ellipse([(730, -130), (1080, 180)], fill=(255, 255, 255, 14))
        decor_draw.ellipse([(650, 130), (980, 430)], fill=(255, 255, 255, 10))
        base = Image.alpha_composite(base.convert("RGBA"), decor).convert("RGB")
    else:
        bg_path = get_background_path(bg_id)
        if bg_path and bg_path.exists():
            try:
                base = Image.open(bg_path).convert("RGB").resize((width, height), resample)
            except Exception:
                base = Image.new("RGB", (width, height), (16, 23, 37))
        else:
            base = Image.new("RGB", (width, height), (16, 23, 37))

        readability = Image.new("RGBA", (width, height), (12, 18, 30, 130))
        base = Image.alpha_composite(base.convert("RGBA"), readability).convert("RGB")

    rounded_mask = Image.new("L", (width, height), 0)
    rounded_draw = ImageDraw.Draw(rounded_mask)
    rounded_draw.rounded_rectangle([(0, 0), (width - 1, height - 1)], radius=26, fill=255)

    card = Image.new("RGBA", (width, height), 0)
    card.paste(base, (0, 0))
    card.putalpha(rounded_mask)
    draw = ImageDraw.Draw(card)

    panel_x, panel_y = 18, 18
    panel_w, panel_h = width - 36, height - 36
    draw.rounded_rectangle(
        [(panel_x, panel_y), (panel_x + panel_w, panel_y + panel_h)],
        radius=20,
        fill=(10, 14, 24, 128),
        outline=(255, 255, 255, 44),
        width=2,
    )

    title_font = load_font(22, bold=True)
    name_font = load_font(42, bold=True)
    stat_font = load_font(24, bold=False)
    small_font = load_font(20, bold=False)

    draw.text((182, 40), "RANK CARD", fill=(210, 223, 246), font=title_font)
    draw.text((182, 70), str(getattr(user, "display_name", user.name)), fill=text_rgb, font=name_font)
    draw.text((182, 122), f"Level {level}", fill=accent_rgb, font=stat_font)
    draw.text((320, 122), f"Total XP {xp:,}", fill=(222, 233, 248), font=small_font)

    bar_x, bar_y = 182, 162
    bar_width, bar_height = 680, 34
    draw.rounded_rectangle(
        [(bar_x, bar_y), (bar_x + bar_width, bar_y + bar_height)],
        radius=12,
        fill=(61, 74, 96, 220)
    )

    progress = 0 if next_xp <= 0 else max(0.0, min(1.0, current_xp / next_xp))
    fill_width = int(bar_width * progress)
    if fill_width > 0:
        draw.rounded_rectangle(
            [(bar_x, bar_y), (bar_x + fill_width, bar_y + bar_height)],
            radius=12,
            fill=accent_rgb,
        )

    xp_text = f"{current_xp:,} / {next_xp:,} XP"
    bbox = draw.textbbox((0, 0), xp_text, font=small_font)
    text_w = bbox[2] - bbox[0]
    text_h = bbox[3] - bbox[1]
    draw.text(
        (bar_x + (bar_width - text_w) // 2, bar_y + (bar_height - text_h) // 2 - 1),
        xp_text,
        fill=(245, 249, 255),
        font=small_font,
    )

    xp_remaining = max(0, next_xp - current_xp)
    draw.text((182, 206), f"{xp_remaining:,} XP to next level", fill=(200, 216, 240), font=small_font)

    avatar_size = 124
    avatar_x, avatar_y = 38, 66

    ring_padding = 6
    draw.ellipse(
        [
            (avatar_x - ring_padding, avatar_y - ring_padding),
            (avatar_x + avatar_size + ring_padding, avatar_y + avatar_size + ring_padding),
        ],
        fill=(20, 28, 46, 180),
        outline=accent_rgb,
        width=4,
    )

    avatar_mask = Image.new("L", (avatar_size, avatar_size), 0)
    ImageDraw.Draw(avatar_mask).ellipse([(0, 0), (avatar_size - 1, avatar_size - 1)], fill=255)

    avatar_pasted = False
    if avatar_bytes:
        try:
            avatar_img = Image.open(io.BytesIO(avatar_bytes)).convert("RGB")
            avatar_img = avatar_img.resize((avatar_size, avatar_size), resample)
            card.paste(avatar_img, (avatar_x, avatar_y), avatar_mask)
            avatar_pasted = True
        except Exception:
            avatar_pasted = False

    if not avatar_pasted:
        draw.ellipse(
            [(avatar_x, avatar_y), (avatar_x + avatar_size, avatar_y + avatar_size)],
            fill=(37, 51, 74, 255),
        )
        initial = (str(getattr(user, "display_name", user.name))[:1] or "?").upper()
        initial_font = load_font(52, bold=True)
        ibox = draw.textbbox((0, 0), initial, font=initial_font)
        iw = ibox[2] - ibox[0]
        ih = ibox[3] - ibox[1]
        draw.text(
            (avatar_x + (avatar_size - iw) // 2, avatar_y + (avatar_size - ih) // 2 - 4),
            initial,
            fill=(240, 247, 255),
            font=initial_font,
        )

    output = io.BytesIO()
    card.convert("RGB").save(output, format="PNG")
    output.seek(0)
    return output


# --------------------------------------------------------------------------- #
#                           Data Storage                                      #
# --------------------------------------------------------------------------- #

USER_DATA_PATH = Path(__file__).parent.parent / "Global" / "leveling_data.json"

def load_leveling_data() -> Dict:
    """Load user leveling data."""
    if USER_DATA_PATH.exists():
        try:
            with open(USER_DATA_PATH, "r", encoding="utf-8") as f:
                return json.load(f)
        except:
            return {"users": {}}
    return {"users": {}}

def save_leveling_data(data: Dict):
    """Save user leveling data."""
    USER_DATA_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(USER_DATA_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)

def get_user_data(user_id: int, guild_id: int = None) -> Dict:
    """Get or create user leveling data."""
    data = load_leveling_data()
    uid = str(user_id)
    
    if uid not in data["users"]:
        data["users"][uid] = {
            "xp": 0,
            "messages": 0,
            "voice_time": 0,
            "last_xp_time": None,
            "level": 0,
            "claimed_rewards": []  # [level, level, ...]
        }
    
    if guild_id:
        gid = str(guild_id)
        if "guilds" not in data:
            data["guilds"] = {}
        if gid not in data["guilds"]:
            data["guilds"][gid] = {}
        if uid not in data["guilds"][gid]:
            data["guilds"][gid][uid] = {
                "xp": 0,
                "messages": 0,
                "level": 0,
                "last_xp_time": None,
                "claimed_rewards": []
            }
        save_leveling_data(data)
        return data["guilds"][gid][uid]
    
    save_leveling_data(data)
    return data["users"][uid]

def update_user_xp(user_id: int, xp_gained: int, guild_id: int = None) -> tuple:
    """Update user XP and return (old_level, new_level, leveled_up)."""
    user_data = get_user_data(user_id, guild_id)
    
    old_level = user_data.get("level", 0)
    user_data["xp"] = user_data.get("xp", 0) + xp_gained
    user_data["messages"] = user_data.get("messages", 0) + 1
    user_data["last_xp_time"] = datetime.utcnow().isoformat()
    
    # Calculate new level
    new_level = level_from_xp(user_data["xp"])
    user_data["level"] = new_level
    
    leveled_up = new_level > old_level
    
    # Save
    data = load_leveling_data()
    uid = str(user_id)
    
    if guild_id:
        gid = str(guild_id)
        if "guilds" not in data:
            data["guilds"] = {}
        if gid not in data["guilds"]:
            data["guilds"][gid] = {}
        data["guilds"][gid][uid] = user_data
    else:
        data["users"][uid] = user_data
    
    save_leveling_data(data)
    
    return old_level, new_level, leveled_up


# --------------------------------------------------------------------------- #
#                           Main Cog                                          #
# --------------------------------------------------------------------------- #

class AdvancedLeveling(commands.Cog):
    """Advanced Leveling System with Economy."""
    
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.xp_cooldowns = {}  # {user_id: last_xp_time}

    def _normalize_job_key(self, raw_job: str) -> str:
        """Normalize user-provided job names to config keys."""
        return re.sub(r"\s+", "_", str(raw_job).strip().lower())

    def _get_work_jobs_config(self) -> Dict:
        jobs = EconomyConfig.get_global_setting("work_jobs", EconomyConfig.DEFAULT_CONFIG.get("work_jobs", {}))
        if not isinstance(jobs, dict):
            return {}
        return jobs

    def _get_work_skill_tree_config(self) -> Dict:
        tree = EconomyConfig.get_global_setting(
            "work_skill_tree",
            EconomyConfig.DEFAULT_CONFIG.get("work_skill_tree", {})
        )
        if not isinstance(tree, dict):
            tree = EconomyConfig.DEFAULT_CONFIG.get("work_skill_tree", {})
        return tree

    def _xp_needed_for_work_level(self, level: int, tree_cfg: Dict) -> int:
        base_xp = int(tree_cfg.get("base_xp_to_level", 100) or 100)
        growth = int(tree_cfg.get("xp_growth_per_level", 35) or 35)
        return max(1, base_xp + max(0, int(level)) * growth)

    def _ensure_work_skill_profile(self, user_data: Dict, job_name: str, tree_cfg: Dict) -> Dict:
        work_skills = user_data.get("work_skills")
        if not isinstance(work_skills, dict):
            work_skills = {}
            user_data["work_skills"] = work_skills

        profile = work_skills.get(job_name)
        if not isinstance(profile, dict):
            profile = {}
            work_skills[job_name] = profile

        profile.setdefault("level", 0)
        profile.setdefault("xp", 0)
        profile.setdefault("unspent_points", 0)
        profile.setdefault("times_worked", 0)
        profile.setdefault("total_earned", 0)

        upgrades = profile.get("upgrades")
        if not isinstance(upgrades, dict):
            upgrades = {}
            profile["upgrades"] = upgrades

        upgrade_cfg = tree_cfg.get("upgrades", {}) if isinstance(tree_cfg, dict) else {}
        if isinstance(upgrade_cfg, dict):
            for upgrade_key in upgrade_cfg.keys():
                upgrades.setdefault(upgrade_key, 0)

        return profile

    def _describe_upgrade_effect(self, upgrade_name: str, level: int, tree_cfg: Dict) -> str:
        upgrades_cfg = tree_cfg.get("upgrades", {}) if isinstance(tree_cfg, dict) else {}
        upgrade_cfg = upgrades_cfg.get(upgrade_name, {}) if isinstance(upgrades_cfg, dict) else {}

        if upgrade_name == "efficiency":
            pct = float(upgrade_cfg.get("pay_bonus_per_level", 0.05) or 0.05) * max(0, level) * 100
            return f"+{pct:.0f}% job pay"
        if upgrade_name == "fortune":
            chance = float(upgrade_cfg.get("bonus_chance_per_level", 0.04) or 0.04) * max(0, level) * 100
            bonus = float(upgrade_cfg.get("bonus_multiplier", 0.35) or 0.35) * 100
            return f"{chance:.0f}% chance for +{bonus:.0f}% overtime bonus"
        if upgrade_name == "discipline":
            reduction = float(upgrade_cfg.get("cooldown_reduction_per_level", 0.04) or 0.04) * max(0, level) * 100
            cap = float(upgrade_cfg.get("max_total_reduction", 0.70) or 0.70) * 100
            return f"-{min(reduction, cap):.0f}% cooldown in this field"
        return "Custom upgrade"
    
    # -------------------- XP Gain Handler --------------------
    
    @commands.Cog.listener()
    async def on_message(self, message:
        disnake.Message):
        """Handle XP gain on messages."""
        if message.guild is None:
            return
        
        if message.author.bot:
            return
        
        user_id = message.author.id
        guild_id = message.guild.id
        
        # Check cooldown
        config = LevelingConfig.get_guild_config(guild_id)
        cooldown = config.get("xp_cooldown_seconds", 60)
        
        last_xp = self.xp_cooldowns.get((user_id, guild_id))
        if last_xp and (datetime.utcnow() - last_xp).total_seconds() < cooldown:
            return
        
        # Calculate XP gain
        min_xp = config.get("xp_per_message", 15)
        max_xp = config.get("max_xp_per_message", 25)
        xp_gained = random.randint(min_xp, max_xp)
        
        # Check for multipliers
        multipliers = config.get("multipliers", {})
        
        # Role multiplier
        for role in message.author.roles:
            if str(role.id) in multipliers:
                xp_gained = int(xp_gained * multipliers[str(role.id)])
                break
        
        # Channel multiplier
        if str(message.channel.id) in multipliers:
            xp_gained = int(xp_gained * multipliers[str(message.channel.id)])
        
        # Update XP
        old_level, new_level, leveled_up = update_user_xp(user_id, xp_gained, guild_id)
        
        # Update cooldown
        self.xp_cooldowns[(user_id, guild_id)] = datetime.utcnow()
        
        # Handle level up
        if leveled_up:
            await self.handle_level_up(message.guild, message.author, old_level, new_level)
    
    async def handle_level_up(self, guild:
        disnake.Guild, member: disnake.Member, old_level: int, new_level: int):
        """Handle level up rewards."""
        config = LevelingConfig.get_guild_config(guild.id)
        
        # Check for level roles
        level_roles = config.get("level_roles", {})
        role_id = level_roles.get(str(new_level))
        
        if role_id:
            role = guild.get_role(int(role_id))
            if role:
                try:
                    await member.add_roles(role, reason=f"Reached level {new_level}")
                except:
                    pass
        
        # Check for rewards
        rewards = config.get("rewards", {})
        reward = rewards.get(str(new_level))
        
        if reward:
            # Give coins reward
            coins = reward.get("coins", 0)
            if coins:
                EconomyConfig.adjust_coins(member.id, guild.id, coins, earned=True)
            
            # Give role reward
            role_id = reward.get("role")
            if role_id:
                role = guild.get_role(int(role_id))
                if role:
                    try:
                        await member.add_roles(role, reason=f"Level {new_level} reward")
                    except:
                        pass
        
        # Announce level up
        if config.get("levelup_announce", True):
            channel_id = config.get("levelup_channel")
            channel = guild.get_channel(int(channel_id)) if channel_id else None
            
            if not channel:
                channel = member
            
            try:
                if config.get("levelup_dm", False):
                    embed = disnake.Embed(
                        title=f"🎉 Level Up!",
                        description=f"Congratulations! You've reached **level {new_level}**!",
                        color=disnake.Color.gold()
                    )
                    embed.add_field(name=" XP ", value=f"Keep chatting to gain more XP!")
                    await member.send(embed=embed)
                elif channel:
                    embed = disnake.Embed(
                        title=f"🎉 {member.name} Leveled Up!",
                        description=f"**{member.mention}** is now level **{new_level}**!",
                        color=disnake.Color.gold()
                    )
                    await channel.send(embed=embed)
            except:
                pass
    
    # -------------------- Rank Command --------------------
    
    @commands.command(name="rank", aliases=["level", "xp"], description="View your rank or another user's rank.")
    async def rank(self, ctx, member:
        disnake.Member = None):
        """View rank/level card."""
        member = member or ctx.author
        user_data = get_user_data(member.id, ctx.guild.id)
        
        xp = user_data.get("xp", 0)
        level, current_xp, next_xp = xp_progress(xp)
        
        # Try to generate PIL rank card first
        if PIL_AVAILABLE:
            avatar_bytes = None
            try:
                avatar_asset = member.display_avatar
                if hasattr(avatar_asset, "with_size"):
                    avatar_asset = avatar_asset.with_size(256)
                avatar_bytes = await avatar_asset.read()
            except Exception:
                avatar_bytes = None

            rank_card = generate_rank_card(member, xp, level, current_xp, next_xp, avatar_bytes=avatar_bytes)
            if rank_card:
                rank_card.seek(0)
                file = disnake.File(rank_card, filename="rank.png")
                await ctx.send(file=file)
                return
        
        # Fallback to embed if PIL not available or generation failed
        progress = (current_xp / next_xp) * 100 if next_xp > 0 else 100
        
        embed = disnake.Embed(
            title=f"📊 Rank - {member.name}",
            color=member.color,
            timestamp=datetime.utcnow()
        )
        embed.set_thumbnail(url=member.display_avatar.url)
        
        embed.add_field(name="🏆 Level", value=f"**{level}**", inline=True)
        embed.add_field(name="⭐ XP", value=f"**{xp:,}** / {next_xp:,}", inline=True)
        embed.add_field(name="💬 Messages", value=f"**{user_data.get('messages', 0):,}**", inline=True)
        
        # Progress bar
        bar_length = 20
        filled = int(bar_length * progress / 100)
        bar = "█" * filled + "░" * (bar_length - filled)
        embed.add_field(name="Progress", value=f"`{bar}` {progress:.1f}%", inline=False)
        
        embed.add_field(name="XP to Next Level", value=f"{next_xp - current_xp:,} XP needed", inline=True)
        
        await ctx.send(embed=embed)
    
    # -------------------- Background Commands --------------------
    
    @commands.command(name="backgrounds", aliases=["bg"], description="View your uploaded backgrounds.")
    async def backgrounds(self, ctx):
        """View your uploaded backgrounds."""
        profile = get_user_profile(ctx.author.id)
        backgrounds = profile.get("backgrounds", [])
        current_bg = profile.get("background", "default")
        
        embed = disnake.Embed(
            title="🎨 Your Backgrounds",
            color=ctx.author.color,
            timestamp=datetime.utcnow()
        )
        
        if not backgrounds:
            embed.description = "You haven't uploaded any backgrounds yet!\nUse `/uploadbg` to upload one."
        else:
            bg_list = []
            for i, bg_id in enumerate(backgrounds, 1):
                status = "✅ (Active)" if bg_id == current_bg else f"  (ID: {bg_id})"
                bg_list.append(f"{i}. `{bg_id}` {status}")
            
            embed.description = "\n".join(bg_list)
            embed.add_field(name="Current Background", value=f"`{current_bg}`", inline=False)
        
        await ctx.send(embed=embed)
    
    @commands.command(name="uploadbg", description="Upload a custom background for your rank card.")
    async def uploadbg(self, ctx):
        """Upload a custom background image for your rank card."""
        if not ctx.message.attachments:
            await ctx.send("Please attach an image file to upload as your background!")
            return
        
        attachment = ctx.message.attachments[0]
        
        # Check if it's an image
        if not any(attachment.filename.lower().endswith(ext) for ext in ['.png', '.jpg', '.jpeg', '.gif']):
            await ctx.send("Please upload a valid image file (PNG, JPG, GIF).")
            return
        
        # Check file size (max 5MB)
        if attachment.size > 5 * 1024 * 1024:
            await ctx.send("Image file too large! Maximum size is 5MB.")
            return
        
        # Download the image
        image_data = await attachment.read()
        
        # Save background
        bg_id = save_background(ctx.author.id, image_data, attachment.filename)
        
        embed = disnake.Embed(
            title="✅ Background Uploaded!",
            description=f"Your background has been uploaded with ID: `{bg_id}`\nUse `/setbg {bg_id}` to activate it!",
            color=disnake.Color.green(),
            timestamp=datetime.utcnow()
        )
        await ctx.send(embed=embed)
    
    @commands.command(name="setbg", description="Set your active rank card background.")
    async def setbg(self, ctx, background_id:
        str):
        """Set your active background."""
        profile = get_user_profile(ctx.author.id)
        backgrounds = profile.get("backgrounds", [])
        
        if background_id == "default":
            update_user_profile(ctx.author.id, {"background": "default"})
            embed = disnake.Embed(
                title="✅ Background Reset!",
                description="Your rank card background has been reset to default.",
                color=disnake.Color.green(),
                timestamp=datetime.utcnow()
            )
            await ctx.send(embed=embed)
            return
        
        if background_id not in backgrounds:
            await ctx.send(f"You don't have a background with ID `{background_id}`!\nUse `/backgrounds` to see your backgrounds.")
            return
        
        update_user_profile(ctx.author.id, {"background": background_id})
        
        embed = disnake.Embed(
            title="✅ Background Set!",
            description=f"Your rank card now uses background: `{background_id}`\nUse `/rank` to preview!",
            color=disnake.Color.green(),
            timestamp=datetime.utcnow()
        )
        await ctx.send(embed=embed)
    
    @commands.command(name="deletebg", description="Delete one of your backgrounds.")
    async def deletebg(self, ctx, background_id:
        str):
        """Delete a background."""
        profile = get_user_profile(ctx.author.id)
        backgrounds = profile.get("backgrounds", [])
        
        if background_id not in backgrounds:
            await ctx.send(f"You don't have a background with ID `{background_id}`!\nUse `/backgrounds` to see your backgrounds.")
            return
        
        success = delete_background(ctx.author.id, background_id)
        
        if success:
            embed = disnake.Embed(
                title="✅ Background Deleted!",
                description=f"Background `{background_id}` has been deleted.",
                color=disnake.Color.green(),
                timestamp=datetime.utcnow()
            )
        else:
            embed = disnake.Embed(
                title="❌ Error",
                description="Failed to delete background.",
                color=disnake.Color.red(),
                timestamp=datetime.utcnow()
            )
        await ctx.send(embed=embed)
    
    @commands.command(name="rankcard", description="Customize your rank card colors.")
    async def rankcard(self, ctx, text_color:
        str = None, accent_color: str = None):
        """Customize your rank card colors. Use hex codes like #FF6B6B"""
        profile = get_user_profile(ctx.author.id)
        
        # If no colors provided, show current settings
        if not text_color and not accent_color:
            current_text = profile.get("text_color", "#FFFFFF")
            current_accent = profile.get("accent_color", "#FF6B6B")
            
            embed = disnake.Embed(
                title="🎨 Your Rank Card Settings",
                color=ctx.author.color,
                timestamp=datetime.utcnow()
            )
            embed.add_field(name="Text Color", value=f"`{current_text}`", inline=True)
            embed.add_field(name="Accent Color", value=f"`{current_accent}`", inline=True)
            embed.description = "To change colors, use:\n`/rankcard #FF6B6B #00FF00`\n(first is text, second is accent)"
            await ctx.send(embed=embed)
            return
        
        # Validate hex colors
        import re
        hex_pattern = re.compile(r'^#[0-9A-Fa-f]{6}$')
        
        updates = {}
        
        if text_color:
            if not hex_pattern.match(text_color):
                await ctx.send(f"Invalid text color: `{text_color}`. Use hex format like #FF6B6B")
                return
            updates["text_color"] = text_color
        
        if accent_color:
            if not hex_pattern.match(accent_color):
                await ctx.send(f"Invalid accent color: `{accent_color}`. Use hex format like #FF6B6B")
                return
            updates["accent_color"] = accent_color
        
        update_user_profile(ctx.author.id, updates)
        
        embed = disnake.Embed(
            title="✅ Rank Card Updated!",
            description=f"Text: {text_color or profile.get('text_color', '#FFFFFF')} | Accent: {accent_color or profile.get('accent_color', '#FF6B6B')}",
            color=disnake.Color.green(),
            timestamp=datetime.utcnow()
        )
        await ctx.send(embed=embed)
    
    # -------------------- Leaderboard Command --------------------
    
    @commands.command(name="leaderboard", aliases=["lb", "ranks"], description="View the server XP leaderboard.")
    async def leaderboard(self, ctx):
        """View server XP leaderboard."""
        data = load_leveling_data()
        
        if "guilds" not in data or str(ctx.guild.id) not in data["guilds"]:
            await ctx.send("No XP data yet for this server!")
            return
        
        guild_data = data["guilds"][str(ctx.guild.id)]
        
        # Sort by XP
        sorted_users = sorted(
            guild_data.items(),
            key=lambda x: x[1].get("xp", 0),
            reverse=True
        )[:10]
        
        embed = disnake.Embed(
            title=f"🏆 {ctx.guild.name} Leaderboard",
            color=disnake.Color.gold()
        )
        
        medals = ["🥇", "🥈", "🥉", "4️⃣", "5️⃣", "6️⃣", "7️⃣", "8️⃣", "9️⃣", "🔟"]
        
        for i, (user_id, user_data) in enumerate(sorted_users, 1):
            user = ctx.guild.get_member(int(user_id))
            username = user.name if user else f"User {user_id}"
            xp = user_data.get("xp", 0)
            level = user_data.get("level", 0)
            
            embed.add_field(
                name=f"{medals[i-1]} #{i} {username}",
                value=f"Level **{level}** • **{xp:,}** XP",
                inline=False
            )
        
        await ctx.send(embed=embed)
    
    # -------------------- Levelup Test Command --------------------
    
    @commands.command(name="levelup", description="Test level up notification.")
    async def levelup(self, ctx):
        """Test level up notification."""
        user_data = get_user_data(ctx.author.id, ctx.guild.id)
        
        await ctx.send(f"Current level: **{user_data.get('level', 0)}**\n"
                      f"Total XP: **{user_data.get('xp', 0):,}**")
    
    # -------------------- Admin Level Commands --------------------
    
    @commands.command(name="setlevel", description="Set a user's level (admin).")
    @commands.has_guild_permissions(administrator=True)
    async def setlevel(self, ctx, member:
        disnake.Member, level: int):
        """Set a user's level."""
        if level < 0:
            level = 0
        
        # Calculate XP for that level
        total_xp = 0
        for l in range(1, level + 1):
            total_xp += xp_for_level(l)
        
        user_data = get_user_data(member.id, ctx.guild.id)
        user_data["xp"] = total_xp
        user_data["level"] = level
        
        data = load_leveling_data()
        data["guilds"][str(ctx.guild.id)][str(member.id)] = user_data
        save_leveling_data(data)
        
        await ctx.send(f"✅ Set **{member.name}**'s level to **{level}**!", delete_after=10)
    
    @commands.command(name="addxp", description="Add XP to a user (admin).")
    @commands.has_guild_permissions(administrator=True)
    async def addxp(self, ctx, member:
        disnake.Member, xp: int):
        """Add XP to a user."""
        old_level, new_level, leveled_up = update_user_xp(member.id, xp, ctx.guild.id)
        
        await ctx.send(f"✅ Added **{xp}** XP to **{member.name}**!\n"
                      f"Level: **{old_level}** → **{new_level}**")
    
    @commands.command(name="resetlevel", description="Reset a user's level (admin).")
    @commands.has_guild_permissions(administrator=True)
    async def resetlevel(self, ctx, member:
        disnake.Member):
        """Reset a user's level."""
        user_data = get_user_data(member.id, ctx.guild.id)
        user_data["xp"] = 0
        user_data["level"] = 0
        user_data["messages"] = 0
        user_data["claimed_rewards"] = []
        
        data = load_leveling_data()
        data["guilds"][str(ctx.guild.id)][str(member.id)] = user_data
        save_leveling_data(data)
        
        await ctx.send(f"✅ Reset **{member.name}**'s level!", delete_after=10)
    
    # -------------------- Level Roles --------------------
    
    @commands.group(name="levelroles", description="Manage level roles.")
    @commands.has_guild_permissions(administrator=True)
    async def levelroles(self, ctx):
        """Manage level roles."""
        if ctx.invoked_subcommand is None:
            config = LevelingConfig.get_guild_config(ctx.guild.id)
            level_roles = config.get("level_roles", {})
            
            if not level_roles:
                await ctx.send("No level roles set. Use `!levelroles add <level> <role>` to add one.")
                return
            
            embed = disnake.Embed(title="📝 Level Roles", color=disnake.Color.blurple())
            
            for level, role_id in sorted(level_roles.items(), key=lambda x: int(x[0])):
                role = ctx.guild.get_role(int(role_id))
                role_name = role.name if role else f"Role {role_id}"
                embed.add_field(name=f"Level {level}", value=role_name, inline=True)
            
            await ctx.send(embed=embed)
    
    @levelroles.command(name="add")
    async def levelroles_add(self, ctx, level:
        int, role: disnake.Role):
        """Add a level role."""
        config = LevelingConfig.get_guild_config(ctx.guild.id)
        level_roles = config.setdefault("level_roles", {})
        level_roles[str(level)] = str(role.id)
        
        LevelingConfig.update_guild_config(ctx.guild.id, {"level_roles": level_roles})
        
        await ctx.send(f"✅ When users reach level **{level}**, they'll get **{role.mention}**!", delete_after=10)
    
    @levelroles.command(name="remove")
    async def levelroles_remove(self, ctx, level:
        int):
        """Remove a level role."""
        config = LevelingConfig.get_guild_config(ctx.guild.id)
        level_roles = config.get("level_roles", {})
        
        if str(level) in level_roles:
            del level_roles[str(level)]
            LevelingConfig.update_guild_config(ctx.guild.id, {"level_roles": level_roles})
            await ctx.send(f"✅ Removed level role for level **{level}**!", delete_after=10)
        else:
            await ctx.send(f"No level role set for level **{level}**.")
    
    # -------------------- XP Settings --------------------
    
    @commands.group(name="xpsettings", description="Configure XP settings.")
    @commands.has_guild_permissions(administrator=True)
    async def xpsettings(self, ctx):
        """Configure XP settings."""
        if ctx.invoked_subcommand is None:
            config = LevelingConfig.get_guild_config(ctx.guild.id)
            
            embed = disnake.Embed(title="⚙️ XP Settings", color=disnake.Color.blurple())
            embed.add_field(name="XP per message", value=f"**{config.get('xp_per_message', 15)}** - **{config.get('max_xp_per_message', 25)}**")
            embed.add_field(name="Cooldown", value=f"**{config.get('xp_cooldown_seconds', 60)}** seconds")
            embed.add_field(name="Level up announce", value="✅ On" if config.get("levelup_announce", True) else "❌ Off")
            embed.add_field(name="Level up DM", value="✅ On" if config.get("levelup_dm", False) else "❌ Off")
            
            channel_id = config.get("levelup_channel")
            if channel_id:
                channel = ctx.guild.get_channel(int(channel_id))
                embed.add_field(name="Level up channel", value=channel.mention if channel else "#deleted")
            
            await ctx.send(embed=embed)
    
    @xpsettings.command(name="xprange")
    async def xpsettings_xprange(self, ctx, min_xp:
        int, max_xp: int):
        """Set XP range per message."""
        if min_xp < 1 or max_xp < min_xp:
            await ctx.send("Invalid XP range!")
            return
        
        LevelingConfig.update_guild_config(ctx.guild.id, {
            "xp_per_message": min_xp,
            "max_xp_per_message": max_xp
        })
        
        await ctx.send(f"✅ XP per message: **{min_xp}** - **{max_xp}**", delete_after=10)
    
    @xpsettings.command(name="cooldown")
    async def xpsettings_cooldown(self, ctx, seconds:
        int):
        """Set XP cooldown."""
        if seconds < 0:
            seconds = 0
        
        LevelingConfig.update_guild_config(ctx.guild.id, {"xp_cooldown_seconds": seconds})
        
        await ctx.send(f"✅ XP cooldown set to **{seconds}** seconds!", delete_after=10)
    
    @xpsettings.command(name="announce")
    async def xpsettings_announce(self, ctx, toggle:
        str):
        """Toggle level up announcements."""
        if toggle.lower() in ["on", "true", "yes"]:
            LevelingConfig.update_guild_config(ctx.guild.id, {"levelup_announce": True})
            await ctx.send("✅ Level up announcements enabled!", delete_after=10)
        else:
            LevelingConfig.update_guild_config(ctx.guild.id, {"levelup_announce": False})
            await ctx.send("❌ Level up announcements disabled!", delete_after=10)
    
    @xpsettings.command(name="dm")
    async def xpsettings_dm(self, ctx, toggle:
        str):
        """Toggle level up DMs."""
        if toggle.lower() in ["on", "true", "yes"]:
            LevelingConfig.update_guild_config(ctx.guild.id, {"levelup_dm": True})
            await ctx.send("✅ Level up DMs enabled!", delete_after=10)
        else:
            LevelingConfig.update_guild_config(ctx.guild.id, {"levelup_dm": False})
            await ctx.send("❌ Level up DMs disabled!", delete_after=10)
    
    @xpsettings.command(name="channel")
    async def xpsettings_channel(self, ctx, channel:
        disnake.TextChannel = None):
        """Set level up announcement channel."""
        if channel is None:
            LevelingConfig.update_guild_config(ctx.guild.id, {"levelup_channel": None})
            await ctx.send("✅ Level up channel cleared!", delete_after=10)
        else:
            LevelingConfig.update_guild_config(ctx.guild.id, {"levelup_channel": str(channel.id)})
            await ctx.send(f"✅ Level up channel set to {channel.mention}!", delete_after=10)
    
    # -------------------- Economy Commands --------------------
    
    @commands.command(name="daily", description="Claim your daily coins!")
    async def daily(self, ctx):
        """Claim daily coins."""
        config = EconomyConfig.load().get("global", {})
        user_data = EconomyConfig.get_user_data(ctx.author.id, ctx.guild.id)
        
        last_daily = user_data.get("last_daily")
        cooldown = int(config.get("daily_cooldown_seconds", 86400))
        
        if last_daily:
            last_time = datetime.fromisoformat(last_daily)
            if (datetime.utcnow() - last_time).total_seconds() < cooldown:
                remaining = cooldown - (datetime.utcnow() - last_time).total_seconds()
                hours = int(remaining // 3600)
                minutes = int((remaining % 3600) // 60)
                await ctx.send(f"⏰ You can claim daily in **{hours}h {minutes}m**!")
                return
        
        # Give daily coins
        minCoins = int(config.get("daily_min", 50))
        maxCoins = int(config.get("daily_max", 150))
        coins = random.randint(minCoins, maxCoins)

        EconomyConfig.adjust_coins(ctx.author.id, ctx.guild.id, coins, earned=True)
        EconomyConfig.update_user(ctx.author.id, ctx.guild.id, {"last_daily": datetime.utcnow().isoformat()})
        updated = EconomyConfig.get_user_data(ctx.author.id, ctx.guild.id)
        
        embed = disnake.Embed(
            title="💰 Daily Claimed!",
            description=f"You received **{coins}** coins!",
            color=disnake.Color.gold()
        )
        embed.add_field(name="Balance", value=f"**{updated.get('coins', 0):,}** coins")
        
        await ctx.send(embed=embed)
    
    @commands.command(name="balance", aliases=["bal", "coins"], description="Check your coin balance.")
    async def balance(self, ctx, member:
        disnake.Member = None):
        """Check balance."""
        member = member or ctx.author
        user_data = EconomyConfig.get_user_data(member.id, ctx.guild.id)
        
        embed = disnake.Embed(
            title=f"💰 {member.name}'s Balance",
            color=member.color
        )
        embed.set_thumbnail(url=member.display_avatar.url)
        embed.add_field(name="Coins", value=f"**{user_data.get('coins', 0):,}**")
        embed.add_field(name="Total Earned", value=f"**{user_data.get('total_earned', 0):,}**")
        embed.add_field(name="Total Spent", value=f"**{user_data.get('total_spent', 0):,}**")
        
        await ctx.send(embed=embed)
    
    @commands.command(name="pay", description="Pay coins to another user.")
    async def pay(self, ctx, member:
        disnake.Member, amount: int):
        """Pay coins to another user."""
        if amount < 1:
            await ctx.send("Amount must be at least 1!")
            return
        
        if member.id == ctx.author.id:
            await ctx.send("You can't pay yourself!")
            return
        
        sender_data = EconomyConfig.get_user_data(ctx.author.id, ctx.guild.id)
        
        if sender_data.get("coins", 0) < amount:
            await ctx.send(f"You don't have enough coins! Balance: **{sender_data.get('coins', 0)}**")
            return
        
        # Transfer coins
        EconomyConfig.adjust_coins(ctx.author.id, ctx.guild.id, -amount, spent=True)
        EconomyConfig.adjust_coins(member.id, ctx.guild.id, amount, earned=True)
        
        await ctx.send(f"✅ You paid **{amount}** coins to **{member.name}**!", delete_after=10)

    @commands.command(name="shop", description="View available shop items.")
    async def shop(self, ctx):
        """Show the economy shop."""
        items = EconomyConfig.get_shop_items()
        if not items:
            await ctx.send("The shop is empty right now.")
            return

        embed = disnake.Embed(
            title="🛒 Economy Shop",
            description="Use `!buy <item_id> [quantity]` to purchase an item.",
            color=disnake.Color.blurple()
        )

        ordered = sorted(items.items(), key=lambda x: int(x[1].get("price", 0)))
        for item_id, item in ordered:
            name = item.get("name", item_id)
            price = int(item.get("price", 0))
            desc = item.get("description", "No description")
            embed.add_field(
                name=f"{name} • {price} coins",
                value=f"ID: `{item_id}`\n{desc}",
                inline=False
            )

        await ctx.send(embed=embed)

    @commands.command(name="buy", description="Buy an item from the shop.")
    async def buy(self, ctx, item_id:
        str, quantity: int = 1):
        """Buy shop items and store them in user inventory."""
        if quantity < 1:
            await ctx.send("Quantity must be at least 1.")
            return

        items = EconomyConfig.get_shop_items()
        key = item_id.lower()
        if key not in items:
            await ctx.send(f"Item `{item_id}` was not found. Use `!shop` to view available IDs.")
            return

        item = items[key]
        price = int(item.get("price", 0))
        if price < 1:
            await ctx.send("That item is currently unavailable.")
            return

        total_cost = price * quantity
        user_data = EconomyConfig.get_user_data(ctx.author.id, ctx.guild.id)
        balance = int(user_data.get("coins", 0))
        if balance < total_cost:
            await ctx.send(f"You need **{total_cost:,}** coins but only have **{balance:,}**.")
            return

        EconomyConfig.adjust_coins(ctx.author.id, ctx.guild.id, -total_cost, spent=True)
        updated = EconomyConfig.get_user_data(ctx.author.id, ctx.guild.id)
        inventory = updated.get("inventory", {})
        inventory[key] = int(inventory.get(key, 0)) + quantity
        EconomyConfig.update_user(ctx.author.id, ctx.guild.id, {"inventory": inventory})

        await ctx.send(
            f"✅ Purchased **{quantity}x {item.get('name', key)}** for **{total_cost:,}** coins. "
            f"New balance: **{EconomyConfig.get_user_data(ctx.author.id, ctx.guild.id).get('coins', 0):,}**"
        )

    @commands.command(name="inventory", aliases=["inv"], description="View your inventory items.")
    async def inventory(self, ctx, member:
        disnake.Member = None):
        """Show purchased inventory items."""
        member = member or ctx.author
        user_data = EconomyConfig.get_user_data(member.id, ctx.guild.id)
        inventory = user_data.get("inventory", {})
        items = EconomyConfig.get_shop_items()

        embed = disnake.Embed(
            title=f"🎒 {member.name}'s Inventory",
            color=member.color if hasattr(member, "color") else disnake.Color.blurple()
        )

        if not inventory:
            embed.description = "No items yet. Use `!shop` and `!buy` to get started."
            await ctx.send(embed=embed)
            return

        for item_id, qty in sorted(inventory.items(), key=lambda x: x[0]):
            item_name = items.get(item_id, {}).get("name", item_id)
            embed.add_field(name=item_name, value=f"Quantity: **{qty}**", inline=True)

        await ctx.send(embed=embed)

    # -------------------- Admin Shop Management --------------------

    @commands.command(name="shopadd", description="Add an item to the shop (admin only).")
    @commands.has_guild_permissions(administrator=True)
    async def shopadd(self, ctx, item_id:
        str, price: int, name: str, *, description: str):
        """Add a shop item (admin only)."""
        if price < 1:
            await ctx.send("Price must be at least 1 coin.")
            return

        data = EconomyConfig.load()
        shop_items = data["global"].get("shop_items", {})
        
        item_id_lower = item_id.lower()
        if item_id_lower in shop_items:
            await ctx.send(f"Item `{item_id}` already exists. Use `!shopremove` first.")
            return

        shop_items[item_id_lower] = {
            "name": name,
            "price": price,
            "description": description
        }
        
        data["global"]["shop_items"] = shop_items
        EconomyConfig.save(data)

        await ctx.send(
            f"✅ Added **{name}** (`{item_id}`) to the shop for **{price}** coins.\n"
            f"Description: {description}"
        )

    @commands.command(name="shopremove", description="Remove an item from the shop (admin only).")
    @commands.has_guild_permissions(administrator=True)
    async def shopremove(self, ctx, item_id:
        str):
        """Remove a shop item (admin only)."""
        data = EconomyConfig.load()
        shop_items = data["global"].get("shop_items", {})
        
        item_id_lower = item_id.lower()
        if item_id_lower not in shop_items:
            await ctx.send(f"Item `{item_id}` not found in shop.")
            return

        item_name = shop_items[item_id_lower].get("name", item_id)
        del shop_items[item_id_lower]
        
        data["global"]["shop_items"] = shop_items
        EconomyConfig.save(data)

        await ctx.send(f"✅ Removed **{item_name}** from the shop.", delete_after=10)

    # -------------------- Marketplace (User Black Market) --------------------

    @commands.command(name="marketlist", aliases=["market", "marketplace"], description="View marketplace listings.")
    async def marketlist(self, ctx):
        """View all user marketplace listings."""
        listings = EconomyConfig.get_marketplace_listings(ctx.guild.id)
        
        if not listings:
            await ctx.send("📦 Marketplace is empty. Use `!marketadd <item_name> <price> [quantity]` to create a listing.")
            return

        embed = disnake.Embed(
            title="🏪 User Marketplace",
            description="React to buy or use `!marketbuy <listing_id> [quantity]`",
            color=disnake.Color.gold()
        )

        for listing_id, listing in sorted(listings.items(), key=lambda x: x[0], reverse=True):
            seller_id = listing.get("seller_id")
            seller = ctx.guild.get_member(seller_id)
            seller_name = seller.mention if seller else f"User {seller_id}"
            
            item_name = listing.get("item_name", "Unknown")
            price = int(listing.get("price", 0))
            qty = int(listing.get("quantity", 0))
            
            embed.add_field(
                name=f"{item_name} • {price} coins",
                value=f"Seller: {seller_name}\nQty: **{qty}** | ID: `{listing_id}`",
                inline=False
            )

        await ctx.send(embed=embed)

    @commands.command(name="marketadd", aliases=["mlisting"], description="Create a marketplace listing.")
    async def marketadd(self, ctx, quantity:
        int, price: int, *, item_name: str):
        """Create a user marketplace listing."""
        if quantity < 1:
            await ctx.send("Quantity must be at least 1.")
            return
        if price < 1:
            await ctx.send("Price must be at least 1 coin.")
            return

        listing_id = EconomyConfig.add_marketplace_listing(ctx.guild.id, ctx.author.id, item_name, price, quantity)

        await ctx.send(
            f"✅ Created marketplace listing!\n"
            f"Item: **{item_name}**\n"
            f"Quantity: **{quantity}**\n"
            f"Price: **{price}** coins each\n"
            f"Listing ID: `{listing_id}`\n"
            f"Use `!marketbuy {listing_id} [qty]` to let others buy!"
        )

    @commands.command(name="marketbuy", aliases=["mbuy"], description="Buy from a user marketplace listing.")
    async def marketbuy(self, ctx, listing_id:
        str, quantity: int = 1):
        """Purchase from a marketplace listing."""
        if quantity < 1:
            await ctx.send("Quantity must be at least 1.")
            return

        listings = EconomyConfig.get_marketplace_listings(ctx.guild.id)
        if listing_id not in listings:
            await ctx.send(f"Listing `{listing_id}` not found.")
            return

        listing = listings[listing_id]
        seller_id = listing.get("seller_id")
        
        if seller_id == ctx.author.id:
            await ctx.send("You can't buy from your own listing!")
            return

        item_name = listing.get("item_name", "Unknown")
        price_per = int(listing.get("price", 0))
        available_qty = int(listing.get("quantity", 0))

        if quantity > available_qty:
            await ctx.send(f"Only **{available_qty}** available in this listing.")
            return

        total_cost = price_per * quantity
        buyer_data = EconomyConfig.get_user_data(ctx.author.id, ctx.guild.id)
        buyer_balance = int(buyer_data.get("coins", 0))

        if buyer_balance < total_cost:
            await ctx.send(f"You need **{total_cost:,}** coins but only have **{buyer_balance:,}**.")
            return

        # Deduct from buyer
        EconomyConfig.adjust_coins(ctx.author.id, ctx.guild.id, -total_cost, spent=True)
        
        # Give to seller
        EconomyConfig.adjust_coins(seller_id, ctx.guild.id, total_cost, earned=True)

        # Update marketplace listing or remove if sold out
        if quantity >= available_qty:
            EconomyConfig.remove_marketplace_listing(ctx.guild.id, listing_id)
            msg_status = "Listing sold out!"
        else:
            EconomyConfig.update_marketplace_listing(ctx.guild.id, listing_id, quantity)
            msg_status = f"**{available_qty - quantity}** remaining in listing."

        seller = ctx.guild.get_member(seller_id)
        seller_name = seller.mention if seller else f"User {seller_id}"

        await ctx.send(
            f"✅ Purchase successful!\n"
            f"Bought **{quantity}x {item_name}** for **{total_cost:,}** coins\n"
            f"Seller: {seller_name}\n"
            f"Your balance: **{EconomyConfig.get_user_data(ctx.author.id, ctx.guild.id).get('coins', 0):,}** coins\n"
            f"{msg_status}"
        )

    @commands.command(name="marketmy", aliases=["mmy"], description="View your marketplace listings.")
    async def marketmy(self, ctx):
        """Show user's active marketplace listings."""
        listings = EconomyConfig.get_marketplace_listings(ctx.guild.id)
        
        my_listings = {lid: l for lid, l in listings.items() if l.get("seller_id") == ctx.author.id}
        
        if not my_listings:
            await ctx.send("You have no active marketplace listings. Use `!marketadd <qty> <price> <item_name>` to create one.")
            return

        embed = disnake.Embed(
            title="🏪 My Marketplace Listings",
            color=disnake.Color.green()
        )

        total_value = 0
        for listing_id, listing in sorted(my_listings.items(), key=lambda x: x[0], reverse=True):
            item_name = listing.get("item_name", "Unknown")
            price = int(listing.get("price", 0))
            qty = int(listing.get("quantity", 0))
            listing_value = price * qty
            total_value += listing_value

            embed.add_field(
                name=f"{item_name}",
                value=f"Price: **{price}** coins | Qty: **{qty}** | Value: **{listing_value:,}**\nID: `{listing_id}`",
                inline=False
            )

        embed.set_footer(text=f"Total listing value: {total_value:,} coins")
        await ctx.send(embed=embed)

    # -------------------- Lootbox System --------------------

    @commands.command(name="lootbox", description="Purchase and open a lootbox.")
    async def lootbox(self, ctx, tier:
        str = "common"):
        """Purchase and open a lootbox with random rewards."""
        tier = tier.lower()
        
        lootbox_tiers = EconomyConfig.get_global_setting("lootbox_tiers", EconomyConfig.DEFAULT_CONFIG.get("lootbox_tiers", {}))
        if tier not in lootbox_tiers:
            tier_list = ", ".join(lootbox_tiers.keys())
            await ctx.send(f"Invalid tier. Available tiers: **{tier_list}**")
            return

        tier_data = lootbox_tiers[tier]
        cost = tier_data.get("cost", 100)

        user_data = EconomyConfig.get_user_data(ctx.author.id, ctx.guild.id)
        balance = int(user_data.get("coins", 0))

        if balance < cost:
            await ctx.send(f"You need **{cost:,}** coins but only have **{balance:,}**.")
            return

        # Deduct cost
        EconomyConfig.adjust_coins(ctx.author.id, ctx.guild.id, -cost, spent=True)

        # Determine reward type by random chance
        lootbox_rewards = EconomyConfig.get_global_setting("lootbox_rewards", EconomyConfig.DEFAULT_CONFIG.get("lootbox_rewards", {}))
        reward_pool = lootbox_rewards.get(tier, {})

        reward_type = None
        reward_amount = 0
        reward_item = None

        # Pick reward based on probabilities
        rand = random.random()
        cumulative = 0

        for reward_name, reward_data in reward_pool.items():
            chance = reward_data.get("chance", 0)
            cumulative += chance
            if rand < cumulative:
                reward_type = reward_name
                if reward_name == "coins":
                    reward_amount = random.randint(
                        reward_data.get("min", 30),
                        reward_data.get("max", 100)
                    )
                elif reward_name == "xp_boost":
                    reward_amount = reward_data.get("amount", 50)
                else:  # item rewards
                    reward_item = reward_name
                break

        # Default to coins if nothing selected
        if not reward_type:
            reward_type = "coins"
            reward_amount = random.randint(30, 100)

        # Apply reward
        emoji = tier_data.get("emoji", "📦")
        reward_text = ""

        if reward_type == "coins":
            EconomyConfig.adjust_coins(ctx.author.id, ctx.guild.id, reward_amount, earned=True)
            reward_text = f"💰 **{reward_amount}** coins"
        elif reward_type == "xp_boost":
            # Store XP boost in inventory for future use
            updated = EconomyConfig.get_user_data(ctx.author.id, ctx.guild.id)
            inventory = updated.get("inventory", {})
            xp_boost_key = f"xp_boost_{reward_amount}"
            inventory[xp_boost_key] = int(inventory.get(xp_boost_key, 0)) + 1
            EconomyConfig.update_user(ctx.author.id, ctx.guild.id, {"inventory": inventory})
            reward_text = f"⭐ **{reward_amount}** XP Boost Token"
        else:  # Item rewards
            item_key = f"{tier}_item"
            updated = EconomyConfig.get_user_data(ctx.author.id, ctx.guild.id)
            inventory = updated.get("inventory", {})
            inventory[item_key] = int(inventory.get(item_key, 0)) + 1
            EconomyConfig.update_user(ctx.author.id, ctx.guild.id, {"inventory": inventory})
            item_label = reward_item.replace("_", " ").title()
            reward_text = f"✨ **{item_label}**"

        updated_data = EconomyConfig.get_user_data(ctx.author.id, ctx.guild.id)
        new_balance = int(updated_data.get("coins", 0))

        embed = disnake.Embed(
            title=f"{emoji} {tier.upper()} LOOTBOX OPENED!",
            color=disnake.Color.blurple(),
            timestamp=datetime.utcnow()
        )
        embed.add_field(name="You received:", value=reward_text, inline=False)
        embed.add_field(name="Coins", value=f"{new_balance:,}", inline=True)
        embed.set_footer(text=f"Lootbox cost: {cost} coins", icon_url=ctx.author.display_avatar.url)

        await ctx.send(embed=embed)

    @commands.command(name="lootboxshop", description="View available lootbox tiers.")
    async def lootboxshop(self, ctx):
        """View lootbox tiers and their costs."""
        lootbox_tiers = EconomyConfig.get_global_setting("lootbox_tiers", EconomyConfig.DEFAULT_CONFIG.get("lootbox_tiers", {}))
        
        if not lootbox_tiers:
            await ctx.send("No lootboxes available.")
            return

        embed = disnake.Embed(
            title="🎁 Lootbox Shop",
            description="Use `!lootbox <tier>` to purchase a lootbox",
            color=disnake.Color.gold()
        )

        for tier_name in ["common", "rare", "epic", "legendary"]:
            if tier_name in lootbox_tiers:
                tier_data = lootbox_tiers[tier_name]
                emoji = tier_data.get("emoji", "📦")
                cost = tier_data.get("cost", 100)
                embed.add_field(
                    name=f"{emoji} {tier_name.upper()}",
                    value=f"**{cost}** coins",
                    inline=True
                )

        await ctx.send(embed=embed)

    @commands.command(name="coinflip", aliases=["cf"], description="Flip a coin and bet your coins.")
    async def coinflip(self, ctx, amount:
        int, choice: str):
        """Coinflip minigame."""
        if amount < 1:
            await ctx.send("Bet must be at least 1 coin.")
            return

        choice = choice.lower()
        if choice in ["h", "head"]:
            choice = "heads"
        elif choice in ["t", "tail"]:
            choice = "tails"

        if choice not in ["heads", "tails"]:
            await ctx.send("Choose `heads` or `tails`. Example: `!coinflip 200 heads`")
            return

        user_data = EconomyConfig.get_user_data(ctx.author.id, ctx.guild.id)
        if int(user_data.get("coins", 0)) < amount:
            await ctx.send(f"You only have **{user_data.get('coins', 0):,}** coins.")
            return

        result = random.choice(["heads", "tails"])
        multiplier = float(EconomyConfig.get_global_setting("coinflip_multiplier", 2.0) or 2.0)
        if multiplier < 1.1:
            multiplier = 2.0

        if result == choice:
            profit = max(1, int(amount * (multiplier - 1)))
            updated = EconomyConfig.adjust_coins(ctx.author.id, ctx.guild.id, profit, earned=True)
            await ctx.send(f"🪙 It landed on **{result}**. You won **{profit:,}** coins! Balance: **{updated.get('coins', 0):,}**")
        else:
            updated = EconomyConfig.adjust_coins(ctx.author.id, ctx.guild.id, -amount, spent=True)
            await ctx.send(f"🪙 It landed on **{result}**. You lost **{amount:,}** coins. Balance: **{updated.get('coins', 0):,}**")

    @commands.command(name="dice", description="Guess a dice roll (1-6) and bet coins.")
    async def dice(self, ctx, amount:
        int, guess: int):
        """Dice minigame."""
        if amount < 1:
            await ctx.send("Bet must be at least 1 coin.")
            return
        if guess < 1 or guess > 6:
            await ctx.send("Your guess must be between 1 and 6.")
            return

        user_data = EconomyConfig.get_user_data(ctx.author.id, ctx.guild.id)
        if int(user_data.get("coins", 0)) < amount:
            await ctx.send(f"You only have **{user_data.get('coins', 0):,}** coins.")
            return

        roll = random.randint(1, 6)
        multiplier = float(EconomyConfig.get_global_setting("dice_multiplier", 5.0) or 5.0)
        if multiplier < 1.1:
            multiplier = 5.0

        if roll == guess:
            profit = max(1, int(amount * (multiplier - 1)))
            updated = EconomyConfig.adjust_coins(ctx.author.id, ctx.guild.id, profit, earned=True)
            await ctx.send(f"🎲 Rolled **{roll}**. Perfect guess! You won **{profit:,}** coins. Balance: **{updated.get('coins', 0):,}**")
        else:
            updated = EconomyConfig.adjust_coins(ctx.author.id, ctx.guild.id, -amount, spent=True)
            await ctx.send(f"🎲 Rolled **{roll}**. You lost **{amount:,}** coins. Balance: **{updated.get('coins', 0):,}**")

    @commands.command(name="slots", description="Spin slots with a coin bet.")
    async def slots(self, ctx, amount:
        int):
        """Slots minigame."""
        if amount < 1:
            await ctx.send("Bet must be at least 1 coin.")
            return

        user_data = EconomyConfig.get_user_data(ctx.author.id, ctx.guild.id)
        if int(user_data.get("coins", 0)) < amount:
            await ctx.send(f"You only have **{user_data.get('coins', 0):,}** coins.")
            return

        symbols = ["🍒", "🍋", "🔔", "⭐", "7️⃣"]
        rolls = [random.choice(symbols) for _ in range(3)]
        counts = {}
        for symbol in rolls:
            counts[symbol] = counts.get(symbol, 0) + 1

        jackpot_mult = float(EconomyConfig.get_global_setting("slots_jackpot_multiplier", 7.0) or 7.0)
        triple_mult = float(EconomyConfig.get_global_setting("slots_triple_multiplier", 4.0) or 4.0)
        double_mult = float(EconomyConfig.get_global_setting("slots_double_multiplier", 2.0) or 2.0)

        result_line = " ".join(rolls)
        if 3 in counts.values():
            winning_symbol = next(s for s, c in counts.items() if c == 3)
            mult = jackpot_mult if winning_symbol == "7️⃣" else triple_mult
            profit = max(1, int(amount * (mult - 1)))
            updated = EconomyConfig.adjust_coins(ctx.author.id, ctx.guild.id, profit, earned=True)
            await ctx.send(
                f"🎰 `{result_line}`\nJackpot! You won **{profit:,}** coins. "
                f"Balance: **{updated.get('coins', 0):,}**"
            )
        elif 2 in counts.values():
            profit = max(1, int(amount * (double_mult - 1)))
            updated = EconomyConfig.adjust_coins(ctx.author.id, ctx.guild.id, profit, earned=True)
            await ctx.send(
                f"🎰 `{result_line}`\nNice! Two matched. You won **{profit:,}** coins. "
                f"Balance: **{updated.get('coins', 0):,}**"
            )
        else:
            updated = EconomyConfig.adjust_coins(ctx.author.id, ctx.guild.id, -amount, spent=True)
            await ctx.send(
                f"🎰 `{result_line}`\nNo match. You lost **{amount:,}** coins. "
                f"Balance: **{updated.get('coins', 0):,}**"
            )
    
    # -------------------- Work Command --------------------
    
    @commands.command(name="work", description="Work a job to earn coins and field skill XP.")
    async def work(self, ctx, *, job:
        str = None):
        """Work a chosen/random job, gain coins, and progress field-specific skills."""
        jobs_config = self._get_work_jobs_config()
        if not jobs_config:
            await ctx.send("No work jobs are configured right now.")
            return

        if job:
            job_key = self._normalize_job_key(job)
            if job_key not in jobs_config:
                available = ", ".join(sorted(k.replace("_", " ") for k in jobs_config.keys()))
                await ctx.send(f"Unknown work field. Available fields: **{available}**")
                return
        else:
            job_key = random.choice(list(jobs_config.keys()))

        tree_cfg = self._get_work_skill_tree_config()
        user_data = EconomyConfig.get_user_data(ctx.author.id, ctx.guild.id)
        profile = self._ensure_work_skill_profile(user_data, job_key, tree_cfg)

        upgrades_cfg = tree_cfg.get("upgrades", {}) if isinstance(tree_cfg, dict) else {}
        discipline_cfg = upgrades_cfg.get("discipline", {}) if isinstance(upgrades_cfg, dict) else {}
        discipline_level = int(profile.get("upgrades", {}).get("discipline", 0))

        cooldown_base = int(EconomyConfig.get_global_setting("work_cooldown_seconds", 3600) or 3600)
        cooldown_reduction = float(discipline_cfg.get("cooldown_reduction_per_level", 0.04) or 0.04) * discipline_level
        cooldown_cap = float(discipline_cfg.get("max_total_reduction", 0.70) or 0.70)
        cooldown_reduction = min(max(0.0, cooldown_reduction), cooldown_cap)
        cooldown_sec = max(60, int(cooldown_base * (1 - cooldown_reduction)))

        now = datetime.utcnow()
        last_work_jobs = user_data.get("last_work_jobs", {})
        if not isinstance(last_work_jobs, dict):
            last_work_jobs = {}

        last_work = last_work_jobs.get(job_key) or user_data.get("last_work")
        if last_work:
            try:
                last_work_time = datetime.fromisoformat(last_work)
                remaining = cooldown_sec - (now - last_work_time).total_seconds()
                if remaining > 0:
                    hours, remainder = divmod(int(remaining), 3600)
                    minutes = remainder // 60
                    await ctx.send(
                        f"⏳ You are still on cooldown for **{job_key.replace('_', ' ').title()}**. "
                        f"Try again in **{hours}h {minutes}m**."
                    )
                    return
            except ValueError:
                pass

        job_data = jobs_config[job_key]
        min_pay = int(job_data.get("min_pay", 50) or 50)
        max_pay = int(job_data.get("max_pay", max(min_pay, 50)) or max(min_pay, 50))
        if max_pay < min_pay:
            min_pay, max_pay = max_pay, min_pay

        base_pay = random.randint(min_pay, max_pay)

        # Skill-based pay bonuses
        skill_level = int(profile.get("level", 0))
        level_pay_bonus = float(tree_cfg.get("level_pay_bonus", 0.02) or 0.02) * skill_level

        efficiency_cfg = upgrades_cfg.get("efficiency", {}) if isinstance(upgrades_cfg, dict) else {}
        efficiency_level = int(profile.get("upgrades", {}).get("efficiency", 0))
        efficiency_bonus = float(efficiency_cfg.get("pay_bonus_per_level", 0.05) or 0.05) * efficiency_level

        fortune_cfg = upgrades_cfg.get("fortune", {}) if isinstance(upgrades_cfg, dict) else {}
        fortune_level = int(profile.get("upgrades", {}).get("fortune", 0))
        fortune_chance = min(0.95, float(fortune_cfg.get("bonus_chance_per_level", 0.04) or 0.04) * fortune_level)
        fortune_mult = float(fortune_cfg.get("bonus_multiplier", 0.35) or 0.35)
        fortune_triggered = random.random() < fortune_chance if fortune_level > 0 else False
        fortune_bonus = int(base_pay * fortune_mult) if fortune_triggered else 0

        pay = int(round(base_pay * (1 + level_pay_bonus + efficiency_bonus))) + fortune_bonus
        pay = max(1, pay)

        EconomyConfig.adjust_coins(ctx.author.id, ctx.guild.id, pay, earned=True)

        # Skill XP gain and level-up loop
        xp_min = int(tree_cfg.get("xp_gain_min", 16) or 16)
        xp_max = int(tree_cfg.get("xp_gain_max", max(xp_min, 16)) or max(xp_min, 16))
        if xp_max < xp_min:
            xp_min, xp_max = xp_max, xp_min
        xp_gain = random.randint(xp_min, xp_max)

        profile["times_worked"] = int(profile.get("times_worked", 0)) + 1
        profile["total_earned"] = int(profile.get("total_earned", 0)) + pay
        profile["xp"] = int(profile.get("xp", 0)) + xp_gain

        points_earned = 0
        while True:
            needed = self._xp_needed_for_work_level(int(profile.get("level", 0)), tree_cfg)
            if int(profile.get("xp", 0)) < needed:
                break
            profile["xp"] = int(profile.get("xp", 0)) - needed
            profile["level"] = int(profile.get("level", 0)) + 1
            profile["unspent_points"] = int(profile.get("unspent_points", 0)) + 1
            points_earned += 1

        last_work_jobs[job_key] = now.isoformat()
        user_data["last_work"] = now.isoformat()
        user_data["last_work_jobs"] = last_work_jobs

        EconomyConfig.update_user(
            ctx.author.id,
            ctx.guild.id,
            {
                "last_work": user_data.get("last_work"),
                "last_work_jobs": user_data.get("last_work_jobs", {}),
                "work_skills": user_data.get("work_skills", {})
            }
        )

        updated_data = EconomyConfig.get_user_data(ctx.author.id, ctx.guild.id)
        next_xp = self._xp_needed_for_work_level(int(profile.get("level", 0)), tree_cfg)
        bonus_lines = [
            f"Base: **{base_pay:,}**",
            f"Level bonus: **+{int(round(base_pay * level_pay_bonus)):,}**",
            f"Efficiency bonus: **+{int(round(base_pay * efficiency_bonus)):,}**"
        ]
        if fortune_triggered:
            bonus_lines.append(f"Fortune proc: **+{fortune_bonus:,}**")

        points_line = ""
        if points_earned > 0:
            points_line = (
                f"\n🌟 You earned **{points_earned} skill point(s)** in "
                f"**{job_key.replace('_', ' ').title()}**! Use `!skillup {job_key} <upgrade> [points]`."
            )

        await ctx.send(
            f"{job_data.get('emoji', '💼')} You worked as **{job_key.replace('_', ' ').title()}** and earned **{pay:,}** coins!\n"
            f"💰 Balance: **{updated_data.get('coins', 0):,}**\n"
            f"📈 Field Level: **{profile.get('level', 0)}** | XP: **{profile.get('xp', 0):,}/{next_xp:,}** | "
            f"Unspent Points: **{profile.get('unspent_points', 0)}**\n"
            f"{', '.join(bonus_lines)}"
            f"{points_line}"
        )

    @commands.command(name="workjobs", description="View work fields, payouts, and your field levels.")
    async def workjobs(self, ctx):
        """List available work fields and current progression snapshot."""
        jobs_config = self._get_work_jobs_config()
        if not jobs_config:
            await ctx.send("No work jobs are configured right now.")
            return

        tree_cfg = self._get_work_skill_tree_config()
        user_data = EconomyConfig.get_user_data(ctx.author.id, ctx.guild.id)
        work_skills = user_data.get("work_skills", {}) if isinstance(user_data.get("work_skills"), dict) else {}

        embed = disnake.Embed(
            title="💼 Work Fields",
            description="Use `!work <field>` to target a specific field, or `!work` for random.",
            color=disnake.Color.teal()
        )

        for job_key, job_data in sorted(jobs_config.items(), key=lambda x: x[0]):
            profile = work_skills.get(job_key, {}) if isinstance(work_skills.get(job_key), dict) else {}
            level = int(profile.get("level", 0))
            unspent = int(profile.get("unspent_points", 0))
            xp = int(profile.get("xp", 0))
            xp_needed = self._xp_needed_for_work_level(level, tree_cfg)

            min_pay = int(job_data.get("min_pay", 0) or 0)
            max_pay = int(job_data.get("max_pay", 0) or 0)

            embed.add_field(
                name=f"{job_data.get('emoji', '💼')} {job_key.replace('_', ' ').title()}",
                value=(
                    f"Pay: **{min_pay:,}-{max_pay:,}**\n"
                    f"Level: **{level}** | XP: **{xp:,}/{xp_needed:,}**\n"
                    f"Unspent Skill Points: **{unspent}**"
                ),
                inline=True
            )

        await ctx.send(embed=embed)

    @commands.command(name="workskills", aliases=["jobskills"], description="View your work skill tree details.")
    async def workskills(self, ctx, *, job:
        str = None):
        """Inspect all work field skills or one specific field."""
        jobs_config = self._get_work_jobs_config()
        if not jobs_config:
            await ctx.send("No work jobs are configured right now.")
            return

        tree_cfg = self._get_work_skill_tree_config()
        upgrades_cfg = tree_cfg.get("upgrades", {}) if isinstance(tree_cfg.get("upgrades", {}), dict) else {}
        user_data = EconomyConfig.get_user_data(ctx.author.id, ctx.guild.id)
        work_skills = user_data.get("work_skills", {}) if isinstance(user_data.get("work_skills"), dict) else {}

        if not job:
            total_points = 0
            embed = disnake.Embed(
                title=f"🧠 {ctx.author.display_name}'s Work Skill Tree",
                description="Use `!workskills <field>` for detailed upgrades in a field.",
                color=disnake.Color.blurple()
            )

            for job_key in sorted(jobs_config.keys()):
                profile = work_skills.get(job_key, {}) if isinstance(work_skills.get(job_key), dict) else {}
                level = int(profile.get("level", 0))
                xp = int(profile.get("xp", 0))
                points = int(profile.get("unspent_points", 0))
                total_points += points
                xp_needed = self._xp_needed_for_work_level(level, tree_cfg)
                embed.add_field(
                    name=job_key.replace("_", " ").title(),
                    value=f"Level **{level}** | XP **{xp:,}/{xp_needed:,}** | Points **{points}**",
                    inline=False
                )

            embed.set_footer(text=f"Total unspent skill points across fields: {total_points}")
            await ctx.send(embed=embed)
            return

        job_key = self._normalize_job_key(job)
        if job_key not in jobs_config:
            available = ", ".join(sorted(k.replace("_", " ") for k in jobs_config.keys()))
            await ctx.send(f"Unknown field. Available fields: **{available}**")
            return

        profile = self._ensure_work_skill_profile(user_data, job_key, tree_cfg)
        EconomyConfig.update_user(ctx.author.id, ctx.guild.id, {"work_skills": user_data.get("work_skills", {})})

        level = int(profile.get("level", 0))
        xp = int(profile.get("xp", 0))
        points = int(profile.get("unspent_points", 0))
        times_worked = int(profile.get("times_worked", 0))
        total_earned = int(profile.get("total_earned", 0))
        xp_needed = self._xp_needed_for_work_level(level, tree_cfg)

        embed = disnake.Embed(
            title=f"🧠 Skill Tree: {job_key.replace('_', ' ').title()}",
            color=disnake.Color.green()
        )
        embed.add_field(name="Progress", value=f"Level **{level}**\nXP **{xp:,}/{xp_needed:,}**", inline=True)
        embed.add_field(name="Unspent Points", value=f"**{points}**", inline=True)
        embed.add_field(name="Lifetime", value=f"Worked **{times_worked:,}** times\nEarned **{total_earned:,}** coins", inline=True)

        upgrades = profile.get("upgrades", {}) if isinstance(profile.get("upgrades"), dict) else {}
        for upgrade_name, cfg in upgrades_cfg.items():
            current_level = int(upgrades.get(upgrade_name, 0))
            max_level = int(cfg.get("max_level", 10) or 10)
            effect = self._describe_upgrade_effect(upgrade_name, current_level, tree_cfg)
            desc = cfg.get("description", "No description")
            embed.add_field(
                name=f"{upgrade_name.title()} ({current_level}/{max_level})",
                value=f"{desc}\nCurrent Effect: {effect}",
                inline=False
            )

        embed.set_footer(text=f"Spend points with: !skillup {job_key} <upgrade> [points]")
        await ctx.send(embed=embed)

    @commands.command(name="skillup", aliases=["skillupgrade"], description="Spend field skill points on a work upgrade.")
    async def skillup(self, ctx, job:
        str, upgrade: str, points: int = 1):
        """Spend unspent field points on upgrade nodes."""
        if points < 1:
            await ctx.send("Points must be at least 1.")
            return

        jobs_config = self._get_work_jobs_config()
        tree_cfg = self._get_work_skill_tree_config()
        upgrades_cfg = tree_cfg.get("upgrades", {}) if isinstance(tree_cfg.get("upgrades", {}), dict) else {}

        job_key = self._normalize_job_key(job)
        if job_key not in jobs_config:
            available = ", ".join(sorted(k.replace("_", " ") for k in jobs_config.keys()))
            await ctx.send(f"Unknown field. Available fields: **{available}**")
            return

        upgrade_key = self._normalize_job_key(upgrade)
        if upgrade_key not in upgrades_cfg:
            available_upgrades = ", ".join(sorted(upgrades_cfg.keys()))
            await ctx.send(f"Unknown upgrade. Available upgrades: **{available_upgrades}**")
            return

        user_data = EconomyConfig.get_user_data(ctx.author.id, ctx.guild.id)
        profile = self._ensure_work_skill_profile(user_data, job_key, tree_cfg)

        unspent = int(profile.get("unspent_points", 0))
        if unspent < points:
            await ctx.send(
                f"You only have **{unspent}** unspent point(s) in **{job_key.replace('_', ' ').title()}**."
            )
            return

        node_cfg = upgrades_cfg.get(upgrade_key, {})
        max_level = int(node_cfg.get("max_level", 10) or 10)
        current_level = int(profile.get("upgrades", {}).get(upgrade_key, 0))
        if current_level >= max_level:
            await ctx.send(f"**{upgrade_key.title()}** is already maxed ({max_level}).")
            return

        spend = min(points, max_level - current_level)
        profile["upgrades"][upgrade_key] = current_level + spend
        profile["unspent_points"] = unspent - spend

        EconomyConfig.update_user(ctx.author.id, ctx.guild.id, {"work_skills": user_data.get("work_skills", {})})

        new_level = int(profile.get("upgrades", {}).get(upgrade_key, 0))
        effect = self._describe_upgrade_effect(upgrade_key, new_level, tree_cfg)
        await ctx.send(
            f"✅ Upgraded **{upgrade_key.title()}** for **{job_key.replace('_', ' ').title()}** by **{spend}** point(s).\n"
            f"New Node Level: **{new_level}/{max_level}**\n"
            f"Current Effect: {effect}\n"
            f"Remaining Unspent Points in field: **{profile.get('unspent_points', 0)}**"
        )
    
    # -------------------- Blackjack Game --------------------
    
    @staticmethod
    def card_value(cards: List[str]) -> int:
        """Calculate Blackjack hand value."""
        value = 0
        aces = 0
        for card in cards:
            if card in ['J', 'Q', 'K']:
                value += 10
            elif card == 'A':
                aces += 1
                value += 11
            else:
                value += int(card)
        
        # Adjust for aces if busting
        while value > 21 and aces > 0:
            value -= 10
            aces -= 1
        
        return value
    
    @commands.command(name="blackjack", description="Play Blackjack with a coin bet.")
    async def blackjack(self, ctx, amount:
        int):
        """Blackjack game."""
        if amount < 1:
            await ctx.send("Bet must be at least 1 coin.")
            return

        user_data = EconomyConfig.get_user_data(ctx.author.id, ctx.guild.id)
        if int(user_data.get("coins", 0)) < amount:
            await ctx.send(f"You only have **{user_data.get('coins', 0):,}** coins.")
            return

        # Game setup
        deck = ['2', '3', '4', '5', '6', '7', '8', '9', '10', 'J', 'Q', 'K', 'A'] * 4
        random.shuffle(deck)
        
        player_hand = [deck.pop(), deck.pop()]
        dealer_hand = [deck.pop(), deck.pop()]
        
        player_value = AdvancedLeveling.card_value(player_hand)
        
        # Check for instant blackjack
        if player_value == 21:
            dealer_value = AdvancedLeveling.card_value(dealer_hand)
            if dealer_value == 21:
                await ctx.send(
                    f"🃏 **BLACKJACK PUSH!**\n"
                    f"Your hand: {' '.join(player_hand)} (**21**)\n"
                    f"Dealer's hand: {' '.join(dealer_hand)} (**21**)\n"
                    f"Bet returned: **{amount}** coins\n"
                    f"Your balance: **{user_data.get('coins', 0):,}** coins"
                )
                return
            else:
                winnings = int(amount * 1.5)
                EconomyConfig.adjust_coins(ctx.author.id, ctx.guild.id, winnings, earned=True)
                updated = EconomyConfig.get_user_data(ctx.author.id, ctx.guild.id)
                await ctx.send(
                    f"🃏 **BLACKJACK! YOU WIN!**\n"
                    f"Your hand: {' '.join(player_hand)} (**21**)\n"
                    f"Dealer's hand: {' '.join(dealer_hand)} (**{AdvancedLeveling.card_value(dealer_hand)}**)\n"
                    f"You won: **{winnings}** coins\n"
                    f"Your balance: **{updated.get('coins', 0):,}** coins"
                )
                return
        
        # Play out game
        bust_msg = await ctx.send(
            f"🃏 **BLACKJACK**\n"
            f"Your hand: {' '.join(player_hand)} (**{player_value}**)\n"
            f"Dealer's hand: {dealer_hand[0]} 🂠\n\n"
            f"React with 🇭 to **Hit** or 🇸 to **Stand**"
        )
        
        await bust_msg.add_reaction("🇭")
        await bust_msg.add_reaction("🇸")
        
        def check_reaction(reaction, user):
            return user == ctx.author and reaction.message.id == bust_msg.id and str(reaction.emoji) in ["🇭", "🇸"]
        
        # Player's turn
        while player_value < 21:
            try:
                reaction, _ = await self.bot.wait_for("reaction_add", timeout=30.0, check=check_reaction)
                await bust_msg.remove_reaction(reaction, ctx.author)
                
                if str(reaction.emoji) == "🇭":
                    player_hand.append(deck.pop())
                    player_value = AdvancedLeveling.card_value(player_hand)
                    
                    if player_value > 21:
                        EconomyConfig.adjust_coins(ctx.author.id, ctx.guild.id, -amount, spent=True)
                        updated = EconomyConfig.get_user_data(ctx.author.id, ctx.guild.id)
                        await ctx.send(
                            f"🃏 **BUST!**\n"
                            f"Your hand: {' '.join(player_hand)} (**{player_value}**)\n"
                            f"You lost: **{amount}** coins\n"
                            f"Your balance: **{updated.get('coins', 0):,}** coins"
                        )
                        return
                    
                    await bust_msg.edit(
                        content=f"🃏 **BLACKJACK**\n"
                        f"Your hand: {' '.join(player_hand)} (**{player_value}**)\n"
                        f"Dealer's hand: {dealer_hand[0]} 🂠\n\n"
                        f"React with 🇭 to **Hit** or 🇸 to **Stand**"
                    )
                else:  # Stand
                    break
            except asyncio.TimeoutError:
                await ctx.send("⏳ Game timed out. Bet returned.")
                return
        
        # Dealer's turn (must hit on 16 or less, stand on 17+)
        dealer_value = AdvancedLeveling.card_value(dealer_hand)
        while dealer_value < 17:
            dealer_hand.append(deck.pop())
            dealer_value = AdvancedLeveling.card_value(dealer_hand)
        
        # Determine winner
        if dealer_value > 21:
            winnings = amount
            EconomyConfig.adjust_coins(ctx.author.id, ctx.guild.id, winnings, earned=True)
            updated = EconomyConfig.get_user_data(ctx.author.id, ctx.guild.id)
            await ctx.send(
                f"🃏 **DEALER BUST! YOU WIN!**\n"
                f"Your hand: {' '.join(player_hand)} (**{player_value}**)\n"
                f"Dealer's hand: {' '.join(dealer_hand)} (**{dealer_value}**)\n"
                f"You won: **{winnings}** coins\n"
                f"Your balance: **{updated.get('coins', 0):,}** coins"
            )
        elif player_value > dealer_value:
            winnings = amount
            EconomyConfig.adjust_coins(ctx.author.id, ctx.guild.id, winnings, earned=True)
            updated = EconomyConfig.get_user_data(ctx.author.id, ctx.guild.id)
            await ctx.send(
                f"🃏 **YOU WIN!**\n"
                f"Your hand: {' '.join(player_hand)} (**{player_value}**)\n"
                f"Dealer's hand: {' '.join(dealer_hand)} (**{dealer_value}**)\n"
                f"You won: **{winnings}** coins\n"
                f"Your balance: **{updated.get('coins', 0):,}** coins"
            )
        elif player_value < dealer_value:
            EconomyConfig.adjust_coins(ctx.author.id, ctx.guild.id, -amount, spent=True)
            updated = EconomyConfig.get_user_data(ctx.author.id, ctx.guild.id)
            await ctx.send(
                f"🃏 **DEALER WINS!**\n"
                f"Your hand: {' '.join(player_hand)} (**{player_value}**)\n"
                f"Dealer's hand: {' '.join(dealer_hand)} (**{dealer_value}**)\n"
                f"You lost: **{amount}** coins\n"
                f"Your balance: **{updated.get('coins', 0):,}** coins"
            )
        else:  # Push
            await ctx.send(
                f"🃏 **PUSH!**\n"
                f"Your hand: {' '.join(player_hand)} (**{player_value}**)\n"
                f"Dealer's hand: {' '.join(dealer_hand)} (**{dealer_value}**)\n"
                f"Bet returned: **{amount}** coins\n"
                f"Your balance: **{user_data.get('coins', 0):,}** coins"
            )
    
    # -------------------- Rewards --------------------
    
    @commands.group(name="rewards", description="Manage level rewards.")
    @commands.has_guild_permissions(administrator=True)
    async def rewards(self, ctx):
        """Manage level rewards."""
        if ctx.invoked_subcommand is None:
            config = LevelingConfig.get_guild_config(ctx.guild.id)
            level_rewards = config.get("rewards", {})
            
            if not level_rewards:
                await ctx.send("No rewards set. Use `!rewards add <level> <coins> [role]` to add one.")
                return
            
            embed = disnake.Embed(title="🎁 Level Rewards", color=disnake.Color.gold())
            
            for level, reward in sorted(level_rewards.items(), key=lambda x: int(x[0])):
                coins = reward.get("coins", 0)
                role_id = reward.get("role")
                
                role = ctx.guild.get_role(int(role_id)) if role_id else None
                role_str = role.mention if role else "None"
                
                embed.add_field(
                    name=f"Level {level}",
                    value=f"💰 {coins} coins | 🎭 {role_str}",
                    inline=True
                )
            
            await ctx.send(embed=embed)
    
    @rewards.command(name="add")
    async def rewards_add(self, ctx, level:
        int, coins: int, role: disnake.Role = None):
        """Add a level reward."""
        config = LevelingConfig.get_guild_config(ctx.guild.id)
        rewards = config.setdefault("rewards", {})
        
        reward = {"coins": coins}
        if role:
            reward["role"] = str(role.id)
        
        rewards[str(level)] = reward
        LevelingConfig.update_guild_config(ctx.guild.id, {"rewards": rewards})
        
        await ctx.send(f"✅ Added reward for level **{level}**: **{coins}** coins" + 
                      (f" + {role.mention}" if role else ""))
    
    @rewards.command(name="remove")
    async def rewards_remove(self, ctx, level:
        int):
        """Remove a level reward."""
        config = LevelingConfig.get_guild_config(ctx.guild.id)
        rewards = config.get("rewards", {})
        
        if str(level) in rewards:
            del rewards[str(level)]
            LevelingConfig.update_guild_config(ctx.guild.id, {"rewards": rewards})
            await ctx.send(f"✅ Removed reward for level **{level}**!", delete_after=10)
        else:
            await ctx.send(f"No reward set for level **{level}**.")
    
    @commands.command(name="claim", description="Claim available level rewards.")
    async def claim(self, ctx):
        """Claim available level rewards."""
        user_data = get_user_data(ctx.author.id, ctx.guild.id)
        current_level = user_data.get("level", 0)
        claimed = user_data.get("claimed_rewards", [])
        
        config = LevelingConfig.get_guild_config(ctx.guild.id)
        rewards = config.get("rewards", {})
        
        available = []
        for level, reward in rewards.items():
            level_int = int(level)
            if level_int <= current_level and level_int not in claimed:
                available.append((level_int, reward))
        
        if not available:
            await ctx.send("🎁 No rewards available to claim!")
            return
        
        total_coins = 0
        claimed_levels = []
        
        for level, reward in available:
            coins = reward.get("coins", 0)
            total_coins += coins
            claimed_levels.append(level)
            
            # Give role if reward has role
            role_id = reward.get("role")
            if role_id:
                role = ctx.guild.get_role(int(role_id))
                if role:
                    try:
                        await ctx.author.add_roles(role, reason=f"Level {level} reward")
                    except:
                        pass
        
        # Give coins
        if total_coins > 0:
            EconomyConfig.adjust_coins(ctx.author.id, ctx.guild.id, total_coins, earned=True)
        
        # Mark as claimed
        user_data["claimed_reclaims"] = claimed_levels  # Note: typo in var name kept for compatibility
        data = load_leveling_data()
        data["guilds"][str(ctx.guild.id)][str(ctx.author.id)]["claimed_rewards"] = claimed + claimed_levels
        save_leveling_data(data)
        
        await ctx.send(f"🎁 Claimed rewards for levels **{', '.join(map(str, claimed_levels))}**!\n"
                      f"Received: **{total_coins}** coins!")
    
    # -------------------- Profile Command --------------------
    
    @commands.command(name="profile", description="View your profile with XP and economy stats.")
    async def profile(self, ctx, member:
        disnake.Member = None):
        """View user profile."""
        member = member or ctx.author
        
        # Get leveling data
        user_data = get_user_data(member.id, ctx.guild.id)
        xp = user_data.get("xp", 0)
        level, current_xp, next_xp = xp_progress(xp)
        
        # Get economy data
        econ_data = EconomyConfig.get_user_data(member.id, ctx.guild.id)
        
        embed = disnake.Embed(
            title=f"👤 {member.name}'s Profile",
            color=member.color,
            timestamp=datetime.utcnow()
        )
        embed.set_thumbnail(url=member.display_avatar.url)
        
        # Level section
        embed.add_field(
            name="📊 Level",
            value=f"**{level}** ({xp:,} XP)",
            inline=True
        )
        embed.add_field(
            name="💬 Messages",
            value=f"**{user_data.get('messages', 0):,}**",
            inline=True
        )
        
        # Economy section
        embed.add_field(
            name="💰 Coins",
            value=f"**{econ_data.get('coins', 0):,}**",
            inline=True
        )
        embed.add_field(
            name="📈 Total Earned",
            value=f"**{econ_data.get('total_earned', 0):,}**",
            inline=True
        )
        
        # Progress to next level
        progress = (current_xp / next_xp) * 100 if next_xp > 0 else 100
        bar_length = 15
        filled = int(bar_length * progress / 100)
        bar = "█" * filled + "░" * (bar_length - filled)
        
        embed.add_field(
            name=f"⭐ Progress to Level {level+1}",
            value=f"`{bar}` {progress:.1f}%\n{next_xp - current_xp:,} XP needed",
            inline=False
        )
        
        await ctx.send(embed=embed)
    
    # -------------------- Multipliers --------------------
    
    @commands.group(name="multiplier", description="Manage XP multipliers.")
    @commands.has_guild_permissions(administrator=True)
    async def multiplier(self, ctx):
        """Manage XP multipliers."""
        if ctx.invoked_subcommand is None:
            config = LevelingConfig.get_guild_config(ctx.guild.id)
            multipliers = config.get("multipliers", {})
            
            if not multipliers:
                await ctx.send("No multipliers set!")
                return
            
            embed = disnake.Embed(title="✨ XP Multipliers", color=disnake.Color.blurple())
            
            for target, mult in multipliers.items():
                # Try to find if it's a role or channel
                role = ctx.guild.get_role(int(target))
                if role:
                    embed.add_field(name="Role", value=f"{role.mention}: **{mult}x**", inline=True)
                else:
                    channel = ctx.guild.get_channel(int(target))
                    if channel:
                        embed.add_field(name="Channel", value=f"{channel.mention}: **{mult}x**", inline=True)
            
            await ctx.send(embed=embed)
    
    @multiplier.command(name="role")
    async def multiplier_role(self, ctx, role:
        disnake.Role, multiplier: float):
        """Set XP multiplier for a role."""
        if multiplier < 0.1:
            multiplier = 0.1
        
        config = LevelingConfig.get_guild_config(ctx.guild.id)
        multipliers = config.setdefault("multipliers", {})
        multipliers[str(role.id)] = multiplier
        
        LevelingConfig.update_guild_config(ctx.guild.id, {"multipliers": multipliers})
        
        await ctx.send(f"✅ XP multiplier for {role.mention} set to **{multiplier}x**!", delete_after=10)
    
    @multiplier.command(name="channel")
    async def multiplier_channel(self, ctx, channel:
        disnake.TextChannel, multiplier: float):
        """Set XP multiplier for a channel."""
        if multiplier < 0.1:
            multiplier = 0.1
        
        config = LevelingConfig.get_guild_config(ctx.guild.id)
        multipliers = config.setdefault("multipliers", {})
        multipliers[str(channel.id)] = multiplier
        
        LevelingConfig.update_guild_config(ctx.guild.id, {"multipliers": multipliers})
        
        await ctx.send(f"✅ XP multiplier for {channel.mention} set to **{multiplier}x**!", delete_after=10)
    
    @multiplier.command(name="remove")
    async def multiplier_remove(self, ctx, target_id:
        int):
        """Remove a multiplier."""
        config = LevelingConfig.get_guild_config(ctx.guild.id)
        multipliers = config.get("multipliers", {})
        
        if str(target_id) in multipliers:
            del multipliers[str(target_id)]
            LevelingConfig.update_guild_config(ctx.guild.id, {"multipliers": multipliers})
            await ctx.send(f"✅ Removed multiplier!", delete_after=10)
        else:
            await ctx.send("Multiplier not found.")


def setup(bot: commands.Bot):
    bot.add_cog(AdvancedLeveling(bot))

# Alias for backwards compatibility with existing imports
EconomyLeveling = AdvancedLeveling
EconomyDashboardView = None  # Not used in this version
