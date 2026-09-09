# SubBotManager.py
"""
Modern Sub-Bot Manager with comprehensive bot orchestration.

Manage multiple bot instances from a single interface with task-based
specialization, profile customization, and encrypted token storage.
"""

import disnake
from utils.disnake_modal import DiscordStyleModal
from disnake.ext import commands
from utils.permissions import is_bot_owner


from disnake import ui


from typing import Optional, Dict, List
import json
import os
import asyncio
from cryptography.fernet import Fernet
from datetime import datetime

# --------------------------------------------------------------------------- #
#  Configuration & Constants                                                  #
# --------------------------------------------------------------------------- #
SUBBOTS_CONFIG_FILE = "Servers/subbots_config.json"
SUBBOTS_KEY_FILE = "Servers/subbots.key"

TASK_AVATARS = {
    "music": "https://i.ibb.co/93ZtWDQ4/content.png",
    "moderation": "https://i.ibb.co/hQZjjy3/content.png",
    "voicemaster": "https://i.ibb.co/1tX5fDt8/content.png",
    "ai": "https://i.ibb.co/vxBFBRbv/content.png",
    "utility": "https://i.ibb.co/3yKNJ0gG/content.png",
    "fun": "https://i.ibb.co/tjqM9G4/content.png",
    "admin": "https://i.ibb.co/VY1Q9C1F/content.png",
}
TASK_BANNERS = {
    "music": "https://i.ibb.co/wZdBHf2Y/banner-for-music.png",
    "moderation": "https://i.ibb.co/N2czdGgc/create-a-full-width2.png",
    "voicemaster": "https://i.ibb.co/6JRCdCFJ/create-a-full-width3.png",
    "ai": "https://i.ibb.co/kgPF6btM/add-a-small-footer-l.png",
    "utility": "https://i.ibb.co/kgkV3PqM/create-a-completelya.png",
    "fun": "https://i.ibb.co/kgkV3PqM/create-a-completelya.png",
    "admin": "https://i.ibb.co/your-admin-banner.png",
}
TASK_AVATAR_FILES = {
    "music": "assets/avatars/music_bot.png",
    "moderation": "assets/avatars/mod_bot.png",
    "voicemaster": "assets/avatars/voice_bot.png",
    "ai": "assets/avatars/ai_bot.png",
    "utility": "assets/avatars/utility_bot.png",
    "fun": "assets/avatars/fun_bot.png",
    "admin": "assets/avatars/admin_bot.png",
}

TASK_BANNER_FILES = {
    "music": "assets/banners/music_bot.png",
    "moderation": "assets/banners/mod_bot.png",
    "voicemaster": "assets/banners/voice_bot.png",
    "ai": "assets/banners/ai_bot.png",
    "utility": "assets/banners/utility_bot.png",
    "fun": "assets/banners/fun_bot.png",
    "admin": "assets/banners/admin_bot.png",
}


# --------------------------------------------------------------------------- #
#  Encryption Utilities                                                       #
# --------------------------------------------------------------------------- #
def get_or_create_key() -> bytes:
    """Create or load the Fernet encryption key for token storage."""
    if os.path.exists(SUBBOTS_KEY_FILE):
        with open(SUBBOTS_KEY_FILE, "rb") as fp:
            return fp.read()
    
    key = Fernet.generate_key()
    os.makedirs(os.path.dirname(SUBBOTS_KEY_FILE), exist_ok=True)
    with open(SUBBOTS_KEY_FILE, "wb") as fp:
        fp.write(key)
    
    print(f"[OK] Created new encryption key: {SUBBOTS_KEY_FILE}")
    return key


def encrypt_token(token: str, key: bytes) -> str:
    """Encrypt a bot token for secure storage."""
    return Fernet(key).encrypt(token.encode()).decode()


def decrypt_token(enc: str, key: bytes) -> str:
    """Decrypt a stored bot token."""
    return Fernet(key).decrypt(enc.encode()).decode()


def load_json(filepath: str, default=None) -> dict:
    """Load JSON data from file with error handling."""
    if default is None:
        default = {}
    
    try:
        if os.path.exists(filepath):
            with open(filepath, "r", encoding="utf-8") as f:
                return json.load(f)
    except Exception as exc:
        print(f"[SubBotManager] Error loading {filepath}: {exc}")
    
    return default


def save_json(filepath: str, data: dict) -> bool:
    """Save JSON data to file with error handling."""
    try:
        os.makedirs(os.path.dirname(filepath), exist_ok=True)
        with open(filepath, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        return True
    except Exception as exc:
        print(f"[SubBotManager] Error saving {filepath}: {exc}")
        return False


# --------------------------------------------------------------------------- #
#  SubBot Data Container                                                      #
# --------------------------------------------------------------------------- #
class SubBot:
    """Container for a sub-bot instance with status tracking."""

    def __init__(self, name: str, token: str, bot_instance: commands.Bot = None):
        self.name = name
        self.token = token
        self.bot = bot_instance
        self.status = "offline"
        self.latency = 0.0
        self.assigned_tasks: List[str] = []
        self.profile_configured = False

    def to_dict(self, encryption_key: bytes) -> dict:
        """Serialize to JSON-compatible dict with encrypted token."""
        return {
            "name": self.name,
            "token": encrypt_token(self.token, encryption_key),
            "assigned_tasks": self.assigned_tasks,
            "profile_configured": self.profile_configured,
        }

    @classmethod
    def from_dict(cls, data: dict, encryption_key: bytes) -> "SubBot":
        """Deserialize from JSON dict with encrypted token."""
        sub = cls(
            name=data["name"],
            token=decrypt_token(data["token"], encryption_key)
        )
        sub.assigned_tasks = data.get("assigned_tasks", [])
        sub.profile_configured = data.get("profile_configured", False)
        return sub


# --------------------------------------------------------------------------- #
#  Modal Forms                                                                #
# --------------------------------------------------------------------------- #
class AddSubBotModal(DiscordStyleModal, title="➕ Add New Sub-Bot"):
    """Modal for adding a new sub-bot instance."""
    
    name_input = ui.TextInput(
        label="Sub-Bot Name",
        placeholder="e.g. MusicBot, ModBot, etc.",
        required=True,
        max_length=32,
        style=disnake.TextInputStyle.short,
    )
    
    token_input = ui.TextInput(
        label="Bot Token",
        placeholder="Paste your bot token here (will be encrypted)",
        style=disnake.TextInputStyle.paragraph,
        required=True,
        max_length=200,
    )

    def __init__(self, cog: "SubBotManager"):
        super().__init__()
        self.cog = cog

    async def on_submit(self, interaction:
        disnake.Interaction):
        """Handle sub-bot creation."""
        await interaction.response.defer(ephemeral=True)
        await self.cog._add_subbot_logic(
            interaction,
            self.name_input.value,
            self.token_input.value
        )


class RemoveSubBotModal(DiscordStyleModal, title="➖ Remove Sub-Bot"):
    """Modal for removing an existing sub-bot."""
    
    name_input = ui.TextInput(
        label="Sub-Bot Name",
        placeholder="Exact name of bot to remove",
        required=True,
        max_length=32,
        style=disnake.TextInputStyle.short,
    )

    def __init__(self, cog: "SubBotManager"):
        super().__init__()
        self.cog = cog

    async def on_submit(self, interaction:
        disnake.Interaction):
        """Handle sub-bot removal."""
        await interaction.response.defer(ephemeral=True)
        await self.cog._remove_subbot_logic(interaction, self.name_input.value)


class RestartSubBotModal(DiscordStyleModal, title="🔄 Restart Sub-Bot"):
    """Modal for restarting a sub-bot instance."""
    
    name_input = ui.TextInput(
        label="Sub-Bot Name",
        placeholder="Name of bot to restart",
        required=True,
        max_length=32,
        style=disnake.TextInputStyle.short,
    )

    def __init__(self, cog: "SubBotManager"):
        super().__init__()
        self.cog = cog

    async def on_submit(self, interaction:
        disnake.Interaction):
        """Handle sub-bot restart."""
        await interaction.response.defer(ephemeral=True)
        await self.cog._restart_subbot_logic(interaction, self.name_input.value)


class AssignTasksModal(DiscordStyleModal, title="🛠️ Assign Bot Tasks"):
    """Modal for assigning tasks to a sub-bot."""
    
    name_input = ui.TextInput(
        label="Sub-Bot Name",
        placeholder="e.g. MusicBot",
        required=True,
        max_length=32,
        style=disnake.TextInputStyle.short,
    )
    
    tasks_input = ui.TextInput(
        label="Tasks (comma-separated or 'all')",
        placeholder="music, moderation, voicemaster, ai, utility, fun, admin",
        required=True,
        max_length=200,
        style=disnake.TextInputStyle.paragraph,
    )

    def __init__(self, cog: "SubBotManager"):
        super().__init__()
        self.cog = cog

    async def on_submit(self, interaction:
        disnake.Interaction):
        """Handle task assignment."""
        await interaction.response.defer(ephemeral=True)
        await self.cog._assign_tasks_logic(
            interaction,
            self.name_input.value,
            self.tasks_input.value
        )


class AddOneSubBotHereModal(DiscordStyleModal, title="➕ Add Specific Bot Here"):
    """Modal for adding a specific sub-bot to current server."""
    
    name_input = ui.TextInput(
        label="Sub-Bot Name",
        placeholder="Exact name of sub-bot",
        required=True,
        max_length=32,
        style=disnake.TextInputStyle.short,
    )

    def __init__(self, cog: "SubBotManager"):
        super().__init__()
        self.cog = cog

    async def on_submit(self, interaction:
        disnake.Interaction):
        """Generate invite link for specific sub-bot."""
        await interaction.response.defer(ephemeral=True)
        await self.cog._add_one_subbot_here_logic(interaction, self.name_input.value)


class ViewIntentsModal(DiscordStyleModal, title="🧭 View Bot Intents"):
    """Modal for viewing a sub-bot's disnake intents."""
    
    name_input = ui.TextInput(
        label="Sub-Bot Name",
        placeholder="Exact name",
        required=True,
        max_length=32,
        style=disnake.TextInputStyle.short,
    )

    def __init__(self, cog: "SubBotManager"):
        super().__init__()
        self.cog = cog

    async def on_submit(self, interaction:
        disnake.Interaction):
        """Display intent information."""
        await interaction.response.defer(ephemeral=True)
        await self.cog._view_intents_logic(interaction, self.name_input.value)


class RestartSubBotModal(DiscordStyleModal, title="Restart Sub‑Bot"):
    name_input = disnake.ui.TextInput(
        label="Sub‑Bot Name",
        placeholder="Name of the bot to restart",
        required=True,
        max_length=32,
    )

    def __init__(self, cog: "SubBotManager"):
        super().__init__()
        self.cog = cog

    async def on_submit(self, interaction:
        disnake.Interaction):
        await interaction.response.defer(ephemeral=True)
        await self.cog._restart_subbot_logic(interaction, self.name_input.value)


class AssignTasksModal(DiscordStyleModal, title="Assign Tasks to Sub‑Bot"):
    name_input = disnake.ui.TextInput(
        label="Sub‑Bot Name",
        placeholder="e.g. Music1",
        required=True,
        max_length=32,
    )
    tasks_input = disnake.ui.TextInput(
        label='Tasks (comma-separated or "all")',
        placeholder="music,moderation",
        required=True,
        max_length=200,
    )

    def __init__(self, cog: "SubBotManager"):
        super().__init__()
        self.cog = cog

    async def on_submit(self, interaction:
        disnake.Interaction):
        await interaction.response.defer(ephemeral=True)
        await self.cog._assign_tasks_logic(
            interaction, self.name_input.value, self.tasks_input.value
        )


class AddOneSubBotHereModal(DiscordStyleModal, title="Add Specific Sub‑Bot to This Server"):
    name_input = disnake.ui.TextInput(
        label="Sub‑Bot Name",
        placeholder="Exact name of the sub‑bot",
        required=True,
        max_length=32,
    )

    def __init__(self, cog: "SubBotManager"):
        super().__init__()
        self.cog = cog

    async def on_submit(self, interaction:
        disnake.Interaction):
        await interaction.response.defer(ephemeral=True)
        await self.cog._add_one_subbot_here_logic(interaction, self.name_input.value)


class ViewIntentsModal(DiscordStyleModal, title="View Sub‑Bot Intents"):
    name_input = disnake.ui.TextInput(
        label="Sub‑Bot Name",
        placeholder="Exact name",
        required=True,
        max_length=32,
    )

    def __init__(self, cog: "SubBotManager"):
        super().__init__()
        self.cog = cog

    async def on_submit(self, interaction:
        disnake.Interaction):
        await interaction.response.defer(ephemeral=True)
        await self.cog._view_intents_logic(interaction, self.name_input.value)


# --------------------------------------------------------------------------- #
#  Main Control Panel View                                                    #
# --------------------------------------------------------------------------- #
class SubBotRootView(ui.View):
    """Main sub-bot management interface with all control buttons."""

    def __init__(self, cog: "SubBotManager"):
        super().__init__(timeout=300)
        self.cog = cog

    async def interaction_check(self, interaction:
        disnake.Interaction) -> bool:
        """Restrict panel to server owner only."""
        if interaction.user.id != interaction.guild.owner_id and not is_bot_owner(interaction.user):
            await interaction.response.send_message(
                "❌ Only the server owner can use the Sub-Bot Manager.",
                ephemeral=True,
            )
            return False
        return True

    def create_embed(self) -> disnake.Embed:
        """Create the main panel embed with statistics."""
        total = len(self.cog.subbots)
        online = sum(1 for sb in self.cog.subbots.values() if sb.status == "online")
        offline = total - online
        
        # Calculate total latency average
        online_bots = [sb for sb in self.cog.subbots.values() if sb.status == "online"]
        avg_latency = sum(sb.latency for sb in online_bots) / len(online_bots) if online_bots else 0
        
        embed = disnake.Embed(
            title="🤖 Sub-Bot Management Center",
            description=(
                "**Manage all your bot instances from here**\n"
                "Task-based specialization • Encrypted storage • Profile customization\n"
            ),
            color=disnake.Color.blurple(),
            timestamp=datetime.utcnow(),
        )
        
        embed.add_field(
            name="📊 Statistics",
            value=(
                f"**Total Bots:** {total}\n"
                f"**Online:** 🟢 {online}\n"
                f"**Offline:** 🔴 {offline}\n"
                f"**Avg Latency:** {avg_latency:.0f}ms"
            ),
            inline=False
        )
        
        if total > 0:
            embed.set_footer(text="Use the buttons below to manage your sub-bots")
        else:
            embed.set_footer(text="Click 'Add Sub-Bot' to get started!")
        
        return embed

    # Row 0: Core Management
    @ui.button(label="Add Sub-Bot", emoji="➕", style=disnake.ButtonStyle.green, row=0)
    async def add_subbot(self, button: ui.Button, interaction: disnake.Interaction):
        """Open modal to add new sub-bot."""
        await interaction.response.send_modal(AddSubBotModal(self.cog))

    @ui.button(label="Remove Sub-Bot", emoji="➖", style=disnake.ButtonStyle.danger, row=0)
    async def remove_subbot(self, button: ui.Button, interaction: disnake.Interaction):
        """Open modal to remove sub-bot."""
        await interaction.response.send_modal(RemoveSubBotModal(self.cog))

    @ui.button(label="List Bots", emoji="📋", style=disnake.ButtonStyle.primary, row=0)
    async def list_subbots(self, button: ui.Button, interaction: disnake.Interaction):
        """Show detailed list of all sub-bots."""
        embed = self.cog._generate_subbot_list_embed()
        await interaction.response.send_message(embed=embed, ephemeral=True)

    # Row 1: Bot Control
    @ui.button(label="Restart Bot", emoji="🔄", style=disnake.ButtonStyle.secondary, row=1)
    async def restart_subbot(self, button: ui.Button, interaction: disnake.Interaction):
        """Open modal to restart sub-bot."""
        await interaction.response.send_modal(RestartSubBotModal(self.cog))

    @ui.button(label="Assign Tasks", emoji="🛠️", style=disnake.ButtonStyle.secondary, row=1)
    async def assign_tasks(self, button: ui.Button, interaction: disnake.Interaction):
        """Open modal to assign tasks."""
        await interaction.response.send_modal(AssignTasksModal(self.cog))

    @ui.button(label="Start All", emoji="⚡", style=disnake.ButtonStyle.success, row=1)
    async def start_all(self, button: ui.Button, interaction: disnake.Interaction):
        """Start all offline sub-bots."""
        await interaction.response.defer(ephemeral=True)
        
        offline_bots = [
            (name, sb) for name, sb in self.cog.subbots.items()
            if sb.status != "online"
        ]
        
        if not offline_bots:
            await interaction.followup.send("✅ All sub-bots are already online!", ephemeral=True)
            return
        
        results = []
        for name, sb in offline_bots:
            success = await self.cog.start_subbot(sb)
            results.append(f"{'✅' if success else '❌'} {name}")
        
        embed = disnake.Embed(
            title="⚡ Start All Results",
            description="\n".join(results),
            color=disnake.Color.green(),
            timestamp=datetime.utcnow()
        )
        await interaction.followup.send(embed=embed, ephemeral=True)

    @ui.button(label="Stop All", emoji="🛑", style=disnake.ButtonStyle.danger, row=1)
    async def stop_all(self, button: ui.Button, interaction: disnake.Interaction):
        """Stop all running sub-bots."""
        await interaction.response.defer(ephemeral=True)
        
        online_bots = [sb for sb in self.cog.subbots.values() if sb.status == "online"]
        
        if not online_bots:
            await interaction.followup.send("⚠️ No sub-bots are currently online.", ephemeral=True)
            return
        
        for sb in online_bots:
            await self.cog.stop_subbot(sb)
        
        await interaction.followup.send(
            f"✅ Stopped {len(online_bots)} sub-bot(s).",
            ephemeral=True
        )

    # Row 2: Profile Management
    @ui.button(label="Rename All", emoji="🔁", style=disnake.ButtonStyle.secondary, row=2)
    async def rename_all(self, button: ui.Button, interaction: disnake.Interaction):
        """Rename all sub-bots to their configured names."""
        await interaction.response.defer(ephemeral=True)
        await self.cog._rename_all_subbots_logic(interaction)

    @ui.button(label="Sync Avatars", emoji="🖼️", style=disnake.ButtonStyle.primary, row=2)
    async def sync_avatar(self, button: ui.Button, interaction: disnake.Interaction):
        """Sync avatars to all sub-bots."""
        await interaction.response.defer(ephemeral=True)
        await self.cog._sync_avatar_logic(interaction)

    @ui.button(label="Sync Banners", emoji="🎨", style=disnake.ButtonStyle.primary, row=2)
    async def sync_banner(self, button: ui.Button, interaction: disnake.Interaction):
        """Sync banners to all sub-bots."""
        await interaction.response.defer(ephemeral=True)
        await self.cog._sync_banner_logic(interaction)

    # Row 3: Server Management
    @ui.button(label="Add All Here", emoji="➕", style=disnake.ButtonStyle.success, row=3)
    async def add_here(self, button: ui.Button, interaction: disnake.Interaction):
        """Generate invite links for all sub-bots."""
        await interaction.response.defer(ephemeral=True)
        await self.cog._add_subbots_here_logic(interaction)

    @ui.button(label="Add One Here", emoji="➕", style=disnake.ButtonStyle.success, row=3)
    async def add_one_here(self, button: ui.Button, interaction: disnake.Interaction):
        """Generate invite link for specific sub-bot."""
        await interaction.response.send_modal(AddOneSubBotHereModal(self.cog))

    @ui.button(label="Check Here", emoji="🔎", style=disnake.ButtonStyle.secondary, row=3)
    async def check_here(self, button: ui.Button, interaction: disnake.Interaction):
        """Check which sub-bots are in this server."""
        await interaction.response.defer(ephemeral=True)
        await self.cog._check_subbots_here_logic(interaction)

    # Row 4: Advanced
    @ui.button(label="View Intents", emoji="🧭", style=disnake.ButtonStyle.secondary, row=4)
    async def view_intents(self, button: ui.Button, interaction: disnake.Interaction):
        """View disnake intents for a sub-bot."""
        await interaction.response.send_modal(ViewIntentsModal(self.cog))
    
    @ui.button(label="Refresh", emoji="🔄", style=disnake.ButtonStyle.secondary, row=4)
    async def refresh(self, button: ui.Button, interaction: disnake.Interaction):
        """Refresh the panel display."""
        embed = self.create_embed()
        await interaction.response.edit_message(embed=embed, view=self)


# --------------------------------------------------------------
#  Main Cog – only one hybrid command ("/subbot") is exposed
# --------------------------------------------------------------
class SubBotManager(commands.Cog):
    """Manages multiple sub‑bot instances – UI‑first."""

    # --------------------------- Init & config ---------------------------
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.encryption_key = get_or_create_key()
        self.config = load_json(SUBBOTS_CONFIG_FILE, {"subbots": []})
        self.subbots: Dict[str, SubBot] = {}
        self.load_subbots()

    def save_config(self):
        data = {"subbots": [sb.to_dict(self.encryption_key) for sb in self.subbots.values()]}
        save_json(SUBBOTS_CONFIG_FILE, data)

    def load_subbots(self):
        for sb_data in self.config.get("subbots", []):
            try:
                sb = SubBot.from_dict(sb_data, self.encryption_key)
                self.subbots[sb.name] = sb
            except Exception as exc:
                print(f"[SubBotManager] Error loading sub-bot: {exc}")

    # --------------------------- Bot handling ---------------------------
    async def start_subbot(self, subbot:
        SubBot) -> bool:
        """Start a sub‑bot instance – unchanged from original implementation."""
        try:
            intents = self._get_intents_for_tasks(subbot.assigned_tasks)
            bot_instance = commands.Bot(
                command_prefix=commands.when_mentioned,
                intents=intents,
                help_command=None,
            )

            # Determine which cogs to load based on tasks
            task_to_cog_map = {
                "music": ["Music", "MusicPlayer"],
                "moderation": ["Moderation", "Mod"],
                "voicemaster": ["VCManager", "VoiceMaster"],
                "ai": ["AIChat", "AI"],
                "utility": ["Utility", "Utils"],
                "fun": ["Fun"],
                "admin": ["Admin"],
            }

            cogs_to_load = set()

            if not subbot.assigned_tasks or "all" in [t.lower() for t in subbot.assigned_tasks]:
                for cog_name in self.bot.cogs.keys():
                    if cog_name != "SubBotManager":
                        cogs_to_load.add(cog_name)
            else:
                for task in subbot.assigned_tasks:
                    if task.lower() in task_to_cog_map:
                        cogs_to_load.update(task_to_cog_map[task.lower()])

            cogs_to_load.add("BotServerManager")  # always load blacklist manager

            for cog_name, cog in self.bot.cogs.items():
                if cog_name in cogs_to_load:
                    try:
                        bot_instance.load_extension(cog.__module__)
                        print(f"  [OK] Loaded {cog_name} -> {subbot.name}")
                    except Exception as exc:
                        print(f"  [ERROR] Error loading {cog_name} -> {subbot.name}: {exc}")

            @bot_instance.event
            async def on_ready():
                subbot.status = "online"
                subbot.latency = bot_instance.latency * 1000
                print(f"[OK] Sub-bot {subbot.name} is online! ({bot_instance.user})")

                if not subbot.profile_configured or bot_instance.user.name != subbot.name:
                    await self.rename_subbot_user(bot_instance, subbot.name)
                    await self.set_subbot_profile(bot_instance, subbot.name, subbot.assigned_tasks)
                    subbot.profile_configured = True
                    self.save_config()
                else:
                    print(f"[INFO] Sub-bot {subbot.name} profile already configured")

                try:
                    await bot_instance._sync_application_commands()
                    print(f"  [OK] Synced slash commands for {subbot.name}")
                except Exception as exc:
                    print(f"  [WARN] Failed to sync commands for {subbot.name}: {exc}")

            @bot_instance.event
            async def on_disconnect():
                subbot.status = "offline"
                print(f"[WARN] Sub-bot {subbot.name} disconnected!")

            subbot.bot = bot_instance
            asyncio.create_task(bot_instance.start(subbot.token))
            await asyncio.sleep(2)
            return True
        except Exception as exc:
            print(f"Error starting sub-bot {subbot.name}: {exc}")
            subbot.status = "error"
            return False

    async def stop_subbot(self, subbot:
        SubBot) -> bool:
        try:
            if subbot.bot:
                await subbot.bot.close()
                subbot.status = "offline"
                subbot.bot = None
                return True
        except Exception as exc:
            print(f"Error stopping sub-bot {subbot.name}: {exc}")
        return False

    async def rename_subbot_user(self, bot_instance:
        commands.Bot, name: str):
        try:
            new_name = name[:32] if len(name) > 32 else name
            if bot_instance.user.name != new_name:
                await bot_instance.user.edit(username=new_name)
                print(f"[OK] Renamed sub-bot to {new_name}")
            else:
                print(f"[INFO] Sub-bot already named {new_name}")
        except disnake.HTTPException as exc:
            print(f"[WARN] Rename failed for {name}: {exc}")

    async def set_subbot_profile(self, bot_instance:
        commands.Bot, name: str, tasks: List[str] = None):
        """Set avatar & banner based on the bot's assigned tasks."""
        import aiohttp
        
        try:
            avatar_bytes = None
            banner_bytes = None
            avatar_src = "main bot"
            banner_src = "main bot"
    
            # Single‑task specific assets
            if tasks and len(tasks) == 1 and "all" not in [t.lower() for t in tasks]:
                task = tasks[0].lower()
                # Avatar
                if task in TASK_AVATAR_FILES and os.path.isfile(TASK_AVATAR_FILES[task]):
                    with open(TASK_AVATAR_FILES[task], "rb") as f:
                        avatar_bytes = f.read()
                    avatar_src = f"{task} avatar (local)"
                elif task in TASK_AVATARS:
                    async with aiohttp.ClientSession() as sess:
                        async with sess.get(TASK_AVATARS[task]) as resp:
                            if resp.status == 200:
                                avatar_bytes = await resp.read()
                                avatar_src = f"{task} avatar (URL)"
                # Banner
                if task in TASK_BANNER_FILES and os.path.isfile(TASK_BANNER_FILES[task]):
                    with open(TASK_BANNER_FILES[task], "rb") as f:
                        banner_bytes = f.read()
                    banner_src = f"{task} banner (local)"
                elif task in TASK_BANNERS:
                    async with aiohttp.ClientSession() as sess:
                        async with sess.get(TASK_BANNERS[task]) as resp:
                            if resp.status == 200:
                                banner_bytes = await resp.read()
                                banner_src = f"{task} banner (URL)"
    
            # Fallback to main bot assets
            if not avatar_bytes and self.bot.user.avatar:
                avatar_bytes = await self.bot.user.avatar.read()
                avatar_src = "main bot"
            if not banner_bytes and self.bot.user.banner:
                banner_bytes = await self.bot.user.banner.read()
                banner_src = "main bot"
    
            if avatar_bytes or banner_bytes:
                await bot_instance.user.edit(avatar=avatar_bytes, banner=banner_bytes)
                print(f"[OK] Updated profile for {name} - Avatar: {avatar_src}, Banner: {banner_src}")
        except disnake.HTTPException as exc:
            print(f"[WARN] Profile update failed for {name}: {exc}")

    # --------------------------- Intents helpers ---------------------------
    def _get_intents_for_tasks(self, assigned_tasks: List[str]) -> disnake.Intents:
        intents = disnake.Intents.default()
        intents.guilds = True
        intents.guild_messages = True
        intents.message_content = True

        if not assigned_tasks or "all" in [t.lower() for t in assigned_tasks]:
            return disnake.Intents.all()

        task_intent_map = {
            "music": {"voice_states": True},
            "moderation": {"members": True, "bans": True, "guild_messages": True, "message_content": True},
            "voicemaster": {"voice_states": True, "members": True},
            "ai": {"guild_messages": True, "message_content": True, "dm_messages": True},
            "utility": {"guild_messages": True, "message_content": True, "members": True},
            "fun": {"guild_messages": True, "message_content": True, "guild_reactions": True},
            "admin": {"members": True, "guilds": True, "guild_messages": True, "message_content": True},
        }

        for task in assigned_tasks:
            data = task_intent_map.get(task.lower())
            if data:
                for name, value in data.items():
                    setattr(intents, name, value)
        return intents

    def _format_intents(self, intents: disnake.Intents) -> str:
        enabled = []
        for name in [
            "guilds",
            "members",
            "bans",
            "emojis_and_stickers",
            "integrations",
            "webhooks",
            "invites",
            "voice_states",
            "presences",
            "guild_messages",
            "dm_messages",
            "guild_reactions",
            "dm_reactions",
            "guild_typing",
            "dm_typing",
            "message_content",
            "guild_scheduled_events",
            "auto_moderation_configuration",
            "auto_moderation_execution",
            "moderation",
        ]:
            if getattr(intents, name, False):
                enabled.append(name)
        return ", ".join(enabled) or "default"

    # --------------------------- Core management helpers ---------------------------
    async def _add_subbot_logic(self, interaction:
        disnake.Interaction, name: str, token: str):
        name = name.strip()
        token = token.strip()
        if name in self.subbots:
            await interaction.followup.send(f"❌ Sub‑bot **{name}** already exists!", ephemeral=True)
            return
        if len(token) < 50:
            await interaction.followup.send("❌ Token looks invalid!", ephemeral=True)
            return

        main_token = os.getenv("DISCORD_TOKEN", "").strip()
        if main_token and token == main_token:
            await interaction.followup.send(
                "❌ That token belongs to the main bot. Use a different bot account token.",
                ephemeral=True,
            )
            return

        if any(sb.token.strip() == token for sb in self.subbots.values()):
            await interaction.followup.send(
                "❌ That token is already registered for another sub‑bot.",
                ephemeral=True,
            )
            return

        subbot = SubBot(name=name, token=token)
        self.subbots[name] = subbot
        self.save_config()

        await interaction.followup.send(f"⏳ Starting sub‑bot **{name}** …", ephemeral=True)
        success = await self.start_subbot(subbot)
        if success:
            await interaction.followup.send(f"✅ Sub‑bot **{name}** started!", ephemeral=True)
        else:
            await interaction.followup.send(f"⚠️ Sub‑bot **{name}** added but failed to start.", ephemeral=True)

    async def _remove_subbot_logic(self, interaction:
        disnake.Interaction, name: str):
        name = name.strip()
        if name not in self.subbots:
            await interaction.followup.send(f"❌ No sub‑bot named **{name}**.", ephemeral=True)
            return
        sb = self.subbots[name]
        await self.stop_subbot(sb)
        del self.subbots[name]
        self.save_config()
        await interaction.followup.send(f"✅ Sub‑bot **{name}** removed.", ephemeral=True)

    async def _restart_subbot_logic(self, interaction:
        disnake.Interaction, name: str):
        name = name.strip()
        if name not in self.subbots:
            await interaction.followup.send(f"❌ No sub‑bot named **{name}**.", ephemeral=True)
            return
        sb = self.subbots[name]
        await self.stop_subbot(sb)
        await asyncio.sleep(1)
        success = await self.start_subbot(sb)
        if success:
            await interaction.followup.send(f"✅ Sub‑bot **{name}** restarted.", ephemeral=True)
        else:
            await interaction.followup.send(f"❌ Restart failed for **{name}**.", ephemeral=True)

    async def _assign_tasks_logic(self, interaction:
        disnake.Interaction, name: str, tasks: str):
        name = name.strip()
        if name not in self.subbots:
            await interaction.followup.send(f"❌ No sub‑bot **{name}**.", ephemeral=True)
            return
        sb = self.subbots[name]
        if tasks.lower() == "all":
            sb.assigned_tasks = []
        else:
            sb.assigned_tasks = [t.strip() for t in tasks.split(",")]
        sb.profile_configured = False
        self.save_config()
        task_list = ", ".join(sb.assigned_tasks) if sb.assigned_tasks else "All tasks"
        if sb.bot and sb.status == "online":
            await interaction.followup.send(
                f"✅ Tasks set to **{task_list}** – restarting…", ephemeral=True
            )
            await self.stop_subbot(sb)
            await asyncio.sleep(1)
            await self.start_subbot(sb)
            await interaction.followup.send(
                f"✅ Sub‑bot **{name}** restarted with tasks **{task_list}**.", ephemeral=True
            )
        else:
            await interaction.followup.send(
                f"✅ Tasks set to **{task_list}**. Start the bot to apply changes.", ephemeral=True
            )

    async def _rename_all_subbots_logic(self, interaction:
        disnake.Interaction):
        if not self.subbots:
            await interaction.followup.send("❌ No sub‑bots configured.", ephemeral=True)
            return
        results = []
        for name, sb in self.subbots.items():
            if sb.bot and sb.status == "online":
                try:
                    await self.rename_subbot_user(sb.bot, name)
                    results.append(f"✅ {name}")
                except Exception as exc:
                    results.append(f"❌ {name}: {exc}")
            else:
                results.append(f"⚠️ {name}: Not online")
        await interaction.followup.send(
            "🔧 Rename‑all results:\n" + "\n".join(results) + "\n\n⚠️ disnake limits name changes to 2 /hr per bot.",
            ephemeral=True,
        )

    async def _sync_avatar_logic(self, interaction:
        disnake.Interaction):
        if not self.subbots:
            await interaction.followup.send("❌ No sub‑bots configured.", ephemeral=True)
            return
        if not self.bot.user.avatar:
            await interaction.followup.send("❌ Main bot has no avatar to sync.", ephemeral=True)
            return
        results = []
        for name, sb in self.subbots.items():
            if sb.bot and sb.status == "online":
                try:
                    avatar_url = None
                    if len(sb.assigned_tasks) == 1:
                        task = sb.assigned_tasks[0].lower()
                        avatar_url = TASK_AVATARS.get(task) or TASK_AVATAR_FILES.get(task)
                    if not avatar_url:
                        avatar_url = self.bot.user.avatar.url
                    await sb.bot.user.edit(avatar=await self._get_avatar_bytes(avatar_url))
                    results.append(f"✅ {name}")
                except Exception as exc:
                    results.append(f"❌ {name}: {exc}")
            else:
                results.append(f"⚠️ {name}: Not online")
        await interaction.followup.send(
            "🖼️ Avatar sync results:\n" + "\n".join(results), ephemeral=True
        )

    async def _sync_banner_logic(self, interaction:
        disnake.Interaction):
        if not self.subbots:
            await interaction.followup.send("❌ No sub‑bots configured.", ephemeral=True)
            return
        if not self.bot.user.banner:
            await interaction.followup.send("❌ Main bot has no banner to sync.", ephemeral=True)
            return
        results = []
        for name, sb in self.subbots.items():
            if sb.bot and sb.status == "online":
                try:
                    banner_url = None
                    if len(sb.assigned_tasks) == 1:
                        task = sb.assigned_tasks[0].lower()
                        banner_url = TASK_BANNERS.get(task) or TASK_BANNER_FILES.get(task)
                    if not banner_url:
                        banner_url = self.bot.user.banner.url
                    await sb.bot.user.edit(banner=await self._get_banner_bytes(banner_url))
                    results.append(f"✅ {name}")
                except Exception as exc:
                    results.append(f"❌ {name}: {exc}")
            else:
                results.append(f"⚠️ {name}: Not online")
        await interaction.followup.send(
            "🖼️ Banner sync results:\n" + "\n".join(results), ephemeral=True
        )

    async def _add_subbots_here_logic(self, interaction:
        disnake.Interaction):
        if not self.subbots:
            await interaction.followup.send("❌ No sub‑bots configured.", ephemeral=True)
            return
        online = [(n, sb) for n, sb in self.subbots.items() if sb.bot and sb.status == "online"]
        if not online:
            await interaction.followup.send("❌ No sub‑bots are online.", ephemeral=True)
            return

        embed = disnake.Embed(
            title="➕ Add Sub‑Bots to This Server",
            description=f"Click a button to invite the **{len(online)}** sub‑bots to **{interaction.guild.name}**.",
            colour=disnake.Color.green(),
        )
        permissions = disnake.Permissions(administrator=True)
        for name, sb in online:
            bot_user = sb.bot.user
            tasks = ", ".join(sb.assigned_tasks) if sb.assigned_tasks else "All tasks"
            invite = disnake.utils.oauth_url(
                bot_user.id,
                permissions=permissions,
                scopes=["bot", "applications.commands"],
                guild=interaction.guild,
                disable_guild_select=True,
            )
            embed.add_field(
                name=f"🤖 {name}",
                value=f"**Bot:** {bot_user}\n**Tasks:** {tasks}\n[Add]({invite})",
                inline=False,
            )
        await interaction.followup.send(embed=embed, ephemeral=True)

    async def _add_one_subbot_here_logic(self, interaction:
        disnake.Interaction, name: str):
        name = name.strip()
        if name not in self.subbots:
            await interaction.followup.send(f"❌ No sub‑bot **{name}**.", ephemeral=True)
            return
        sb = self.subbots[name]
        if not sb.bot or sb.status != "online":
            await interaction.followup.send(
                f"❌ Sub‑bot **{name}** is not online. Use `/subbot restart {name}` first.", 
                ephemeral=True
            )
            return
        bot_user = sb.bot.user
        permissions = disnake.Permissions(administrator=True)
        invite = disnake.utils.oauth_url(
            bot_user.id,
            permissions=permissions,
            scopes=["bot", "applications.commands"],
            guild=interaction.guild,
            disable_guild_select=True,
        )
        embed = disnake.Embed(
            title=f"➕ Add **{name}** to {interaction.guild.name}",
            description="Click the button below to add the bot to this server.",
            colour=disnake.Color.green(),
        )
        view = disnake.ui.View()
        view.add_item(disnake.ui.Button(label="Add Bot", url=invite, style=disnake.ButtonStyle.link))
        await interaction.followup.send(embed=embed, view=view, ephemeral=True)

    async def _check_subbots_here_logic(self, interaction:
        disnake.Interaction):
        if not self.subbots:
            await interaction.followup.send("❌ No sub‑bots configured.", ephemeral=True)
            return
        embed = disnake.Embed(
            title=f"🔍 Sub‑Bots in {interaction.guild.name}",
            description="Checking which sub‑bots are already in this server…",
            colour=disnake.Color.blue(),
        )
        in_server = []
        not_in_server = []
        offline = []
        for name, sb in self.subbots.items():
            if not sb.bot or sb.status != "online":
                offline.append(name)
                continue
            if interaction.guild.get_member(sb.bot.user.id):
                tasks = ", ".join(sb.assigned_tasks) if sb.assigned_tasks else "All tasks"
                in_server.append(f"✅ **{name}** – {sb.bot.user.mention} ({tasks})")
            else:
                not_in_server.append(f"❌ **{name}** – {sb.bot.user}")
        if in_server:
            embed.add_field(name=f"✅ In Server ({len(in_server)})", value="\n".join(in_server), inline=False)
        if not_in_server:
            embed.add_field(
                name=f"❌ Not in Server ({len(not_in_server)})",
                value="\n".join(not_in_server) + "\n\n💡 Use **Add Here** to invite them!",
                inline=False,
            )
        if offline:
            embed.add_field(name=f"🔴 Offline ({len(offline)})", value=", ".join(offline), inline=False)
        await interaction.followup.send(embed=embed, ephemeral=True)

    async def _view_intents_logic(self, interaction:
        disnake.Interaction, name: str):
        name = name.strip()
        if name not in self.subbots:
            await interaction.followup.send(f"❌ No sub‑bot **{name}** found.", ephemeral=True)
            return
        sb = self.subbots[name]
        if not sb.bot or sb.status != "online":
            intents = self._get_intents_for_tasks(sb.assigned_tasks)
            tasks = ", ".join(sb.assigned_tasks) if sb.assigned_tasks else "All tasks"
            embed = disnake.Embed(
                title=f"🔧 Intents for **{name}** (offline)",
                description=f"**Assigned Tasks:** {tasks}\n**Would enable:**",
                colour=disnake.Color.orange(),
            )
            embed.add_field(name="Enabled Intents", value=self._format_intents(intents))
            await interaction.followup.send(embed=embed, ephemeral=True)
            return

        # Online – show real intents
        tasks = ", ".join(sb.assigned_tasks) if sb.assigned_tasks else "All tasks"
        embed = disnake.Embed(
            title=f"🔧 Intents for **{name}**",
            description=f"**Bot:** {sb.bot.user}\n**Tasks:** {tasks}",
            colour=disnake.Color.green(),
        )
        embed.add_field(name="Enabled Intents", value=self._format_intents(sb.bot.intents), inline=False)
        privileged = []
        if sb.bot.intents.members:
            privileged.append("members")
        if sb.bot.intents.presences:
            privileged.append("presences")
        if sb.bot.intents.message_content:
            privileged.append("message_content")
        if privileged:
            embed.add_field(name="⚠️ Privileged Intents", value=", ".join(privileged), inline=False)
            embed.set_footer(text="Enable privileged intents in the dev portal")
        await interaction.followup.send(embed=embed, ephemeral=True)

    # --------------------------------------------------------------
    #  Helper – fetch avatar/banner bytes (used by avatar/banner sync)
    # --------------------------------------------------------------
    async def _get_avatar_bytes(self, url:
        str) -> bytes:
        if url.startswith("http"):
            import aiohttp
            async with aiohttp.ClientSession() as sess:
                async with sess.get(url) as resp:
                    return await resp.read()
        with open(url, "rb") as f:
            return f.read()

    async def _get_banner_bytes(self, url:
        str) -> bytes:
        if url.startswith("http"):
            import aiohttp
            async with aiohttp.ClientSession() as sess:
                async with sess.get(url) as resp:
                    return await resp.read()
        with open(url, "rb") as f:
            return f.read()

    # --------------------------------------------------------------
    #  UI helper – generate a nice embed that lists all sub‑bots
    # --------------------------------------------------------------
    def _generate_subbot_list_embed(self) -> disnake.Embed:
        embed = disnake.Embed(
            title="🤖 Sub‑Bot Overview",
            description=f"Managed **{len(self.subbots)}** sub‑bots.",
            colour=disnake.Color.blurple(),
        )
        if not self.subbots:
            embed.add_field(name="ℹ️ No sub-bots", value='Use "Add Sub-Bot" to create one.', inline=False)
            return embed

        for name, sb in self.subbots.items():
            status_emoji = {"online": "🟢", "offline": "🔴", "error": "⚠️"}.get(sb.status, "⚪")
            bot_user = sb.bot.user if sb.bot else "Not started"
            latency = f"{sb.latency:.0f} ms" if sb.latency else "N/A"
            tasks = ", ".join(sb.assigned_tasks) if sb.assigned_tasks else "All tasks"
            embed.add_field(
                name=f"{status_emoji} {name}",
                value=(
                    f"**Bot:** {bot_user}\n"
                    f"**Status:** {sb.status}\n"
                    f"**Latency:** {latency}\n"
                    f"**Tasks:** {tasks}"
                ),
                inline=False,
            )
        return embed

    # --------------------------------------------------------------------------- #
    #  Command Interface                                                          #
    # --------------------------------------------------------------------------- #
    @commands.slash_command(
        name="subbot",
        description="Open the comprehensive sub-bot management panel"
    )
    async def subbot(self, ctx):
        """
        Launch the Sub-Bot Management Center.
        Only the server owner can use this command.
        """
        if ctx.author.id != ctx.guild.owner_id and not is_bot_owner(ctx.author):
            await ctx.send("❌ Only the server owner can use the Sub-Bot Manager.", ephemeral=True)
            return
        view = SubBotRootView(self)
        embed = view.create_embed()
        await ctx.send(embed=embed, view=view, ephemeral=True)


# --------------------------------------------------------------------------- #
#  Cog Setup                                                                  #
# --------------------------------------------------------------------------- #
def setup(bot: commands.Bot) -> None:
    """Load the SubBotManager cog."""
    bot.add_cog(SubBotManager(bot))
    print("[OK] SubBotManager loaded - Multi-bot orchestration system")
