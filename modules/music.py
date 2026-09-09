import asyncio
import aiohttp
import html
import json
import logging
import os
import re
import secrets
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlparse
import disnake as discord
from disnake.ext import commands
from utils.disnake_modal import DiscordStyleModal
import wavelink
import yt_dlp
from typing import Dict, List, Optional, Tuple


CONFIG_PATH = os.path.join(os.path.dirname(__file__), "config", "music_config.json")
AUDIO_FILTERS_PATH = os.path.join(os.path.dirname(__file__), "config", "audio_filters.json")
MUSIC_SESSION_STATE_PATH = Path(os.path.join(os.path.dirname(__file__), "config", "music_session_state.json"))
USER_LIBRARY_PATH = Path(os.path.join(os.path.dirname(__file__), "config", "music_user_libraries.json"))
USER_LIBRARY_CODES_PATH = Path(os.path.join(os.path.dirname(__file__), "config", "music_library_codes.json"))

YTDLP_JUNK_TITLE_KEYWORDS = (
    "instrumental",
    "karaoke",
    "cover",
    "nightcore",
    "sped up",
    "speed up",
    "slowed",
    "8d audio",
    "reverb",
    "backing track",
    "extended mix",
    "extended edit",
    "tutorial",
    "how to play",
    "reaction",
    "remix",
    "edit",
    "mashup",
    "bootleg",
    "vip mix",
    "tribute",
    "remake",
)

YTDLP_FIREFOX_PROFILE = "/opt/firefox-cookies/profile"
YTDLP_AUTH_OPTS = (
    {
        "cookiesfrombrowser": ("firefox", YTDLP_FIREFOX_PROFILE, None, None),
        "remote_components": ["ejs:github"],
    }
    if os.path.isdir(YTDLP_FIREFOX_PROFILE)
    else {}
)


def load_music_config() -> dict:
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as file:
            return json.load(file)
    except Exception:
        return {}


def load_audio_filters() -> dict:
    try:
        with open(AUDIO_FILTERS_PATH, "r", encoding="utf-8") as file:
            return json.load(file)
    except Exception:
        return {"None": {"filter": "", "lavalink": {}}}


logger = logging.getLogger("galix.music")


class LavalinkPlayer(wavelink.Player, discord.VoiceProtocol):
    """Wavelink player patched for Lavalink v4.2.2 voice payload requirements."""

    async def on_voice_state_update(self, data, /) -> None:
        channel_id = data["channel_id"]

        if not channel_id:
            await self._destroy()
            return

        self._connected = True
        self._voice_state["voice"]["session_id"] = data["session_id"]
        self._voice_state["voice"]["channel_id"] = str(channel_id)
        self.channel = self.client.get_channel(int(channel_id))

    async def _dispatch_voice_update(self) -> None:
        assert self.guild is not None
        data = self._voice_state["voice"]

        session_id = data.get("session_id")
        token = data.get("token")
        endpoint = data.get("endpoint")
        channel_id = data.get("channel_id")

        if not session_id or not token or not endpoint or not channel_id:
            return

        request = {
            "voice": {
                "sessionId": session_id,
                "token": token,
                "endpoint": endpoint,
                "channelId": str(channel_id),
            }
        }

        try:
            await self.node._update_player(self.guild.id, data=request)
        except wavelink.LavalinkException:
            await self.disconnect()
        else:
            self._connection_event.set()

        logger.debug("Player %s is dispatching VOICE_UPDATE with channelId.", self.guild.id)


class MusicControllerView(discord.ui.View):
    def __init__(self, cog: "Music", guild_id: int):
        super().__init__(timeout=None)
        self.cog = cog
        self.guild_id = guild_id
        self._sync_buttons()
        if cog.audio_filters:
            self.add_item(FilterSelect(cog, guild_id))

    def _sync_buttons(self) -> None:
        guild = self.cog.bot.get_guild(self.guild_id)
        player = self.cog._get_existing_player(guild) if guild else None
        queue = self.cog.get_queue(self.guild_id)
        has_active_track = bool(queue.current and player)

        self.toggle_pause.label = "Resume" if player and player.paused else "Pause"
        self.toggle_pause.emoji = "▶️" if player and player.paused else "⏸️"
        self.toggle_pause.style = discord.ButtonStyle.success if player and player.paused else discord.ButtonStyle.secondary

        loop_emojis = {"off": "🔁", "song": "🔂", "queue": "🔁"}
        loop_styles = {"off": discord.ButtonStyle.secondary, "song": discord.ButtonStyle.success, "queue": discord.ButtonStyle.success}
        loop_labels = {"off": "Orbit: Off", "song": "Orbit: Song", "queue": "Orbit: Queue"}
        self.toggle_loop.emoji = loop_emojis.get(queue.loop_mode, "🔁")
        self.toggle_loop.style = loop_styles.get(queue.loop_mode, discord.ButtonStyle.secondary)
        self.toggle_loop.label = loop_labels.get(queue.loop_mode, "Loop")

        self.toggle_pause.disabled = not has_active_track
        self.skip_track.disabled = not has_active_track
        self.prev_track.disabled = not bool(queue.history)
        self.seek_back.disabled = not has_active_track
        self.seek_forward.disabled = not has_active_track
        self.volume_down.disabled = not has_active_track
        self.volume_up.disabled = not has_active_track
        self.stop_playback.disabled = not has_active_track and not bool(queue.queue)
        self.show_queue.disabled = not bool(queue.current or queue.queue)
        self.play_song.disabled = False
        self.save_library.disabled = not has_active_track
        self.load_library.disabled = False

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not interaction.guild:
            await interaction.response.send_message("❌ This controller only works in a server.", ephemeral=True)
            return False

        custom_id = str(interaction.data.get("custom_id", "")) if isinstance(interaction.data, dict) else ""
        bypass_vc_check = custom_id in {"music:play_song", "music:save_library", "music:load_library"}

        player = self.cog._get_existing_player(interaction.guild)
        user_channel = getattr(getattr(interaction.user, "voice", None), "channel", None)
        player_channel = getattr(player, "channel", None)

        if bypass_vc_check:
            if custom_id == "music:play_song" and not user_channel:
                await interaction.response.send_message("❌ Join a voice channel first.", ephemeral=True)
                return False
            return True

        if not player or not player_channel:
            await interaction.response.send_message("❌ Nothing is playing right now.", ephemeral=True)
            return False

        if user_channel != player_channel:
            await interaction.response.send_message("❌ Join the same voice channel as the bot to use the controller.", ephemeral=True)
            return False

        return True

    @discord.ui.button(label="Pause", style=discord.ButtonStyle.secondary, emoji="⏸️", row=0, custom_id="music:toggle_pause")
    async def toggle_pause(self, button: discord.ui.Button, interaction: discord.Interaction):
        player = self.cog._get_existing_player(interaction.guild)
        if not player:
            return await interaction.response.send_message("❌ Nothing is playing right now.", ephemeral=True)

        await interaction.response.defer()
        await player.pause(not player.paused)
        await self.cog._refresh_controller(interaction.guild)

    @discord.ui.button(label="Backtrack", style=discord.ButtonStyle.primary, emoji="⏮️", row=0, custom_id="music:prev")
    async def prev_track(self, button: discord.ui.Button, interaction: discord.Interaction):
        player = self.cog._get_existing_player(interaction.guild)
        if not player:
            return await interaction.response.send_message("❌ Nothing is playing right now.", ephemeral=True)

        await interaction.response.defer()
        await self.cog._play_previous_track(player)
        await self.cog._refresh_controller(interaction.guild)

    @discord.ui.button(label="Next Orbit", style=discord.ButtonStyle.primary, emoji="⏭️", row=0, custom_id="music:skip")
    async def skip_track(self, button: discord.ui.Button, interaction: discord.Interaction):
        player = self.cog._get_existing_player(interaction.guild)
        if not player:
            return await interaction.response.send_message("❌ Nothing is playing right now.", ephemeral=True)

        await interaction.response.defer()
        await self.cog._skip_current_track(player)
        await self.cog._refresh_controller(interaction.guild)

    @discord.ui.button(label="Dock", style=discord.ButtonStyle.danger, emoji="⏹️", row=0, custom_id="music:stop")
    async def stop_playback(self, button: discord.ui.Button, interaction: discord.Interaction):
        player = self.cog._get_existing_player(interaction.guild)
        queue = self.cog.get_queue(interaction.guild.id)
        queue.clear()

        await interaction.response.defer()
        if player:
            await player.stop()
            await player.disconnect()

        await self.cog._refresh_controller(interaction.guild)

    @discord.ui.button(label="Manifest", style=discord.ButtonStyle.secondary, emoji="🛰️", row=0, custom_id="music:queue")
    async def show_queue(self, button: discord.ui.Button, interaction: discord.Interaction):
        embed = self.cog._build_queue_embed(interaction.guild.id)
        if not embed:
            return await interaction.response.send_message("📭 Queue is empty.", ephemeral=True)

        await interaction.response.send_message(embed=embed, ephemeral=True)

    @discord.ui.button(label="Orbit: Off", style=discord.ButtonStyle.secondary, emoji="🔁", row=1, custom_id="music:loop")
    async def toggle_loop(self, button: discord.ui.Button, interaction: discord.Interaction):
        queue = self.cog.get_queue(interaction.guild.id)
        modes = ["off", "song", "queue"]
        next_mode = modes[(modes.index(queue.loop_mode) + 1) % len(modes)]
        queue.loop_mode = next_mode
        await interaction.response.defer()
        await self.cog._refresh_controller(interaction.guild)

    @discord.ui.button(label="Rewind 10s", style=discord.ButtonStyle.secondary, emoji="⏪", row=1, custom_id="music:seek_back")
    async def seek_back(self, button: discord.ui.Button, interaction: discord.Interaction):
        player = self.cog._get_existing_player(interaction.guild)
        if not player:
            return await interaction.response.send_message("❌ Nothing is playing right now.", ephemeral=True)

        await interaction.response.defer()
        await self.cog._seek_player(player, -10_000)
        await self.cog._refresh_controller(interaction.guild)

    @discord.ui.button(label="Forward 10s", style=discord.ButtonStyle.secondary, emoji="⏩", row=1, custom_id="music:seek_forward")
    async def seek_forward(self, button: discord.ui.Button, interaction: discord.Interaction):
        player = self.cog._get_existing_player(interaction.guild)
        if not player:
            return await interaction.response.send_message("❌ Nothing is playing right now.", ephemeral=True)

        await interaction.response.defer()
        await self.cog._seek_player(player, 10_000)
        await self.cog._refresh_controller(interaction.guild)

    @discord.ui.button(label="Vol -", style=discord.ButtonStyle.secondary, emoji="🔉", row=1, custom_id="music:volume_down")
    async def volume_down(self, button: discord.ui.Button, interaction: discord.Interaction):
        player = self.cog._get_existing_player(interaction.guild)
        if not player:
            return await interaction.response.send_message("❌ Nothing is playing right now.", ephemeral=True)

        await interaction.response.defer()
        await self.cog._change_volume(player, -10)
        await self.cog._refresh_controller(interaction.guild)

    @discord.ui.button(label="Vol +", style=discord.ButtonStyle.secondary, emoji="🔊", row=1, custom_id="music:volume_up")
    async def volume_up(self, button: discord.ui.Button, interaction: discord.Interaction):
        player = self.cog._get_existing_player(interaction.guild)
        if not player:
            return await interaction.response.send_message("❌ Nothing is playing right now.", ephemeral=True)

        await interaction.response.defer()
        await self.cog._change_volume(player, 10)
        await self.cog._refresh_controller(interaction.guild)

    @discord.ui.button(label="Launch Song", style=discord.ButtonStyle.success, emoji="🚀", row=2, custom_id="music:play_song")
    async def play_song(self, button: discord.ui.Button, interaction: discord.Interaction):
        await interaction.response.send_modal(PlaySongModal(self.cog))

    @discord.ui.button(label="Save", style=discord.ButtonStyle.secondary, emoji="⭐", row=2, custom_id="music:save_library")
    async def save_library(self, button: discord.ui.Button, interaction: discord.Interaction):
        queue = self.cog.get_queue(interaction.guild.id)
        current = queue.current
        default_name = current.title[:80] if current else ""
        await interaction.response.send_modal(SaveToLibraryModal(self.cog, default_name))

    @discord.ui.button(label="Library", style=discord.ButtonStyle.secondary, emoji="📚", row=2, custom_id="music:load_library")
    async def load_library(self, button: discord.ui.Button, interaction: discord.Interaction):
        entries = await self.cog._list_user_library_entries(interaction.user.id)
        if not entries:
            await interaction.response.send_message("📭 Your library is empty. Save songs with the ⭐ button.", ephemeral=True)
            return
        view = discord.ui.View(timeout=60)
        view.add_item(LibraryLoadSelect(self.cog, entries))
        await interaction.response.send_message("🎼 Select a track from your library:", view=view, ephemeral=True)


class SaveToLibraryModal(DiscordStyleModal, title="Save to Library"):
    name = discord.ui.TextInput(
        label="Save as",
        placeholder="Enter a name for this track",
        required=True,
        max_length=80,
    )

    def __init__(self, cog: "Music", default_name: str = ""):
        super().__init__()
        self.cog = cog
        if default_name:
            self.name.default = default_name

    async def on_submit(self, interaction: discord.Interaction) -> None:
        queue = self.cog.get_queue(interaction.guild.id)
        current = queue.current
        if not current:
            await interaction.response.send_message("❌ Nothing is playing to save.", ephemeral=True)
            return
        query = self.cog._make_library_query_from_song(current)
        if not query:
            await interaction.response.send_message("❌ Couldn't get a query for this track.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        success, message = await self.cog._save_user_library_entry(
            interaction.user.id, self.submitted_value(interaction, "name"), query, song=current
        )
        await interaction.followup.send(message, ephemeral=True)


class LibraryLoadSelect(discord.ui.Select):
    def __init__(self, cog: "Music", entries: list):
        self.cog = cog
        options = [
            discord.SelectOption(
                label=entry.get("name", "Unknown")[:100],
                value=entry.get("name", "")[:100],
            )
            for entry in entries[:25]
        ]
        super().__init__(
            placeholder="🎼 Pick a saved track...",
            options=options,
            custom_id="music:library_load_select",
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        name = self.values[0]
        if not interaction.user.voice or not interaction.user.voice.channel:
            await interaction.response.send_message("❌ Join a voice channel first.", ephemeral=True)
            return
        entry = await self.cog._get_user_library_entry(interaction.user.id, name)
        if not entry:
            await interaction.response.send_message(f"❌ Could not find **{name}** in your library.", ephemeral=True)
            return
        query = str(entry.get("query") or "").strip()
        if not query:
            await interaction.response.send_message("❌ That saved item has no query.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        songs, now_song, error, metadata = await self.cog._queue_query(interaction.user, query)
        if error:
            await interaction.followup.send(error, ephemeral=True)
            return
        await self.cog._refresh_controller(interaction.guild, interaction.channel)
        await interaction.followup.send(f"✅ Queued **{entry.get('name', name)}** from your library.", ephemeral=True)


class PlaySongModal(DiscordStyleModal, title="Play a Song"):
    query = discord.ui.TextInput(
        label="Song Name or URL",
        placeholder="Search SoundCloud or paste a supported URL",
        required=True,
        max_length=300,
    )

    def __init__(self, cog: "Music"):
        super().__init__()
        self.cog = cog

    async def on_submit(self, interaction: discord.Interaction) -> None:
        query = self.submitted_value(interaction, "query")
        await interaction.response.defer(ephemeral=True, with_message=True)

        songs, now_song, error, metadata = await self.cog._queue_query(interaction.user, query)
        if error:
            await interaction.followup.send(error, ephemeral=True)
            return

        await self.cog._refresh_controller(interaction.guild, interaction.channel)

        if metadata.get("is_playlist"):
            queued_count = int(metadata.get("queued_count", len(songs)))
            requested_count = int(metadata.get("requested_count", queued_count))
            matched_count = int(metadata.get("matched_count", queued_count))
            message = (
                f"✅ Added **{queued_count}** playlist tracks. "
                f"(Requested: {requested_count}, Matched: {matched_count})"
            )
            if now_song:
                message += f"\n▶️ Now playing: **{now_song.title}**"
        else:
            if now_song:
                message = f"✅ Added: **{songs[0].title}**\n▶️ Now playing: **{now_song.title}**"
            else:
                message = f"✅ Added: **{songs[0].title}**"

        await interaction.followup.send(message, ephemeral=True)

# ================== FILTER SELECT ==================

class FilterSelect(discord.ui.Select):
    def __init__(self, cog: "Music", guild_id: int):
        self.cog = cog
        self.guild_id = guild_id
        active = cog.active_filters.get(guild_id, "None")
        options = [
            discord.SelectOption(label=name, value=name, default=(name == active))
            for name in list(cog.audio_filters)[:25]
        ]
        super().__init__(
            placeholder="🪐 Nebula Filter...",
            options=options,
            row=3,
            custom_id="music:filter",
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        player = self.cog._get_existing_player(interaction.guild)
        if not player:
            return await interaction.response.send_message("❌ Nothing is playing.", ephemeral=True)
        chosen = self.values[0]
        self.cog.active_filters[interaction.guild.id] = chosen
        await self.cog._apply_lavalink_filter(player, chosen)
        await interaction.response.defer()
        await self.cog._refresh_controller(interaction.guild)


# ================== SONG CLASS ==================

class Song:
    def __init__(self, track: wavelink.Playable, requester: int):
        self.track = track
        self.requester = requester

    @property
    def title(self):
        return self.track.title

    @property
    def author(self):
        return self.track.author

    @property
    def duration(self):
        return int(self.track.length / 1000)

    def format_duration(self):
        m, s = divmod(self.duration, 60)
        return f"{m}:{s:02d}"


# ================== QUEUE ==================

class MusicQueue:
    def __init__(self):
        self.queue: List[Song] = []
        self.history: List[Song] = []
        self.current: Optional[Song] = None
        self.loop_mode = "off"  # off, song, queue

    def add(self, song: Song):
        self.queue.append(song)

    def next(self, ignore_song_loop: bool = False) -> Optional[Song]:
        if self.loop_mode == "song" and self.current and not ignore_song_loop:
            return self.current

        if self.current:
            self.history.append(self.current)

            if self.loop_mode == "queue":
                self.queue.append(self.current)

        if not self.queue:
            self.current = None
            return None

        self.current = self.queue.pop(0)

        return self.current

    def prev(self) -> Optional[Song]:
        if not self.history:
            return None

        if self.current:
            self.queue.insert(0, self.current)

        self.current = self.history.pop()
        return self.current

    def clear(self):
        self.queue.clear()
        self.history.clear()
        self.current = None


# ================== COG ==================

class Music(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.queues: Dict[int, MusicQueue] = {}
        self.config = load_music_config()
        spotify_cfg = self.config.get("spotify", {})
        self.spotify_client_id = str(os.getenv("SPOTIFY_CLIENT_ID") or spotify_cfg.get("client_id") or "").strip()
        self.spotify_client_secret = str(os.getenv("SPOTIFY_CLIENT_SECRET") or spotify_cfg.get("client_secret") or "").strip()
        self._spotify_token_lock = asyncio.Lock()
        self._spotify_access_token = ""
        self._spotify_access_token_expires_at = 0.0
        self._spotify_collection_api_404: set[Tuple[str, str]] = set()
        lavalink_cfg = self.config.get("lavalink", {})
        self.lavalink_enabled = bool(lavalink_cfg.get("enabled", False))
        self.lavalink_host = str(lavalink_cfg.get("host", "127.0.0.1"))
        self.lavalink_port = int(lavalink_cfg.get("port", 2333))
        self.lavalink_password = str(lavalink_cfg.get("password", "youshallnotpass"))
        self.lavalink_secure = bool(lavalink_cfg.get("secure", False))
        self._node_connect_lock = asyncio.Lock()
        self._shutdown_lock = asyncio.Lock()
        self._state_lock = asyncio.Lock()
        self._library_lock = asyncio.Lock()
        self._library_code_lock = asyncio.Lock()
        self._startup_connect_task: Optional[asyncio.Task] = None
        self._shutdown_cleanup_task: Optional[asyncio.Task] = None
        self._state_persist_task: Optional[asyncio.Task] = None
        self._restore_sessions_task: Optional[asyncio.Task] = None
        self._pending_persist_task: Optional[asyncio.Task] = None
        self.controller_messages: Dict[int, discord.Message] = {}
        self.controller_update_tasks: Dict[int, asyncio.Task] = {}
        self.search_timeout = 12.0
        updater_cfg = self.config.get("updater", {})
        self.max_playlist_tracks = max(1, int(self.config.get("max_playlist_tracks", 50)))
        self.spotify_playlist_track_limit = max(1, int(self.config.get("spotify_playlist_track_limit", 30)))
        self.spotify_playlist_resolve_concurrency = max(1, int(self.config.get("spotify_playlist_resolve_concurrency", 6)))
        self.startup_connect_initial_delay = max(0.0, float(self.config.get("startup_connect_initial_delay", 0.2)))
        self.startup_connect_retry_delay = max(0.2, float(self.config.get("startup_connect_retry_delay", 1.0)))
        self.startup_connect_max_attempts = max(1, int(self.config.get("startup_connect_max_attempts", 10)))
        self.persist_interval_seconds = max(3.0, float(updater_cfg.get("persist_interval_seconds", 10)))
        self.resume_on_startup = bool(self.config.get("resume_on_startup", True))
        self.max_user_library_entries = max(10, int(self.config.get("max_user_library_entries", 100)))
        self.library_code_length = max(8, int(self.config.get("library_code_length", 12)))
        self.default_volume = max(1, min(int(self.config.get("default_volume", 50)), 100))
        self.max_volume = max(self.default_volume, min(int(self.config.get("max_volume", 100)), 200))
        self.audio_filters: dict = load_audio_filters()
        self.active_filters: Dict[int, str] = {}
        self.user_libraries: Dict[str, Dict[str, dict]] = self._read_user_libraries()
        self.library_code_data: dict = self._read_library_code_data()

    # ---------- LOAD ----------

    async def cog_load(self):
        if not self.lavalink_enabled:
            logger.warning("Lavalink is disabled in music_config.json. Music commands will refuse playback until it is enabled.")
            return

        self._startup_connect_task = asyncio.create_task(self._connect_node_when_ready())
        self._state_persist_task = asyncio.create_task(self._state_persist_loop())

    def cog_unload(self):
        if self._startup_connect_task and not self._startup_connect_task.done():
            self._startup_connect_task.cancel()

        if self._state_persist_task and not self._state_persist_task.done():
            self._state_persist_task.cancel()

        if self._restore_sessions_task and not self._restore_sessions_task.done():
            self._restore_sessions_task.cancel()

        if self._pending_persist_task and not self._pending_persist_task.done():
            self._pending_persist_task.cancel()

        for task in self.controller_update_tasks.values():
            if not task.done():
                task.cancel()

        # Best-effort cleanup for graceful shutdown/unload.
        try:
            if not self._shutdown_cleanup_task or self._shutdown_cleanup_task.done():
                self._shutdown_cleanup_task = asyncio.create_task(self._shutdown_all_players())
        except RuntimeError:
            # Event loop may already be shutting down.
            pass

    # ---------- HELPERS ----------

    def _get_existing_player(self, guild: discord.Guild) -> Optional[LavalinkPlayer]:
        for voice_client in self.bot.voice_clients:
            if voice_client.guild == guild and isinstance(voice_client, LavalinkPlayer):
                return voice_client
        return None

    def _read_persisted_state(self) -> dict:
        if not MUSIC_SESSION_STATE_PATH.exists():
            return {"guilds": {}}

        try:
            with MUSIC_SESSION_STATE_PATH.open("r", encoding="utf-8") as file:
                data = json.load(file)
                if isinstance(data, dict):
                    return data
        except Exception:
            logger.debug("Failed to read music session state", exc_info=True)

        return {"guilds": {}}

    def _write_persisted_state(self, data: dict) -> None:
        try:
            MUSIC_SESSION_STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
            with MUSIC_SESSION_STATE_PATH.open("w", encoding="utf-8") as file:
                json.dump(data, file, indent=2)
        except Exception:
            logger.debug("Failed to write music session state", exc_info=True)

    def _read_user_libraries(self) -> Dict[str, Dict[str, dict]]:
        if not USER_LIBRARY_PATH.exists():
            return {}

        try:
            with USER_LIBRARY_PATH.open("r", encoding="utf-8") as file:
                data = json.load(file)
        except Exception:
            logger.debug("Failed to read user music libraries", exc_info=True)
            return {}

        if not isinstance(data, dict):
            return {}

        libraries: Dict[str, Dict[str, dict]] = {}
        for user_id, entries in data.items():
            if not isinstance(entries, dict):
                continue
            sanitized_entries = {
                str(key): value
                for key, value in entries.items()
                if isinstance(key, str) and isinstance(value, dict)
            }
            if sanitized_entries:
                libraries[str(user_id)] = sanitized_entries

        return libraries

    def _write_user_libraries(self) -> None:
        try:
            USER_LIBRARY_PATH.parent.mkdir(parents=True, exist_ok=True)
            with USER_LIBRARY_PATH.open("w", encoding="utf-8") as file:
                json.dump(self.user_libraries, file, indent=2)
        except Exception:
            logger.debug("Failed to write user music libraries", exc_info=True)

    def _read_library_code_data(self) -> dict:
        if not USER_LIBRARY_CODES_PATH.exists():
            return {"codes": {}, "users": {}}

        try:
            with USER_LIBRARY_CODES_PATH.open("r", encoding="utf-8") as file:
                data = json.load(file)
        except Exception:
            logger.debug("Failed to read library code data", exc_info=True)
            return {"codes": {}, "users": {}}

        if not isinstance(data, dict):
            return {"codes": {}, "users": {}}

        codes = data.get("codes") if isinstance(data.get("codes"), dict) else {}
        users = data.get("users") if isinstance(data.get("users"), dict) else {}
        return {"codes": codes, "users": users}

    def _write_library_code_data(self) -> None:
        try:
            USER_LIBRARY_CODES_PATH.parent.mkdir(parents=True, exist_ok=True)
            with USER_LIBRARY_CODES_PATH.open("w", encoding="utf-8") as file:
                json.dump(self.library_code_data, file, indent=2)
        except Exception:
            logger.debug("Failed to write library code data", exc_info=True)

    def _utc_now_iso(self) -> str:
        return datetime.now(timezone.utc).replace(microsecond=0).isoformat()

    def _get_library_codes(self) -> Dict[str, dict]:
        codes = self.library_code_data.setdefault("codes", {})
        if not isinstance(codes, dict):
            codes = {}
            self.library_code_data["codes"] = codes
        return codes

    def _get_library_user_entitlements(self) -> Dict[str, dict]:
        users = self.library_code_data.setdefault("users", {})
        if not isinstance(users, dict):
            users = {}
            self.library_code_data["users"] = users
        return users

    def _get_user_library_limit(self, user_id: int) -> int:
        users = self._get_library_user_entitlements()
        user_entitlements = users.get(str(user_id), {})
        extra_entries = int(user_entitlements.get("extra_entries", 0) or 0)
        return max(1, self.max_user_library_entries + max(0, extra_entries))

    def _get_user_library_usage(self, user_id: int) -> Tuple[int, int]:
        library = self.user_libraries.get(str(user_id), {})
        return len(library), self._get_user_library_limit(user_id)

    def _generate_library_code(self) -> str:
        alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
        while True:
            raw = "".join(secrets.choice(alphabet) for _ in range(self.library_code_length))
            groups = [raw[index:index + 4] for index in range(0, len(raw), 4)]
            code = "LIB-" + "-".join(groups)
            if code not in self._get_library_codes():
                return code

    async def _create_library_upgrade_codes(
        self,
        creator_id: int,
        bonus_entries: int,
        quantity: int,
    ) -> List[str]:
        created_codes: List[str] = []

        async with self._library_code_lock:
            codes = self._get_library_codes()
            for _ in range(quantity):
                code = self._generate_library_code()
                codes[code] = {
                    "bonus_entries": int(bonus_entries),
                    "created_by": int(creator_id),
                    "created_at": self._utc_now_iso(),
                    "redeemed_by": None,
                    "redeemed_at": None,
                    "revoked": False,
                }
                created_codes.append(code)

            self._write_library_code_data()

        return created_codes

    async def _redeem_library_code(self, user_id: int, code: str) -> Tuple[bool, str]:
        normalized_code = str(code or "").strip().upper()
        if not normalized_code:
            return False, "❌ Provide a code to redeem."

        async with self._library_code_lock:
            codes = self._get_library_codes()
            users = self._get_library_user_entitlements()
            code_entry = codes.get(normalized_code)

            if not code_entry:
                return False, "❌ Invalid library upgrade code."
            if bool(code_entry.get("revoked")):
                return False, "❌ That code was revoked."

            redeemed_by = code_entry.get("redeemed_by")
            if redeemed_by:
                if int(redeemed_by) == int(user_id):
                    return False, "❌ You already redeemed that code."
                return False, "❌ That code has already been used."

            bonus_entries = int(code_entry.get("bonus_entries", 0) or 0)
            if bonus_entries <= 0:
                return False, "❌ That code is invalid."

            user_entitlements = users.setdefault(str(user_id), {"extra_entries": 0, "redeemed_codes": []})
            user_entitlements["extra_entries"] = int(user_entitlements.get("extra_entries", 0) or 0) + bonus_entries
            redeemed_codes = user_entitlements.setdefault("redeemed_codes", [])
            if normalized_code not in redeemed_codes:
                redeemed_codes.append(normalized_code)

            code_entry["redeemed_by"] = int(user_id)
            code_entry["redeemed_at"] = self._utc_now_iso()
            self._write_library_code_data()

            used, limit = self._get_user_library_usage(user_id)

        return True, (
            f"✅ Code redeemed. Your library capacity increased by **{bonus_entries}** slots. "
            f"You now have **{limit}** total slots and are using **{used}**."
        )

    async def _revoke_library_code(self, code: str) -> Tuple[bool, str]:
        normalized_code = str(code or "").strip().upper()
        if not normalized_code:
            return False, "❌ Provide a code to revoke."

        async with self._library_code_lock:
            codes = self._get_library_codes()
            code_entry = codes.get(normalized_code)
            if not code_entry:
                return False, "❌ Code not found."
            if code_entry.get("redeemed_by"):
                return False, "❌ Cannot revoke a code that has already been redeemed."
            if bool(code_entry.get("revoked")):
                return False, "❌ That code is already revoked."

            code_entry["revoked"] = True
            self._write_library_code_data()

        return True, f"🛑 Revoked code **{normalized_code}**."

    async def _get_library_code_info(self, code: str) -> Optional[dict]:
        normalized_code = str(code or "").strip().upper()
        if not normalized_code:
            return None

        async with self._library_code_lock:
            code_entry = self._get_library_codes().get(normalized_code)
            if not code_entry:
                return None
            return {"code": normalized_code, **dict(code_entry)}

    async def _get_user_library_entitlement_summary(self, user_id: int) -> dict:
        async with self._library_code_lock:
            user_entitlements = dict(self._get_library_user_entitlements().get(str(user_id), {}))

        used, limit = self._get_user_library_usage(user_id)
        extra_entries = int(user_entitlements.get("extra_entries", 0) or 0)
        redeemed_codes = list(user_entitlements.get("redeemed_codes", []))
        return {
            "used": used,
            "limit": limit,
            "base_limit": self.max_user_library_entries,
            "extra_entries": extra_entries,
            "redeemed_codes": redeemed_codes,
        }

    def _normalize_library_name(self, name: str) -> str:
        normalized = re.sub(r"\s+", " ", (name or "").strip().lower())
        return normalized[:80]

    def _get_user_library(self, user_id: int) -> Dict[str, dict]:
        return self.user_libraries.setdefault(str(user_id), {})

    def _make_library_query_from_song(self, song: Optional[Song]) -> Optional[str]:
        if not song:
            return None

        track = song.track
        uri = str(getattr(track, "uri", "") or "").strip()
        if uri:
            return uri

        title = str(getattr(track, "title", "") or "").strip()
        author = str(getattr(track, "author", "") or "").strip()
        query = f"{title} {author}".strip()
        return query or None

    def _make_library_display_name(self, song: Optional[Song], fallback_query: str) -> str:
        if song:
            title = str(getattr(song.track, "title", "") or "").strip()
            author = str(getattr(song.track, "author", "") or "").strip()
            if title and author:
                return f"{title} - {author}"
            if title:
                return title

        return fallback_query[:120]

    async def _save_user_library_entry(
        self,
        user_id: int,
        name: str,
        query: str,
        *,
        song: Optional[Song] = None,
    ) -> Tuple[bool, str]:
        normalized_name = self._normalize_library_name(name)
        normalized_query = str(query or "").strip()

        if not normalized_name:
            return False, "❌ Provide a library name."

        if not normalized_query:
            return False, "❌ Nothing to save. Provide a query/URL or play a song first."

        async with self._library_lock:
            library = self._get_user_library(user_id)
            existing_entry = library.get(normalized_name)
            user_limit = self._get_user_library_limit(user_id)

            if existing_entry is None and len(library) >= user_limit:
                return False, f"❌ Your library is full. Max saved items: {user_limit}."

            library[normalized_name] = {
                "name": str(name).strip()[:80],
                "query": normalized_query,
                "display": self._make_library_display_name(song, normalized_query),
            }
            self._write_user_libraries()

        action = "Updated" if existing_entry else "Saved"
        used, limit = self._get_user_library_usage(user_id)
        return True, f"✅ {action} library item **{str(name).strip()[:80]}**. ({used}/{limit} used)"

    async def _remove_user_library_entry(self, user_id: int, name: str) -> Tuple[bool, str]:
        normalized_name = self._normalize_library_name(name)
        if not normalized_name:
            return False, "❌ Provide the saved name to remove."

        async with self._library_lock:
            library = self._get_user_library(user_id)
            removed = library.pop(normalized_name, None)
            if removed is None:
                return False, f"❌ No saved item named **{name.strip()}**."

            if not library:
                self.user_libraries.pop(str(user_id), None)

            self._write_user_libraries()

        return True, f"🗑️ Removed **{removed.get('name', name.strip())}** from your library."

    async def _get_user_library_entry(self, user_id: int, name: str) -> Optional[dict]:
        normalized_name = self._normalize_library_name(name)
        if not normalized_name:
            return None

        async with self._library_lock:
            library = self._get_user_library(user_id)
            entry = library.get(normalized_name)
            return dict(entry) if entry else None

    async def _list_user_library_entries(self, user_id: int) -> List[dict]:
        async with self._library_lock:
            library = self._get_user_library(user_id)
            entries = [dict(value) for value in library.values()]

        entries.sort(key=lambda entry: str(entry.get("name") or "").lower())
        return entries

    def _serialize_song(self, song: Optional[Song]) -> Optional[dict]:
        if not song:
            return None

        track = song.track
        return {
            "uri": getattr(track, "uri", None),
            "identifier": getattr(track, "identifier", None),
            "title": getattr(track, "title", None),
            "author": getattr(track, "author", None),
            "requester": int(song.requester),
        }

    async def _restore_song(self, song_data: Optional[dict]) -> Optional[Song]:
        if not isinstance(song_data, dict):
            return None

        requester = int(song_data.get("requester", 0) or 0)
        uri = str(song_data.get("uri") or song_data.get("identifier") or "").strip()
        title = str(song_data.get("title") or "").strip()
        author = str(song_data.get("author") or "").strip()

        queries = []
        if uri:
            queries.append((uri, None))
        if title:
            queries.append((f"{title} {author}".strip(), wavelink.TrackSource.SoundCloud))
            queries.append((f"{title} {author}".strip(), None))

        seen_queries = set()
        for query, source in queries:
            if not query or (query, str(source)) in seen_queries:
                continue
            seen_queries.add((query, str(source)))

            try:
                tracks = await self._search_with_timeout(query, source, timeout=min(self.search_timeout, 8.0))
            except Exception:
                continue

            if tracks:
                return Song(tracks[0], requester)

        return None

    def _build_guild_session_state(self, guild_id: int) -> Optional[dict]:
        guild = self.bot.get_guild(guild_id)
        if guild is None:
            return None

        queue = self.get_queue(guild_id)
        player = self._get_existing_player(guild)
        current_song = queue.current

        if not current_song and not queue.queue:
            return None

        voice_channel = getattr(player, "channel", None)
        controller_message = self.controller_messages.get(guild_id)
        text_channel = getattr(controller_message, "channel", None)
        active_filter = self.active_filters.get(guild_id, "None")
        volume = int(getattr(player, "volume", self.default_volume) or self.default_volume) if player else self.default_volume
        position_ms = int(getattr(player, "position", 0) or 0) if player else 0
        paused = bool(getattr(player, "paused", False)) if player else False

        return {
            "voice_channel_id": getattr(voice_channel, "id", None),
            "text_channel_id": getattr(text_channel, "id", None),
            "loop_mode": queue.loop_mode,
            "active_filter": active_filter,
            "volume": volume,
            "position_ms": position_ms,
            "paused": paused,
            "current": self._serialize_song(current_song),
            "queue": [serialized for song in queue.queue if (serialized := self._serialize_song(song))],
        }

    async def _persist_music_state(self) -> None:
        async with self._state_lock:
            guild_ids = set(self.queues.keys())
            guild_ids.update(vc.guild.id for vc in self.bot.voice_clients if getattr(vc, "guild", None))

            guilds_state = {}
            for guild_id in guild_ids:
                state = self._build_guild_session_state(guild_id)
                if state:
                    guilds_state[str(guild_id)] = state

            self._write_persisted_state({"guilds": guilds_state})

    def _schedule_state_persist(self) -> None:
        try:
            if self._pending_persist_task and not self._pending_persist_task.done():
                return
            self._pending_persist_task = asyncio.create_task(self._persist_music_state())
        except RuntimeError:
            pass

    async def _state_persist_loop(self) -> None:
        try:
            while True:
                await asyncio.sleep(self.persist_interval_seconds)
                await self._persist_music_state()
        except asyncio.CancelledError:
            return

    async def _restore_persisted_sessions(self) -> None:
        state = self._read_persisted_state()
        guilds_state = state.get("guilds", {}) if isinstance(state, dict) else {}
        if not isinstance(guilds_state, dict) or not guilds_state:
            return

        for guild_id, session_state in guilds_state.items():
            try:
                guild = self.bot.get_guild(int(guild_id))
                if guild is None or not isinstance(session_state, dict):
                    continue

                voice_channel_id = session_state.get("voice_channel_id")
                if not voice_channel_id:
                    continue

                voice_channel = guild.get_channel(int(voice_channel_id))
                if voice_channel is None or not hasattr(voice_channel, "connect"):
                    continue

                current_song = await self._restore_song(session_state.get("current"))
                if current_song is None:
                    continue

                restored_queue: List[Song] = []
                for queued_song in session_state.get("queue", []):
                    song = await self._restore_song(queued_song)
                    if song is not None:
                        restored_queue.append(song)

                player = self._get_existing_player(guild)
                if not player:
                    player = await voice_channel.connect(cls=LavalinkPlayer)

                queue = self.get_queue(guild.id)
                queue.clear()
                queue.current = current_song
                queue.queue = restored_queue
                queue.loop_mode = str(session_state.get("loop_mode") or "off")

                stored_volume = int(session_state.get("volume", self.default_volume) or self.default_volume)
                await player.set_volume(max(0, min(stored_volume, self.max_volume)))
                await player.play(current_song.track)

                position_ms = int(session_state.get("position_ms", 0) or 0)
                if position_ms > 3000:
                    try:
                        await player.seek(position_ms)
                    except Exception:
                        logger.debug("Failed to seek restored track for guild %s", guild.id, exc_info=True)

                active_filter = str(session_state.get("active_filter") or "None")
                if active_filter in self.audio_filters:
                    self.active_filters[guild.id] = active_filter
                    if active_filter != "None":
                        await self._apply_lavalink_filter(player, active_filter)

                text_channel_id = session_state.get("text_channel_id")
                text_channel = guild.get_channel(int(text_channel_id)) if text_channel_id else None
                await self._refresh_controller(guild, text_channel)
            except Exception:
                logger.debug("Failed to restore music session for guild %s", guild_id, exc_info=True)

    async def _shutdown_all_players(self) -> None:
        async with self._shutdown_lock:
            await self._persist_music_state()

            for task in self.controller_update_tasks.values():
                if not task.done():
                    task.cancel()

            self.controller_update_tasks.clear()

            for queue in self.queues.values():
                queue.clear()

            players = [
                vc for vc in list(self.bot.voice_clients)
                if isinstance(vc, LavalinkPlayer)
            ]

            for player in players:
                try:
                    await player.stop()
                except Exception:
                    pass

                try:
                    await player.disconnect()
                except Exception:
                    pass

    def _is_spotify_url(self, query: str) -> bool:
        query = (query or "").strip().lower()
        return "spotify.com/" in query or query.startswith("spotify:")

    def _is_spotify_playlist_url(self, query: str) -> bool:
        query = (query or "").strip().lower()
        return "spotify.com/playlist/" in query or query.startswith("spotify:playlist:")

    def _is_spotify_album_url(self, query: str) -> bool:
        query = (query or "").strip().lower()
        return "spotify.com/album/" in query or query.startswith("spotify:album:")

    def _is_youtube_playlist_url(self, query: str) -> bool:
        query = (query or "").strip().lower()
        return ("youtube.com/" in query or "youtu.be/" in query) and "list=" in query

    def _extract_youtube_playlist_id(self, query: str) -> str:
        text = (query or "").strip()
        if not text:
            return ""

        # Handle direct query text that only contains the list parameter.
        if text.lower().startswith("list="):
            return text.split("=", 1)[1].strip()

        try:
            parsed = urlparse(text)
            if not parsed.query:
                return ""
            params = parse_qs(parsed.query)
            values = params.get("list", [])
            if values:
                return str(values[0]).strip()
        except Exception:
            return ""

        return ""

    def _normalize_youtube_playlist_url(self, query: str) -> str:
        playlist_id = self._extract_youtube_playlist_id(query)
        if not playlist_id:
            return (query or "").strip()
        return f"https://www.youtube.com/playlist?list={playlist_id}"

    def _normalize_spotify_collection_url(self, query: str) -> str:
        text = (query or "").strip()
        if not text:
            return ""

        playlist_id = self._extract_spotify_resource_id(text, "playlist")
        if playlist_id:
            return f"https://open.spotify.com/playlist/{playlist_id}"

        album_id = self._extract_spotify_resource_id(text, "album")
        if album_id:
            return f"https://open.spotify.com/album/{album_id}"

        return text

    async def _try_direct_playlist_load(self, query: str) -> List[wavelink.Playable]:
        """Attempt direct Lavalink playlist loading using multiple sources and normalized URLs."""
        normalized_query = (query or "").strip()
        if not normalized_query:
            return []

        if self._is_youtube_playlist_url(normalized_query):
            alt_query = self._normalize_youtube_playlist_url(normalized_query)
        elif self._is_spotify_playlist_url(normalized_query) or self._is_spotify_album_url(normalized_query):
            alt_query = self._normalize_spotify_collection_url(normalized_query)
        else:
            alt_query = normalized_query

        queries_to_try: List[str] = []
        for candidate in [normalized_query, alt_query]:
            candidate = (candidate or "").strip()
            if candidate and candidate not in queries_to_try:
                queries_to_try.append(candidate)

        sources_to_try: List[Optional[wavelink.TrackSource]] = [
            None,
            wavelink.TrackSource.SoundCloud,
        ]

        seen_sources = set()
        for source in sources_to_try:
            source_key = str(source)
            if source_key in seen_sources:
                continue
            seen_sources.add(source_key)

            for candidate_query in queries_to_try:
                try:
                    tracks = await self._search_with_timeout(candidate_query, source, timeout=min(self.search_timeout, 10.0))
                except Exception:
                    logger.debug(
                        "Direct playlist load failed for source=%s query=%s",
                        source,
                        candidate_query,
                        exc_info=True,
                    )
                    continue

                if tracks:
                    return tracks

        return []

    def _extract_spotify_resource_id(self, url: str, resource: str) -> str:
        text = (url or "").strip()
        uri_match = re.search(rf"spotify:{re.escape(resource)}:([A-Za-z0-9]+)", text, flags=re.IGNORECASE)
        if uri_match:
            return uri_match.group(1)

        # Accept locale/user/embed URL variants, e.g.:
        # - /playlist/<id>
        # - /intl-en/playlist/<id>
        # - /user/<name>/playlist/<id>
        # - /embed/playlist/<id>
        url_match = re.search(
            rf"spotify\.com/(?:intl-[^/]+/)?(?:user/[^/]+/)?(?:embed/)?{re.escape(resource)}/([A-Za-z0-9]+)",
            text,
            flags=re.IGNORECASE,
        )
        if url_match:
            return url_match.group(1)

        try:
            parsed = urlparse(text)
            if "spotify.com" in (parsed.netloc or "").lower():
                parts = [part for part in (parsed.path or "").split("/") if part]
                for index, part in enumerate(parts):
                    if part.lower() != resource.lower():
                        continue
                    if index + 1 >= len(parts):
                        continue
                    candidate = parts[index + 1].strip()
                    if re.fullmatch(r"[A-Za-z0-9]+", candidate):
                        return candidate
        except Exception:
            pass

        return ""

    def _spotify_collection_api_returned_404(self, query: str) -> bool:
        for resource in ("playlist", "album"):
            resource_id = self._extract_spotify_resource_id(query, resource)
            if resource_id and (resource, resource_id) in self._spotify_collection_api_404:
                return True
        return False

    def _strip_html_tags(self, value: str) -> str:
        if not value:
            return ""
        text = re.sub(r"<[^>]+>", " ", value)
        return html.unescape(" ".join(text.split())).strip()

    def _clean_spotify_artist_text(self, value: str) -> str:
        text = html.unescape(str(value or "")).replace("\xa0", " ").strip()

        # Spotify embed markup may prefix explicit tracks with a leading 'E'.
        if text.startswith("E "):
            text = text[2:].strip()
        elif re.match(r"^E[A-Z].+\s", text):
            text = text[1:].strip()

        return " ".join(text.split())

    def _extract_spotify_embed_track_pairs(self, page_html: str) -> List[Tuple[str, str]]:
        if not page_html:
            return []

        pairs: List[Tuple[str, str]] = []
        seen = set()

        # Fallback parser for environments where NEXT_DATA or Spotify API access is unavailable.
        pattern = re.compile(
            r"<h3[^>]*>(?P<title>.*?)</h3>(?P<between>.{0,800}?)<h4[^>]*>(?P<artist>.*?)</h4>",
            flags=re.IGNORECASE | re.DOTALL,
        )
        for match in pattern.finditer(page_html):
            title = self._strip_html_tags(match.group("title"))
            artist = self._clean_spotify_artist_text(self._strip_html_tags(match.group("artist")))
            if not title or not artist:
                continue

            dedupe_key = (title.lower(), artist.lower())
            if dedupe_key in seen:
                continue
            seen.add(dedupe_key)
            pairs.append((title, artist))

            if len(pairs) >= self.spotify_playlist_track_limit:
                break

        return pairs

    def _extract_meta_content(self, page_html: str, key: str) -> str:
        patterns = [
            rf'<meta[^>]+property="{re.escape(key)}"[^>]+content="([^"]+)"',
            rf'<meta[^>]+content="([^"]+)"[^>]+property="{re.escape(key)}"',
            rf'<meta[^>]+name="{re.escape(key)}"[^>]+content="([^"]+)"',
            rf'<meta[^>]+content="([^"]+)"[^>]+name="{re.escape(key)}"',
        ]

        for pattern in patterns:
            match = re.search(pattern, page_html, flags=re.IGNORECASE)
            if match:
                return html.unescape(match.group(1)).strip()

        return ""

    def _extract_spotify_embed_metadata(self, page_html: str) -> Tuple[str, str, Optional[int]]:
        title = ""
        artists: List[str] = []
        duration_ms: Optional[int] = None

        next_data_match = re.search(
            r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>',
            page_html,
            flags=re.IGNORECASE | re.DOTALL,
        )
        if next_data_match:
            try:
                payload = json.loads(html.unescape(next_data_match.group(1)))
                entity = (
                    payload.get("props", {})
                    .get("pageProps", {})
                    .get("state", {})
                    .get("data", {})
                    .get("entity", {})
                )
                title = str(entity.get("title") or entity.get("name") or "").strip()
                artists_data = entity.get("artists", [])
                if isinstance(artists_data, dict):
                    artists_data = artists_data.get("items", [])
                artists = [
                    str(artist.get("name") or "").strip()
                    for artist in artists_data
                    if isinstance(artist, dict) and str(artist.get("name") or "").strip()
                ]
                raw_duration = entity.get("duration")
                if isinstance(raw_duration, (int, float)) and raw_duration > 0:
                    duration_ms = int(raw_duration)
            except Exception:
                logger.debug("Failed to parse Spotify embed NEXT_DATA", exc_info=True)

        if not title:
            title = self._extract_meta_content(page_html, "og:title")

        if not artists:
            artist_matches = re.findall(r'>\s*([^<>]+?)\s*</a>', page_html, flags=re.IGNORECASE)
            cleaned_artists = []
            for value in artist_matches:
                value = html.unescape(value).strip()
                if value and value.lower() not in {"spotify", "open app"}:
                    cleaned_artists.append(value)
            if cleaned_artists:
                artists = cleaned_artists[:3]

        return title, ", ".join(dict.fromkeys(artists)), duration_ms

    async def _get_spotify_access_token(self, session: aiohttp.ClientSession) -> str:
        # Reuse cached token until shortly before expiry.
        if self._spotify_access_token and time.monotonic() < self._spotify_access_token_expires_at - 30:
            return self._spotify_access_token

        async with self._spotify_token_lock:
            if self._spotify_access_token and time.monotonic() < self._spotify_access_token_expires_at - 30:
                return self._spotify_access_token

            if self.spotify_client_id and self.spotify_client_secret:
                token_url = "https://accounts.spotify.com/api/token"
                auth = aiohttp.BasicAuth(self.spotify_client_id, self.spotify_client_secret)
                try:
                    async with session.post(token_url, data={"grant_type": "client_credentials"}, auth=auth) as response:
                        if response.status == 200:
                            data = await response.json()
                            token = str(data.get("access_token") or "").strip()
                            expires_in = int(data.get("expires_in") or 3600)
                            if token:
                                self._spotify_access_token = token
                                self._spotify_access_token_expires_at = time.monotonic() + max(60, expires_in)
                                return token
                        else:
                            logger.debug("Spotify client credentials token request failed with status=%s", response.status)
                except Exception:
                    logger.debug("Spotify client credentials token request failed", exc_info=True)

            # Fallback for environments without Spotify app credentials.
            token_url = "https://open.spotify.com/get_access_token"
            try:
                async with session.get(token_url, params={"reason": "transport", "productType": "web_player"}) as response:
                    if response.status != 200:
                        return ""

                    data = await response.json()
                    token = str(data.get("accessToken") or "").strip()
                    if not token:
                        return ""

                    self._spotify_access_token = token
                    self._spotify_access_token_expires_at = time.monotonic() + 300
                    return token
            except Exception:
                logger.debug("Spotify web token request failed", exc_info=True)
                return ""

    async def _get_spotify_track_metadata_from_api(
        self,
        session: aiohttp.ClientSession,
        query: str,
    ) -> Optional[Tuple[str, str, Optional[int]]]:
        resource_id = self._extract_spotify_resource_id(query, "track")
        if not resource_id:
            return None

        token = await self._get_spotify_access_token(session)
        if not token:
            return None

        headers = {"Authorization": f"Bearer {token}"}
        track_url = f"https://api.spotify.com/v1/tracks/{resource_id}"
        try:
            async with session.get(track_url, params={"market": "US"}, headers=headers) as response:
                if response.status != 200:
                    return None
                data = await response.json()
        except Exception:
            logger.debug("Spotify track API metadata lookup failed for %s", query, exc_info=True)
            return None

        title = str(data.get("name") or "").strip()
        artists = data.get("artists") if isinstance(data.get("artists"), list) else []
        author = ", ".join(
            str(artist.get("name") or "").strip()
            for artist in artists
            if isinstance(artist, dict) and str(artist.get("name") or "").strip()
        )

        if not title:
            return None

        raw_duration = data.get("duration_ms")
        duration_ms = int(raw_duration) if isinstance(raw_duration, (int, float)) and raw_duration > 0 else None

        return title, author, duration_ms

    async def _get_spotify_track_metadata(self, url: str) -> Optional[Tuple[str, str, Optional[int]]]:
        oembed_url = "https://open.spotify.com/oembed"
        title = ""
        author = ""
        duration_ms: Optional[int] = None
        page_html = ""
        iframe_url = ""

        try:
            timeout = aiohttp.ClientTimeout(total=6)
            headers = {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
            }
            async with aiohttp.ClientSession(timeout=timeout, headers=headers) as session:
                async with session.get(oembed_url, params={"url": url}) as response:
                    if response.status != 200:
                        data = {}
                    else:
                        data = await response.json()

                title = str(data.get("title") or "").strip()
                author = str(data.get("author_name") or "").strip()
                iframe_url = str(data.get("iframe_url") or "").strip()

                if not title or not author:
                    fallback_url = iframe_url or url
                    async with session.get(fallback_url) as response:
                        if response.status == 200:
                            page_html = await response.text()
        except Exception:
            logger.debug("Spotify oEmbed lookup failed for %s", url, exc_info=True)
            page_html = ""

        if page_html:
            embed_title, embed_author, embed_duration_ms = self._extract_spotify_embed_metadata(page_html)
            if not title:
                title = embed_title
            if not author:
                author = embed_author
            if duration_ms is None:
                duration_ms = embed_duration_ms

            if not title:
                og_title = self._extract_meta_content(page_html, "og:title")
                twitter_title = self._extract_meta_content(page_html, "twitter:title")
                title = og_title or twitter_title

            if not author:
                og_description = self._extract_meta_content(page_html, "og:description")
                if og_description:
                    parts = [part.strip() for part in og_description.split("·") if part.strip()]
                    if len(parts) >= 2:
                        author = parts[0]
                        if not title:
                            title = parts[1]

        if not title:
            try:
                timeout = aiohttp.ClientTimeout(total=6)
                headers = {
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
                }
                async with aiohttp.ClientSession(timeout=timeout, headers=headers) as api_session:
                    api_metadata = await self._get_spotify_track_metadata_from_api(api_session, url)
                    if api_metadata:
                        return api_metadata
            except Exception:
                logger.debug("Spotify track API fallback failed for %s", url, exc_info=True)

            return None

        return title, author, duration_ms

    def _normalize_match_text(self, value: str) -> str:
        value = (value or "").lower()
        value = re.sub(r"\((feat\.?|ft\.?|official|audio|video|lyrics?|visualizer).*?\)", " ", value)
        value = re.sub(r"\[(feat\.?|ft\.?|official|audio|video|lyrics?|visualizer).*?\]", " ", value)
        value = re.sub(r"\b(feat\.?|ft\.?)\b.*", " ", value)
        value = re.sub(r"[^a-z0-9]+", " ", value)
        return " ".join(value.split())

    def _match_words(self, value: str) -> List[str]:
        return [word for word in self._normalize_match_text(value).split() if len(word) > 1]

    def _title_matches(self, track: wavelink.Playable, title: str) -> bool:
        wanted_title = self._normalize_match_text(title)
        track_title = self._normalize_match_text(getattr(track, "title", ""))

        if not wanted_title or not track_title:
            return False

        if track_title == wanted_title or wanted_title in track_title:
            return True

        wanted_words = self._match_words(title)
        track_words = set(self._match_words(getattr(track, "title", "")))
        if not wanted_words or not track_words:
            return False

        overlap = sum(1 for word in wanted_words if word in track_words)
        minimum_required = len(wanted_words) if len(wanted_words) <= 2 else len(wanted_words) - 1
        return overlap >= minimum_required

    def _split_artist_names(self, author: str) -> List[str]:
        parts = re.split(r",|&|\bx\b|\band\b|\bwith\b|\bfeat\.?\b|\bft\.?\b", author, flags=re.IGNORECASE)
        return [self._normalize_match_text(part) for part in parts if self._normalize_match_text(part)]

    def _author_matches(self, track: wavelink.Playable, author: str) -> bool:
        author_groups = self._split_artist_names(author)
        candidate_text = self._normalize_match_text(
            f"{getattr(track, 'title', '')} {getattr(track, 'author', '')}"
        )
        candidate_words = set(candidate_text.split())

        if not author_groups or not candidate_words:
            return False

        for author_group in author_groups:
            if author_group in candidate_text:
                return True

            author_words = [word for word in author_group.split() if len(word) > 1]
            if not author_words:
                continue

            overlap = sum(1 for word in author_words if word in candidate_words)
            minimum_required = len(author_words) if len(author_words) <= 2 else len(author_words) - 1
            if overlap >= minimum_required:
                return True

        return False

    def _is_valid_spotify_match(self, track: wavelink.Playable, title: str, author: str) -> bool:
        return self._title_matches(track, title) and self._author_matches(track, author)

    def _score_track_match(self, track: wavelink.Playable, title: str, author: str) -> int:
        wanted_title = self._normalize_match_text(title)
        wanted_author = self._normalize_match_text(author)
        track_title = self._normalize_match_text(getattr(track, "title", ""))
        track_author = self._normalize_match_text(getattr(track, "author", ""))

        score = 0

        if wanted_title and track_title == wanted_title:
            score += 120
        elif wanted_title and wanted_title in track_title:
            score += 80
        elif wanted_title:
            wanted_words = set(wanted_title.split())
            track_words = set(track_title.split())
            score += len(wanted_words & track_words) * 10

        if wanted_author and track_author == wanted_author:
            score += 90
        elif wanted_author and (wanted_author in track_author or track_author in wanted_author):
            score += 60
        elif wanted_author:
            wanted_author_words = set(wanted_author.split())
            track_author_words = set(track_author.split())
            score += len(wanted_author_words & track_author_words) * 12

        if "remix" in track_title and "remix" not in wanted_title:
            score -= 40
        if "nightcore" in track_title:
            score -= 60
        if "sped up" in track_title or "speed up" in track_title:
            score -= 60
        if "slowed" in track_title:
            score -= 60
        if "karaoke" in track_title:
            score -= 80
        if "live" in track_title and "live" not in wanted_title:
            score -= 25

        return score

    async def _search_with_timeout(
        self,
        query: str,
        source: Optional[wavelink.TrackSource],
        timeout: Optional[float] = None,
    ) -> List[wavelink.Playable]:
        results = await asyncio.wait_for(
            wavelink.Playable.search(query, source=source),
            timeout=timeout or self.search_timeout,
        )
        if results is None:
            return []

        if isinstance(results, wavelink.Playable):
            return [results]

        tracks = getattr(results, "tracks", None)
        if isinstance(tracks, list):
            return tracks

        try:
            return list(results)
        except TypeError:
            return []

    async def _ytdlp_search_candidates(self, query: str) -> List[dict]:
        """Cheap flat search (no format resolution) returning candidate metadata."""

        def _run() -> List[dict]:
            ydl_opts = {
                "quiet": True,
                "no_warnings": True,
                "skip_download": True,
                "socket_timeout": 10,
                "extract_flat": "in_playlist",
                "noplaylist": True,
                **YTDLP_AUTH_OPTS,
            }
            try:
                with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                    info = ydl.extract_info(query, download=False)
            except Exception:
                logger.debug("yt-dlp search failed for %s", query, exc_info=True)
                return []

            if not info:
                return []

            entries = info.get("entries")
            if entries is None:
                entries = [info]
            return [entry for entry in entries if entry]

        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, _run)

    async def _ytdlp_resolve_url(self, webpage_url: str) -> Optional[dict]:
        """Full extraction of one already-chosen video/track to get its direct stream URL.

        Lavalink's bundled YouTube/SoundCloud source managers get bot-walled by
        those platforms; yt-dlp's extractors are updated far more frequently, so
        we use it to get a direct, plain-http(s) media URL and hand that to
        Lavalink's generic http source instead.
        """

        def _run() -> Optional[dict]:
            ydl_opts = {
                # YouTube's SABR rollout now withholds direct URLs for audio-only
                # formats on most clients (yt-dlp/yt-dlp#12482), so pure "bestaudio"
                # frequently has nothing to select. Fall back to the best muxed
                # HTTP stream (video+audio) before giving up entirely — Lavalink's
                # http source only plays the audio track out of it anyway.
                "format": "bestaudio[protocol^=http]/best[protocol^=http]/bestaudio/best",
                "noplaylist": True,
                "quiet": True,
                "no_warnings": True,
                "skip_download": True,
                "socket_timeout": 10,
                **YTDLP_AUTH_OPTS,
            }
            try:
                with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                    info = ydl.extract_info(webpage_url, download=False)
            except Exception:
                logger.debug("yt-dlp resolve failed for %s", webpage_url, exc_info=True)
                return None

            if not info:
                return None

            if "entries" in info:
                entries = [entry for entry in info["entries"] if entry]
                if not entries:
                    return None
                info = entries[0]

            url = info.get("url")
            if not url:
                return None

            return {
                "url": url,
                "title": info.get("title") or "Unknown title",
                "author": info.get("uploader") or info.get("channel") or "Unknown artist",
                "webpage_url": info.get("webpage_url"),
            }

        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, _run)

    def _score_ytdlp_candidate(
        self,
        candidate: dict,
        query: str,
        expected_author: Optional[str] = None,
        expected_duration_ms: Optional[int] = None,
    ) -> int:
        title_lower = (candidate.get("title") or "").lower()
        query_lower = (query or "").lower()

        score = 0
        for keyword in YTDLP_JUNK_TITLE_KEYWORDS:
            if keyword in title_lower and keyword not in query_lower:
                score -= 50

        if "official" in title_lower:
            score += 15
        if "audio" in title_lower:
            score += 5
        if "lyric" in title_lower:
            score += 3

        if expected_author:
            author_lower = expected_author.lower()
            uploader_lower = (candidate.get("uploader") or candidate.get("channel") or "").lower()
            if author_lower and (author_lower in uploader_lower or author_lower in title_lower):
                score += 20

        if expected_duration_ms:
            candidate_duration = candidate.get("duration")
            if isinstance(candidate_duration, (int, float)) and candidate_duration > 0:
                diff_seconds = abs(candidate_duration - (expected_duration_ms / 1000))
                if diff_seconds <= 3:
                    score += 20
                elif diff_seconds <= 10:
                    score += 5
                elif diff_seconds <= 20:
                    score -= 20
                else:
                    score -= 60

        return score

    async def _ytdlp_resolve_track(
        self,
        query: str,
        expected_author: Optional[str] = None,
        expected_duration_ms: Optional[int] = None,
        prefixes: Tuple[str, ...] = ("ytsearch8:", "scsearch8:"),
    ) -> List[wavelink.Playable]:
        """Try to resolve a query to a single playable track via yt-dlp."""
        normalized = (query or "").strip()
        if not normalized:
            return []

        webpage_urls: List[str] = []

        if re.match(r"^https?://", normalized, flags=re.IGNORECASE):
            webpage_urls.append(normalized)
        else:
            for prefix in prefixes:
                candidates = await self._ytdlp_search_candidates(f"{prefix}{normalized}")
                if not candidates:
                    continue

                candidates.sort(
                    key=lambda candidate: self._score_ytdlp_candidate(
                        candidate, normalized, expected_author, expected_duration_ms
                    ),
                    reverse=True,
                )
                # Try several ranked candidates from this source before falling back to
                # the next source entirely — a single blocked/unavailable video shouldn't
                # bump us straight to a worse match elsewhere.
                for candidate in candidates[:3]:
                    webpage_url = candidate.get("webpage_url") or candidate.get("url")
                    if webpage_url:
                        webpage_urls.append(webpage_url)

        for webpage_url in webpage_urls:
            result = await self._ytdlp_resolve_url(webpage_url)
            if not result:
                continue

            try:
                tracks = await self._search_with_timeout(
                    result["url"], None, timeout=min(self.search_timeout, 10.0)
                )
            except Exception:
                continue

            if not tracks:
                continue

            track = tracks[0]
            track._title = result["title"]
            track._author = result["author"]
            if result.get("webpage_url"):
                track._uri = result["webpage_url"]
            return [track]

        return []

    async def _native_youtube_search(
        self,
        query: str,
        expected_author: Optional[str] = None,
        expected_duration_ms: Optional[int] = None,
    ) -> List[wavelink.Playable]:
        """Search YouTube via Lavalink's own (OAuth-authenticated) source manager.

        This is independent of yt-dlp — different code, different requests, so it
        can succeed even while yt-dlp itself is rate-limited (or vice versa).
        """
        try:
            tracks = await self._search_with_timeout(
                query, wavelink.TrackSource.YouTube, timeout=min(self.search_timeout, 8.0)
            )
        except Exception:
            return []

        if not tracks:
            return []

        def _as_candidate(track: wavelink.Playable) -> dict:
            return {
                "title": getattr(track, "title", "") or "",
                "uploader": getattr(track, "author", "") or "",
                "duration": (getattr(track, "length", 0) or 0) / 1000,
            }

        ranked = sorted(
            tracks[:8],
            key=lambda track: self._score_ytdlp_candidate(
                _as_candidate(track), query, expected_author, expected_duration_ms
            ),
            reverse=True,
        )
        return [ranked[0]]

    async def _resolve_best_track(
        self,
        query: str,
        expected_author: Optional[str] = None,
        expected_duration_ms: Optional[int] = None,
    ) -> List[wavelink.Playable]:
        """Resolve a query to the single best-matching track.

        Order matters: prefer YouTube (via yt-dlp, then Lavalink's own OAuth-backed
        source as an independent fallback) before ever settling for a SoundCloud
        result, since SoundCloud frequently only has covers/remixes/edits for a
        given song rather than the original.
        """
        normalized = (query or "").strip()
        if not normalized:
            return []

        if re.match(r"^https?://", normalized, flags=re.IGNORECASE):
            return await self._ytdlp_resolve_track(normalized, expected_author, expected_duration_ms)

        tracks = await self._ytdlp_resolve_track(
            normalized, expected_author, expected_duration_ms, prefixes=("ytsearch8:",)
        )
        if tracks:
            return tracks

        tracks = await self._native_youtube_search(normalized, expected_author, expected_duration_ms)
        if tracks:
            return tracks

        tracks = await self._ytdlp_resolve_track(
            normalized, expected_author, expected_duration_ms, prefixes=("scsearch8:",)
        )
        if tracks:
            return tracks

        return []

    async def _load_tracks_for_query(self, query: str) -> Tuple[List[wavelink.Playable], str, bool, int]:
        resolved_query = query

        if self._is_spotify_playlist_url(query) or self._is_spotify_album_url(query):
            # First try direct URL loading through Lavalink (works when plugins support Spotify).
            direct_tracks = await self._try_direct_playlist_load(query)
            if direct_tracks:
                return direct_tracks, resolved_query, True, len(direct_tracks)

            # Fallback to metadata extraction + per-track search.
            normalized_query = self._normalize_spotify_collection_url(query)
            tracks, requested_count = await self._search_spotify_playlist(normalized_query)
            if tracks:
                return tracks, resolved_query, True, requested_count

            # Final fallback: retry direct loading with normalized URL.
            if normalized_query != query:
                direct_tracks = await self._try_direct_playlist_load(normalized_query)
                if direct_tracks:
                    return direct_tracks, resolved_query, True, len(direct_tracks)

            return [], resolved_query, True, requested_count

        if self._is_spotify_url(query):
            tracks = await self._search_spotify_track(query)
            return tracks[:1], resolved_query, False, 1
        else:
            if self._is_youtube_playlist_url(query):
                normalized_query = self._normalize_youtube_playlist_url(query)
                playlist_tracks = await self._try_direct_playlist_load(normalized_query)
                return playlist_tracks, resolved_query, True, len(playlist_tracks)

            ytdlp_tracks = await self._resolve_best_track(query)
            if ytdlp_tracks:
                return ytdlp_tracks, resolved_query, False, 1

            resolved_query, source = await self._resolve_query(query)
            tracks = await self._search_with_timeout(resolved_query, source)
            return tracks[:1], resolved_query, False, 1

    async def _fetch_spotify_playlist_items(self, query: str) -> List[Tuple[str, str]]:
        resource = ""
        if self._is_spotify_playlist_url(query):
            resource = "playlist"
        elif self._is_spotify_album_url(query):
            resource = "album"

        if not resource:
            return []

        resource_id = self._extract_spotify_resource_id(query, resource)
        if not resource_id:
            return []

        api_items = await self._fetch_spotify_collection_items_from_api(resource, resource_id)
        if api_items:
            return api_items

        timeout = aiohttp.ClientTimeout(total=10)
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Referer": "https://open.spotify.com/",
        }

        try:
            async with aiohttp.ClientSession(timeout=timeout, headers=headers) as session:
                items: List[Tuple[str, str]] = []

                embed_url = f"https://open.spotify.com/embed/{resource}/{resource_id}?utm_source=oembed"
                async with session.get(embed_url) as response:
                    if response.status == 200:
                        page_html = await response.text()
                    else:
                        page_html = ""

                if page_html:
                    next_data_match = re.search(
                        r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>',
                        page_html,
                        flags=re.IGNORECASE | re.DOTALL,
                    )
                    if next_data_match:
                        try:
                            payload = json.loads(html.unescape(next_data_match.group(1)))
                            entity = (
                                payload.get("props", {})
                                .get("pageProps", {})
                                .get("state", {})
                                .get("data", {})
                                .get("entity", {})
                            )
                            track_list = entity.get("trackList")
                            if isinstance(track_list, list):
                                for entry in track_list:
                                    if not isinstance(entry, dict):
                                        continue

                                    title = str(entry.get("title") or entry.get("name") or "").strip()
                                    author = self._clean_spotify_artist_text(entry.get("subtitle") or "")

                                    if not author:
                                        artists = entry.get("artists") if isinstance(entry.get("artists"), list) else []
                                        joined = ", ".join(
                                            str(artist.get("name") or "").strip()
                                            for artist in artists
                                            if isinstance(artist, dict) and str(artist.get("name") or "").strip()
                                        )
                                        author = self._clean_spotify_artist_text(joined)

                                    if title and author:
                                        items.append((title, author))

                                    if len(items) >= self.spotify_playlist_track_limit:
                                        break
                        except Exception:
                            logger.debug("Failed to parse Spotify embed track list for %s", query, exc_info=True)

                if items:
                    return items

                html_pairs = self._extract_spotify_embed_track_pairs(page_html)
                if html_pairs:
                    return html_pairs

                token = await self._get_spotify_access_token(session)
                if not token:
                    return []

                auth_headers = {"Authorization": f"Bearer {token}"}
                offset = 0

                while len(items) < self.spotify_playlist_track_limit:
                    params = {
                        "limit": min(100, self.spotify_playlist_track_limit - len(items)),
                        "offset": offset,
                        "market": "US",
                    }

                    if resource == "playlist":
                        tracks_url = f"https://api.spotify.com/v1/playlists/{resource_id}/tracks"
                    else:
                        tracks_url = f"https://api.spotify.com/v1/albums/{resource_id}/tracks"

                    async with session.get(tracks_url, params=params, headers=auth_headers) as track_resp:
                        if track_resp.status != 200:
                            break
                        payload = await track_resp.json()

                    page_items = payload.get("items") or []
                    if not page_items:
                        break

                    for row in page_items:
                        track = row.get("track") if resource == "playlist" and isinstance(row, dict) else row
                        if not isinstance(track, dict):
                            continue
                        if track.get("is_local"):
                            continue

                        title = str(track.get("name") or track.get("title") or "").strip()
                        artists = track.get("artists") if isinstance(track.get("artists"), list) else []
                        author = ", ".join(
                            str(artist.get("name") or "").strip()
                            for artist in artists
                            if isinstance(artist, dict) and str(artist.get("name") or "").strip()
                        )

                        if title:
                            items.append((title, author))

                        if len(items) >= self.spotify_playlist_track_limit:
                            break

                    if len(items) >= self.spotify_playlist_track_limit or not payload.get("next"):
                        break

                    offset += len(page_items)

                return items
        except Exception:
            logger.debug("Spotify playlist metadata lookup failed for %s", query, exc_info=True)
            return []

    async def _fetch_spotify_collection_items_from_api(self, resource: str, resource_id: str) -> List[Tuple[str, str]]:
        timeout = aiohttp.ClientTimeout(total=20)
        try:
            async with aiohttp.ClientSession(timeout=timeout) as session:
                token = await self._get_spotify_access_token(session)
                if not token:
                    return []

                headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
                items: List[Tuple[str, str]] = []
                offset = 0

                while len(items) < self.spotify_playlist_track_limit:
                    params = {
                        "limit": min(100, self.spotify_playlist_track_limit - len(items)),
                        "offset": offset,
                        "market": "US",
                    }
                    if resource == "playlist":
                        tracks_url = f"https://api.spotify.com/v1/playlists/{resource_id}/tracks"
                    elif resource == "album":
                        tracks_url = f"https://api.spotify.com/v1/albums/{resource_id}/tracks"
                    else:
                        return []

                    async with session.get(tracks_url, params=params, headers=headers) as response:
                        if response.status != 200:
                            body = await response.text()
                            if response.status == 404:
                                self._spotify_collection_api_404.add((resource, resource_id))
                                logger.debug(
                                    "Spotify %s API could not find %s. It may be private, personalized, removed, or region restricted. Body: %s",
                                    resource,
                                    resource_id,
                                    body[:300],
                                )
                            else:
                                logger.warning(
                                    "Spotify %s API returned status=%s for %s: %s",
                                    resource,
                                    response.status,
                                    resource_id,
                                    body[:300],
                                )
                            break
                        payload = await response.json()

                    page_items = payload.get("items") or []
                    if not page_items:
                        break

                    for row in page_items:
                        track = row.get("track") if resource == "playlist" and isinstance(row, dict) else row
                        if not isinstance(track, dict) or track.get("is_local"):
                            continue

                        title = str(track.get("name") or track.get("title") or "").strip()
                        artists = track.get("artists") if isinstance(track.get("artists"), list) else []
                        author = ", ".join(
                            str(artist.get("name") or "").strip()
                            for artist in artists
                            if isinstance(artist, dict) and str(artist.get("name") or "").strip()
                        )
                        if title:
                            items.append((title, author))
                        if len(items) >= self.spotify_playlist_track_limit:
                            break

                    if len(items) >= self.spotify_playlist_track_limit or not payload.get("next"):
                        break
                    offset += len(page_items)

                return items
        except Exception:
            logger.debug("Spotify %s API metadata lookup failed for %s", resource, resource_id, exc_info=True)
            return []

    async def _search_spotify_playlist(self, query: str) -> Tuple[List[wavelink.Playable], int]:
        playlist_items = await self._fetch_spotify_playlist_items(query)
        if not playlist_items:
            return [], 0

        limited_items = playlist_items[: self.spotify_playlist_track_limit]
        sem = asyncio.Semaphore(self.spotify_playlist_resolve_concurrency)

        async def _resolve(index: int, title: str, author: str):
            async with sem:
                tracks = await self._search_spotify_metadata(title, author)
                if not tracks:
                    tracks = await self._search_spotify_metadata_fast(title, author)
                if not tracks:
                    logger.debug("No playable match found for Spotify playlist item: %s - %s", author, title)
                    return index, None
                return index, tracks[0]

        tasks = [
            asyncio.create_task(_resolve(idx, title, author))
            for idx, (title, author) in enumerate(limited_items)
        ]

        resolved: List[Tuple[int, wavelink.Playable]] = []
        for task in asyncio.as_completed(tasks):
            try:
                idx, track = await task
            except Exception:
                continue

            if track is not None:
                resolved.append((idx, track))

            if len(resolved) >= self.max_playlist_tracks:
                break

        for task in tasks:
            if not task.done():
                task.cancel()

        resolved.sort(key=lambda item: item[0])
        matched_tracks: List[wavelink.Playable] = []
        seen = set()

        for _, candidate in resolved:
            track_uri = getattr(candidate, "uri", None) or getattr(candidate, "identifier", None)
            if track_uri and track_uri in seen:
                continue
            if track_uri:
                seen.add(track_uri)

            matched_tracks.append(candidate)
            if len(matched_tracks) >= self.max_playlist_tracks:
                break

        return matched_tracks, len(limited_items)

    async def _search_spotify_metadata(
        self, title: str, author: str, duration_ms: Optional[int] = None
    ) -> List[wavelink.Playable]:
        if not title:
            return []

        ytdlp_tracks = await self._resolve_best_track(
            f"{author} - {title}".strip(" -"), expected_author=author, expected_duration_ms=duration_ms
        )
        if ytdlp_tracks:
            return ytdlp_tracks

        sources: List[Optional[wavelink.TrackSource]] = [wavelink.TrackSource.SoundCloud]

        search_queries = [
            f'"{title}" "{author}"',
            f"{author} - {title}",
            f"{title} {author}",
        ]

        candidates: List[wavelink.Playable] = []
        seen_uris = set()

        for source in sources:
            for search_query in search_queries:
                try:
                    results = await self._search_with_timeout(search_query, source)
                except asyncio.TimeoutError:
                    logger.warning("Spotify fallback search timed out for %s", search_query)
                    continue
                except Exception:
                    logger.debug("Spotify fallback search failed for %s", search_query, exc_info=True)
                    continue

                for track in results[:5]:
                    track_uri = getattr(track, "uri", None) or getattr(track, "identifier", None)
                    if track_uri and track_uri in seen_uris:
                        continue
                    if track_uri:
                        seen_uris.add(track_uri)
                    candidates.append(track)

                if candidates:
                    break

        if not candidates:
            return []

        matched_candidates = [
            track for track in candidates if self._is_valid_spotify_match(track, title, author)
        ]
        if not matched_candidates:
            candidates.sort(key=lambda track: self._score_track_match(track, title, author), reverse=True)
            return [candidates[0]]

        matched_candidates.sort(key=lambda track: self._score_track_match(track, title, author), reverse=True)
        return [matched_candidates[0]]

    async def _search_spotify_metadata_fast(self, title: str, author: str) -> List[wavelink.Playable]:
        if not title or not author:
            return []

        ytdlp_tracks = await self._resolve_best_track(f"{author} - {title}", expected_author=author)
        if ytdlp_tracks:
            return ytdlp_tracks

        search_queries = [
            f'"{title}" "{author}"',
            f"{author} - {title}",
            f"{title} {author}",
        ]

        sources: List[Optional[wavelink.TrackSource]] = [wavelink.TrackSource.SoundCloud, None]

        candidates: List[wavelink.Playable] = []
        seen = set()
        for source in sources:
            for query in search_queries:
                try:
                    results = await self._search_with_timeout(query, source, timeout=min(self.search_timeout, 6.0))
                except asyncio.TimeoutError:
                    continue
                except Exception:
                    logger.debug("Fast Spotify playlist search failed for %s", query, exc_info=True)
                    continue

                for candidate in results[:5]:
                    track_uri = getattr(candidate, "uri", None) or getattr(candidate, "identifier", None)
                    dedupe_key = track_uri or f"{getattr(candidate, 'title', '')}|{getattr(candidate, 'author', '')}"
                    if dedupe_key in seen:
                        continue
                    seen.add(dedupe_key)
                    candidates.append(candidate)

            if candidates:
                break

        if not candidates:
            return []

        strict_matches = [
            track for track in candidates
            if self._title_matches(track, title) and self._author_matches(track, author)
        ]
        if strict_matches:
            strict_matches.sort(key=lambda track: self._score_track_match(track, title, author), reverse=True)
            return [strict_matches[0]]

        candidates.sort(key=lambda track: self._score_track_match(track, title, author), reverse=True)
        return [candidates[0]]

    async def _search_spotify_track(self, query: str) -> List[wavelink.Playable]:
        metadata = await self._get_spotify_track_metadata(query)
        if not metadata:
            return []

        title, author, duration_ms = metadata
        logger.debug("Resolved Spotify URL to metadata: %s - %s", author, title)

        matched_tracks = await self._search_spotify_metadata(title, author, duration_ms)
        if not matched_tracks:
            logger.warning(
                "Spotify fallback found no candidate matching both title and artist for %s - %s",
                author,
                title,
            )
            return []

        best_track = matched_tracks[0]
        logger.debug(
            "Spotify fallback selected track=%s author=%s for requested=%s - %s",
            getattr(best_track, "title", ""),
            getattr(best_track, "author", ""),
            author,
            title,
        )
        return [best_track]


    async def _resolve_query(self, query: str) -> tuple[str, Optional[wavelink.TrackSource]]:
        query = (query or "").strip()

        if self._is_spotify_url(query):
            metadata = await self._get_spotify_track_metadata(query)
            if metadata:
                title, author, _duration_ms = metadata
                resolved = f'"{title}" "{author}"'
                logger.debug("Resolved Spotify URL to search query: %s", resolved)
                return resolved, wavelink.TrackSource.SoundCloud
            return query, None

        if re.match(r"^https?://", query, flags=re.IGNORECASE):
            return query, None

        return query, wavelink.TrackSource.SoundCloud

    def _node_is_connected(self) -> bool:
        try:
            node = wavelink.Pool.get_node()
            status = str(getattr(node, "status", "")).upper()
            return "CONNECTED" in status or status == ""
        except Exception:
            return False

    async def _lavalink_server_reachable(self) -> bool:
        try:
            reader, writer = await asyncio.wait_for(
                asyncio.open_connection(self.lavalink_host, self.lavalink_port),
                timeout=1.0,
            )
            writer.close()
            await writer.wait_closed()
            return True
        except Exception:
            return False

    async def _connect_node_when_ready(self) -> None:
        try:
            await self.bot.wait_until_ready()

            if self.startup_connect_initial_delay:
                await asyncio.sleep(self.startup_connect_initial_delay)

            for attempt in range(1, self.startup_connect_max_attempts + 1):
                if await self.ensure_node_connected():
                    if self.resume_on_startup:
                        await self._restore_persisted_sessions()
                    return

                if attempt < self.startup_connect_max_attempts:
                    await asyncio.sleep(self.startup_connect_retry_delay)
        except asyncio.CancelledError:
            return
        except Exception:
            logger.exception("Deferred Lavalink startup connect failed")

    async def ensure_node_connected(self) -> bool:
        if not self.lavalink_enabled:
            return False

        if self._node_is_connected():
            return True

        async with self._node_connect_lock:
            if self._node_is_connected():
                return True

            if not await self._lavalink_server_reachable():
                logger.error(
                    "Lavalink server is not reachable at %s:%s. Start Lavalink before using music commands.",
                    self.lavalink_host,
                    self.lavalink_port,
                )
                return False

            scheme = "https" if self.lavalink_secure else "http"
            uri = f"{scheme}://{self.lavalink_host}:{self.lavalink_port}"

            try:
                node = wavelink.Node(
                    uri=uri,
                    password=self.lavalink_password,
                    retries=0,
                )
                await wavelink.Pool.connect(nodes=[node], client=self.bot)
                logger.info("Connected to Lavalink node at %s", uri)
                return True
            except Exception as exc:
                logger.exception("Failed to connect Lavalink node at %s", uri)
                return False

    def get_queue(self, guild_id: int) -> MusicQueue:
        if guild_id not in self.queues:
            self.queues[guild_id] = MusicQueue()
        return self.queues[guild_id]

    async def _normalize_player_volume(self, player: LavalinkPlayer, *, force_default: bool = False) -> int:
        current_volume = int(getattr(player, "volume", self.default_volume) or self.default_volume)

        if force_default:
            target_volume = self.default_volume
        else:
            target_volume = max(0, min(current_volume, self.max_volume))

        if current_volume != target_volume:
            await player.set_volume(target_volume)

        return target_volume

    async def get_player(self, ctx) -> Optional[LavalinkPlayer]:
        if not ctx.author.voice or not ctx.author.voice.channel:
            return None

        if not await self.ensure_node_connected():
            await ctx.send("❌ Lavalink is not connected. Start the Lavalink server and try again.")
            return None

        player = self._get_existing_player(ctx.guild)

        if not player:
            player = await ctx.author.voice.channel.connect(cls=LavalinkPlayer)
            await self._normalize_player_volume(player, force_default=True)
        elif getattr(player, "channel", None) != ctx.author.voice.channel:
            await player.move_to(ctx.author.voice.channel)
            await self._normalize_player_volume(player)

        return player

    async def _get_player_for_member(self, member: discord.Member) -> Optional[LavalinkPlayer]:
        voice_channel = getattr(getattr(member, "voice", None), "channel", None)
        if not voice_channel:
            return None

        if not await self.ensure_node_connected():
            return None

        player = self._get_existing_player(member.guild)

        if not player:
            player = await voice_channel.connect(cls=LavalinkPlayer)
            await self._normalize_player_volume(player, force_default=True)
        elif getattr(player, "channel", None) != voice_channel:
            await player.move_to(voice_channel)
            await self._normalize_player_volume(player)

        return player

    async def _queue_query(
        self,
        requester: discord.Member,
        query: str,
    ) -> Tuple[List[Song], Optional[Song], Optional[str], Dict[str, object]]:
        voice_channel = getattr(getattr(requester, "voice", None), "channel", None)
        if not voice_channel:
            return [], None, "❌ Join a voice channel first.", {}

        try:
            tracks, resolved_query, is_playlist, requested_count = await self._load_tracks_for_query(query)
        except asyncio.TimeoutError:
            return [], None, "❌ Search timed out. Lavalink search is taking too long.", {}
        except Exception:
            logger.exception("Track search failed for query=%s resolved=%s", query, query)
            return [], None, "❌ Failed to search for that track.", {}

        if not tracks:
            if is_playlist:
                if self._is_spotify_playlist_url(query) or self._is_spotify_album_url(query):
                    if self._spotify_collection_api_returned_404(query):
                        return (
                            [],
                            None,
                            "❌ Spotify could not find that playlist/album through its public API. "
                            "This usually means it is private, personalized, removed, region restricted, "
                            "or one of Spotify's generated mixes/radio playlists. Try a public playlist/album or a regular Spotify track link.",
                            {},
                        )
                    return (
                        [],
                        None,
                        "❌ Could not load that Spotify playlist/album. "
                        "If you moved to a new PC, verify internet access and Lavalink source plugins, "
                        "and make sure the playlist/album is public (not private).",
                        {},
                    )

                if self._is_youtube_playlist_url(query):
                    return (
                        [],
                        None,
                        "❌ Could not load that YouTube playlist. "
                        "Try using a full playlist URL (`youtube.com/playlist?list=...`) and make sure Lavalink has a YouTube-capable source enabled.",
                        {},
                    )

            return [], None, "❌ No results found.", {}

        player = await self._get_player_for_member(requester)
        if not player:
            return [], None, "❌ Lavalink is not connected. Start the Lavalink server and try again.", {}

        queue = self.get_queue(requester.guild.id)
        selected_tracks = tracks[: self.max_playlist_tracks] if is_playlist else tracks[:1]
        added_songs: List[Song] = []

        for track in selected_tracks:
            song = Song(track, requester.id)
            queue.add(song)
            added_songs.append(song)

        if not added_songs:
            return [], None, "❌ No playable tracks found.", {}

        now_song = None
        if not player.playing and not player.paused:
            now_song = await self._play_next_track(player)

        self._schedule_state_persist()

        metadata: Dict[str, object] = {
            "is_playlist": is_playlist,
            "requested_count": requested_count,
            "matched_count": len(tracks),
            "queued_count": len(added_songs),
        }

        return added_songs, now_song, None, metadata

    def _format_clock(self, total_seconds: int) -> str:
        total_seconds = max(0, int(total_seconds))
        minutes, seconds = divmod(total_seconds, 60)
        hours, minutes = divmod(minutes, 60)
        if hours:
            return f"{hours}:{minutes:02d}:{seconds:02d}"
        return f"{minutes}:{seconds:02d}"

    def _build_seek_bar(self, position_ms: int, duration_ms: int, size: int = 16) -> str:
        if duration_ms <= 0:
            return "[ LIVE TRANSMISSION ]"

        clamped_position = max(0, min(position_ms, duration_ms))
        marker_index = min(size - 1, int((clamped_position / duration_ms) * (size - 1)))
        bar = []
        for index in range(size):
            if index < marker_index:
                bar.append("━")
            elif index == marker_index:
                bar.append("✦")
            else:
                bar.append("─")
        return f"╟{''.join(bar)}╢"

    def _get_track_progress(self, player: Optional[LavalinkPlayer], song: Optional[Song]) -> Tuple[int, int]:
        if not player or not song:
            return 0, 0

        duration_ms = int(getattr(song.track, "length", 0) or 0)
        position_ms = int(getattr(player, "position", 0) or 0)
        if duration_ms > 0:
            position_ms = max(0, min(position_ms, duration_ms))
        return position_ms, duration_ms

    async def _seek_player(self, player: LavalinkPlayer, offset_ms: int) -> None:
        if not player.guild:
            return

        queue = self.get_queue(player.guild.id)
        current = queue.current
        if not current:
            return

        duration_ms = int(getattr(current.track, "length", 0) or 0)
        if duration_ms <= 0:
            return

        current_position = int(getattr(player, "position", 0) or 0)
        new_position = max(0, min(current_position + offset_ms, duration_ms))
        await player.seek(new_position)

    async def _change_volume(self, player: LavalinkPlayer, delta: int) -> int:
        current_volume = int(getattr(player, "volume", self.default_volume) or self.default_volume)
        new_volume = max(0, min(current_volume + delta, self.max_volume))
        await player.set_volume(new_volume)
        self._schedule_state_persist()
        return new_volume

    async def _apply_lavalink_filter(self, player: LavalinkPlayer, filter_name: str) -> None:
        filter_data = self.audio_filters.get(filter_name, {}).get("lavalink", {})
        filters = wavelink.Filters()

        if "equalizer" in filter_data:
            filters.equalizer.set(bands=filter_data["equalizer"])
        if "timescale" in filter_data:
            ts = filter_data["timescale"]
            filters.timescale.set(speed=ts.get("speed", 1.0), pitch=ts.get("pitch", 1.0), rate=ts.get("rate", 1.0))
        if "rotation" in filter_data:
            filters.rotation.set(rotation_hz=filter_data["rotation"].get("rotationHz", 0.0))
        if "karaoke" in filter_data:
            k = filter_data["karaoke"]
            filters.karaoke.set(level=k.get("level", 1.0), mono_level=k.get("monoLevel", 1.0), filter_band=k.get("filterBand", 220.0), filter_width=k.get("filterWidth", 100.0))
        if "lowPass" in filter_data:
            filters.low_pass.set(smoothing=filter_data["lowPass"].get("smoothing", 20.0))

        await player.set_filters(filters)
        self._schedule_state_persist()

    def _build_queue_embed(self, guild_id: int) -> Optional[discord.Embed]:
        queue = self.get_queue(guild_id)

        if not queue.current and not queue.queue:
            return None

        desc = ""

        if queue.current:
            desc += f"🚀 **Now Traversing:** {queue.current.title}\n"
            desc += f"🌠 {queue.current.author} • ⏱️ {queue.current.format_duration()}\n\n"

        for i, song in enumerate(queue.queue[:10], 1):
            desc += f"{i}. {song.title}\n"

        embed = discord.Embed(title="🌌 Queue Manifest", description=desc, color=discord.Color.from_rgb(56, 189, 248))
        embed.set_footer(text=f"Orbit loop: {queue.loop_mode} • Incoming tracks: {len(queue.queue)}")
        return embed

    def _build_library_embed(self, user: discord.abc.User, entries: List[dict]) -> discord.Embed:
        used, limit = self._get_user_library_usage(user.id)
        embed = discord.Embed(
            title="🎼 Personal Music Library",
            color=discord.Color.from_rgb(16, 185, 129),
            description=f"Saved items for {user.mention}\nSlots used: **{used}/{limit}**",
        )

        if not entries:
            embed.description = (
                f"{user.mention} has no saved items yet.\n"
                "Use `library add <name> <query/url>` or `library add <name>` while a song is playing."
            )
            return embed

        lines = []
        for index, entry in enumerate(entries[:15], 1):
            name = str(entry.get("name") or "Unnamed")
            display = str(entry.get("display") or entry.get("query") or "Unknown")
            lines.append(f"{index}. **{name}**\n{display[:140]}")

        embed.description = "\n\n".join(lines)
        embed.set_footer(text=f"Total saved items: {len(entries)}/{limit} • Load with: library load <name>")
        return embed

    def _build_library_slots_embed(self, user: discord.abc.User, summary: dict) -> discord.Embed:
        embed = discord.Embed(
            title="🎟️ Library Capacity",
            color=discord.Color.from_rgb(14, 165, 233),
            description=f"Capacity details for {user.mention}",
        )
        embed.add_field(name="Used", value=str(int(summary.get("used", 0))), inline=True)
        embed.add_field(name="Total Slots", value=str(int(summary.get("limit", 0))), inline=True)
        embed.add_field(name="Base Slots", value=str(int(summary.get("base_limit", 0))), inline=True)
        embed.add_field(name="Bonus Slots", value=str(int(summary.get("extra_entries", 0))), inline=True)
        redeemed_codes = list(summary.get("redeemed_codes", []))
        embed.add_field(name="Redeemed Codes", value=str(len(redeemed_codes)), inline=True)
        embed.add_field(name="Free Slots", value=str(max(0, int(summary.get("limit", 0)) - int(summary.get("used", 0)))), inline=True)
        if redeemed_codes:
            preview = "\n".join(redeemed_codes[-5:])
            embed.add_field(name="Recent Codes", value=preview, inline=False)
        return embed

    def _build_library_code_info_embed(self, code_info: dict) -> discord.Embed:
        code = str(code_info.get("code") or "Unknown")
        redeemed_by = code_info.get("redeemed_by")
        revoked = bool(code_info.get("revoked"))
        status = "Revoked" if revoked else ("Redeemed" if redeemed_by else "Available")
        color = discord.Color.red() if revoked else (discord.Color.gold() if redeemed_by else discord.Color.green())

        embed = discord.Embed(title="🎫 Library Upgrade Code", color=color, description=code)
        embed.add_field(name="Bonus Slots", value=str(int(code_info.get("bonus_entries", 0) or 0)), inline=True)
        embed.add_field(name="Status", value=status, inline=True)
        embed.add_field(name="Created By", value=f"<@{int(code_info.get('created_by', 0) or 0)}>", inline=True)
        embed.add_field(name="Created At", value=str(code_info.get("created_at") or "Unknown"), inline=False)
        if redeemed_by:
            embed.add_field(name="Redeemed By", value=f"<@{int(redeemed_by)}>", inline=True)
            embed.add_field(name="Redeemed At", value=str(code_info.get("redeemed_at") or "Unknown"), inline=True)
        return embed

    def _build_controller_embed(self, guild: discord.Guild) -> discord.Embed:
        queue = self.get_queue(guild.id)
        player = self._get_existing_player(guild)
        current = queue.current

        if player and player.paused:
            status = "Paused"
            color = discord.Color.from_rgb(245, 158, 11)
        elif player and player.playing:
            status = "Playing"
            color = discord.Color.from_rgb(56, 189, 248)
        else:
            status = "Idle"
            color = discord.Color.from_rgb(30, 41, 59)

        embed = discord.Embed(title="🌌 Galactic Music Controller", color=color)
        embed.set_footer(text="Galiximix Deep Space Radio")

        if not current:
            active_filter = self.active_filters.get(guild.id, "None")
            embed.description = "No active signal detected. Queue a song to begin transmission."
            embed.add_field(name="📡 Queue", value=str(len(queue.queue)), inline=True)
            embed.add_field(name="🔁 Orbit", value=queue.loop_mode, inline=True)
            embed.add_field(name="🧪 Nebula FX", value=active_filter, inline=True)
            return embed

        track_uri = getattr(current.track, "uri", None)
        track_title = f"[{current.title}]({track_uri})" if track_uri else current.title
        position_ms, duration_ms = self._get_track_progress(player, current)
        progress_bar = self._build_seek_bar(position_ms, duration_ms)
        volume = int(getattr(player, "volume", 100) or 100) if player else 100
        active_filter = self.active_filters.get(guild.id, "None")
        embed.description = f"🚀 **Now Traversing**\n{track_title}\n🌠 **Artist:** {current.author}"
        artwork = getattr(current.track, "artwork", None)
        if artwork:
            embed.set_thumbnail(url=artwork)
        embed.add_field(name="🛰️ Status", value=status, inline=True)
        embed.add_field(name="⏱️ Duration", value=current.format_duration(), inline=True)
        embed.add_field(name="📡 Queued", value=str(len(queue.queue)), inline=True)
        embed.add_field(name="🔊 Volume", value=f"{volume}%", inline=True)
        embed.add_field(name="🔁 Orbit", value=queue.loop_mode, inline=True)
        embed.add_field(name="🧪 Nebula FX", value=active_filter, inline=True)
        embed.add_field(name="🧑‍🚀 Requested By", value=f"<@{current.requester}>", inline=True)
        embed.add_field(
            name="🪐 Stardrive Progress",
            value=f"{progress_bar}\n{self._format_clock(position_ms // 1000)} / {self._format_clock(duration_ms // 1000)}",
            inline=False,
        )

        if queue.queue:
            upcoming = "\n".join(f"{index}. {song.title}" for index, song in enumerate(queue.queue[:3], 1))
            embed.add_field(name="🌠 Up Next", value=upcoming, inline=False)

        return embed

    def _sync_controller_update_task(self, guild_id: int) -> None:
        task = self.controller_update_tasks.get(guild_id)
        guild = self.bot.get_guild(guild_id)
        queue = self.get_queue(guild_id)
        player = self._get_existing_player(guild) if guild else None
        message = self.controller_messages.get(guild_id)
        should_run = bool(guild and message and queue.current and player and player.playing and not player.paused)

        if should_run:
            if not task or task.done():
                self.controller_update_tasks[guild_id] = asyncio.create_task(self._controller_update_loop(guild_id))
            return

        if task and not task.done():
            task.cancel()
        self.controller_update_tasks.pop(guild_id, None)

    async def _controller_update_loop(self, guild_id: int) -> None:
        try:
            while True:
                await asyncio.sleep(5)
                guild = self.bot.get_guild(guild_id)
                if not guild:
                    break

                queue = self.get_queue(guild_id)
                player = self._get_existing_player(guild)
                if not queue.current or not player or not player.playing or player.paused:
                    break

                await self._refresh_controller(guild, manage_update_task=False)
        except asyncio.CancelledError:
            return
        finally:
            active_task = self.controller_update_tasks.get(guild_id)
            if active_task is asyncio.current_task():
                self.controller_update_tasks.pop(guild_id, None)

    async def _refresh_controller(
        self,
        guild: Optional[discord.Guild],
        channel: Optional[discord.abc.Messageable] = None,
        *,
        manage_update_task: bool = True,
    ) -> None:
        if guild is None:
            return

        embed = self._build_controller_embed(guild)
        view = MusicControllerView(self, guild.id)
        queue = self.get_queue(guild.id)

        if not queue.current:
            for item in view.children:
                if getattr(item, "custom_id", "") != "music:play_song":
                    item.disabled = True

        message = self.controller_messages.get(guild.id)
        if message:
            try:
                await message.edit(embed=embed, view=view)
                return
            except (discord.NotFound, discord.Forbidden):
                self.controller_messages.pop(guild.id, None)
            except discord.HTTPException:
                logger.debug("Failed to update music controller for guild %s", guild.id, exc_info=True)

        if channel and queue.current:
            try:
                controller_message = await channel.send(embed=embed, view=view)
                self.controller_messages[guild.id] = controller_message
            except discord.HTTPException:
                logger.debug("Failed to create music controller for guild %s", guild.id, exc_info=True)

        if manage_update_task:
            self._sync_controller_update_task(guild.id)

    async def _play_next_track(
        self,
        player: LavalinkPlayer,
        *,
        ignore_song_loop: bool = False,
    ) -> Optional[Song]:
        if not player.guild:
            return None

        queue = self.get_queue(player.guild.id)
        next_song = queue.next(ignore_song_loop=ignore_song_loop)

        if next_song:
            await self._normalize_player_volume(player)
            await player.play(next_song.track)

        self._schedule_state_persist()

        return next_song

    async def _skip_current_track(self, player: LavalinkPlayer) -> Optional[Song]:
        await player.stop()
        return await self._play_next_track(player, ignore_song_loop=True)

    async def _play_previous_track(self, player: LavalinkPlayer) -> Optional[Song]:
        if not player.guild:
            return None

        queue = self.get_queue(player.guild.id)
        prev_song = queue.prev()
        if not prev_song:
            return None

        await player.stop()
        await player.play(prev_song.track)
        self._schedule_state_persist()
        return prev_song

    # ---------- EVENTS ----------

    @commands.Cog.listener()
    async def on_wavelink_track_end(self, payload):
        player = getattr(payload, "player", None)
        reason = str(getattr(payload, "reason", "")).lower()

        if not player or not getattr(player, "guild", None):
            return

        queue = self.get_queue(player.guild.id)

        # Advance on normal finish OR load failure (skip broken tracks rather than stopping)
        if "finished" not in reason and "load" not in reason and "failed" not in reason:
            return

        next_song = await self._play_next_track(player)
        if not next_song and queue.current is None:
            await self._refresh_controller(player.guild)
            return

        await self._refresh_controller(player.guild)

    @commands.Cog.listener()
    async def on_wavelink_track_exception(self, payload):
        """Skip tracks that Lavalink throws an exception on instead of stopping the queue."""
        player = getattr(payload, "player", None)
        if not player or not getattr(player, "guild", None):
            return
        logger.warning("Track exception on guild %s — skipping to next track", player.guild.id)
        await self._play_next_track(player)
        await self._refresh_controller(player.guild)

    @commands.Cog.listener()
    async def on_wavelink_track_stuck(self, payload):
        """Skip tracks that get stuck instead of stopping the queue."""
        player = getattr(payload, "player", None)
        if not player or not getattr(player, "guild", None):
            return
        logger.warning("Track stuck on guild %s — skipping to next track", player.guild.id)
        await player.stop()
        await self._play_next_track(player)
        await self._refresh_controller(player.guild)

    @commands.Cog.listener()
    async def on_disconnect(self):
        # If gateway drops during shutdown, ensure Lavalink players are terminated.
        try:
            await self._shutdown_all_players()
        except Exception:
            logger.debug("Failed shutdown cleanup in on_disconnect", exc_info=True)

    # ---------- COMMANDS ----------

    @commands.command(name="play", aliases=["p"])
    async def play(self, ctx, *, query: str):
        if not ctx.author.voice:
            return await ctx.send("❌ Join a voice channel first.")

        songs, now_song, error, metadata = await self._queue_query(ctx.author, query)
        if error:
            return await ctx.send(error)

        await self._refresh_controller(ctx.guild, ctx.channel)

    @commands.group(name="library", aliases=["lib"], invoke_without_command=True)
    async def library(self, ctx):
        entries = await self._list_user_library_entries(ctx.author.id)
        await ctx.send(embed=self._build_library_embed(ctx.author, entries))

    @library.command(name="add", aliases=["save"])
    async def library_add(self, ctx, name: str, *, query: Optional[str] = None):
        active_song = self.get_queue(ctx.guild.id).current if ctx.guild else None
        resolved_query = str(query).strip() if query is not None else ""

        if not resolved_query:
            resolved_query = self._make_library_query_from_song(active_song) or ""

        success, message = await self._save_user_library_entry(
            ctx.author.id,
            name,
            resolved_query,
            song=active_song,
        )
        await ctx.send(message)

    @library.command(name="load", aliases=["play"])
    async def library_load(self, ctx, *, name: str):
        if not ctx.author.voice:
            return await ctx.send("❌ Join a voice channel first.")

        entry = await self._get_user_library_entry(ctx.author.id, name)
        if not entry:
            return await ctx.send(f"❌ No saved item named **{name.strip()}**.")

        query = str(entry.get("query") or "").strip()
        if not query:
            return await ctx.send("❌ That saved item is empty.")

        songs, now_song, error, metadata = await self._queue_query(ctx.author, query)
        if error:
            return await ctx.send(error)

        await self._refresh_controller(ctx.guild, ctx.channel)

    @library.command(name="remove", aliases=["delete", "del"])
    async def library_remove(self, ctx, *, name: str):
        success, message = await self._remove_user_library_entry(ctx.author.id, name)
        await ctx.send(message)

    @library.command(name="list")
    async def library_list(self, ctx):
        entries = await self._list_user_library_entries(ctx.author.id)
        await ctx.send(embed=self._build_library_embed(ctx.author, entries))

    @library.command(name="slots", aliases=["capacity", "space"])
    async def library_slots(self, ctx):
        summary = await self._get_user_library_entitlement_summary(ctx.author.id)
        await ctx.send(embed=self._build_library_slots_embed(ctx.author, summary))

    @library.command(name="redeem")
    async def library_redeem(self, ctx, *, code: str):
        success, message = await self._redeem_library_code(ctx.author.id, code)
        await ctx.send(message)

    @commands.group(name="librarycode", aliases=["libcode"], invoke_without_command=True)
    @commands.is_owner()
    async def librarycode(self, ctx):
        await ctx.send("Usage: librarycode generate <bonus_slots> [quantity], librarycode info <code>, librarycode revoke <code>")

    @librarycode.command(name="generate", aliases=["create"])
    @commands.is_owner()
    async def librarycode_generate(self, ctx, bonus_slots: int, quantity: int = 1):
        if bonus_slots <= 0:
            return await ctx.send("❌ Bonus slots must be greater than 0.")

        quantity = max(1, min(quantity, 25))
        created_codes = await self._create_library_upgrade_codes(ctx.author.id, bonus_slots, quantity)
        code_lines = "\n".join(f"`{code}`" for code in created_codes)
        message = (
            f"Generated **{len(created_codes)}** library upgrade code(s) worth **{bonus_slots}** extra slots each.\n"
            f"{code_lines}"
        )

        try:
            await ctx.author.send(message)
            await ctx.send("✅ Generated the codes and sent them to your DMs.")
        except discord.HTTPException:
            await ctx.send(message)

    @librarycode.command(name="info")
    @commands.is_owner()
    async def librarycode_info(self, ctx, *, code: str):
        code_info = await self._get_library_code_info(code)
        if not code_info:
            return await ctx.send("❌ Code not found.")
        await ctx.send(embed=self._build_library_code_info_embed(code_info))

    @librarycode.command(name="revoke")
    @commands.is_owner()
    async def librarycode_revoke(self, ctx, *, code: str):
        success, message = await self._revoke_library_code(code)
        await ctx.send(message)

    @commands.command(name="skip")
    async def skip(self, ctx):
        player = self._get_existing_player(ctx.guild)

        if not player or (not player.playing and not player.paused):
            return await ctx.send("❌ Nothing playing.")

        next_song = await self._skip_current_track(player)
        if next_song:
            await ctx.send(f"⏭️ Skipped to: **{next_song.title}**")
        else:
            await ctx.send("⏭️ Skipped. Queue ended.")

        await self._refresh_controller(ctx.guild)

    @commands.command(name="stop")
    async def stop(self, ctx):
        player = self._get_existing_player(ctx.guild)
        queue = self.get_queue(ctx.guild.id)

        queue.clear()

        if player:
            await player.stop()
            await player.disconnect()

        self._schedule_state_persist()
        await ctx.send("⏹️ Stopped and cleared queue.")
        await self._refresh_controller(ctx.guild)

    @commands.command(name="pause")
    async def pause(self, ctx):
        player = self._get_existing_player(ctx.guild)

        if player and player.playing:
            await player.pause(True)
            self._schedule_state_persist()
            await ctx.send("⏸️ Paused.")
            await self._refresh_controller(ctx.guild)

    @commands.command(name="resume")
    async def resume(self, ctx):
        player = self._get_existing_player(ctx.guild)

        if player and player.paused:
            await player.pause(False)
            self._schedule_state_persist()
            await ctx.send("▶️ Resumed.")
            await self._refresh_controller(ctx.guild)

    @commands.command(name="volume")
    async def volume(self, ctx, volume: int):
        player = self._get_existing_player(ctx.guild)

        if not player:
            return

        volume = max(0, min(volume, self.max_volume))
        await player.set_volume(volume)

        self._schedule_state_persist()
        await ctx.send(f"🔊 Volume set to {volume}% (max {self.max_volume}%)")
        await self._refresh_controller(ctx.guild)

    @commands.command(name="queue", aliases=["q"])
    async def queue_cmd(self, ctx):
        embed = self._build_queue_embed(ctx.guild.id)
        if not embed:
            return await ctx.send("📭 Queue is empty.")

        await ctx.send(embed=embed)

    @commands.command(name="loop")
    async def loop(self, ctx, mode: str = None):
        queue = self.get_queue(ctx.guild.id)

        modes = ["off", "song", "queue"]

        if mode not in modes:
            return await ctx.send("Modes: off, song, queue")

        queue.loop_mode = mode
        self._schedule_state_persist()
        await ctx.send(f"🔁 Loop set to **{mode}**")
        await self._refresh_controller(ctx.guild)

    @commands.command(name="filter", aliases=["fx"])
    async def filter_cmd(self, ctx, *, name: str = None):
        if name is None:
            options = ", ".join(self.audio_filters.keys())
            return await ctx.send(f"🎛️ Available filters: {options}")

        matched = next((k for k in self.audio_filters if k.lower() == name.lower()), None)
        if not matched:
            options = ", ".join(self.audio_filters.keys())
            return await ctx.send(f"❌ Unknown filter. Options: {options}")

        player = self._get_existing_player(ctx.guild)
        if not player:
            return await ctx.send("❌ Nothing is playing.")

        self.active_filters[ctx.guild.id] = matched
        await self._apply_lavalink_filter(player, matched)
        await ctx.send(f"🎛️ Filter set to **{matched}**")
        await self._refresh_controller(ctx.guild)

    @commands.command(name="join")
    async def join(self, ctx):
        if not ctx.author.voice:
            return await ctx.send("❌ Join a VC first.")

        if not await self.ensure_node_connected():
            return await ctx.send("❌ Lavalink is not connected. Start the Lavalink server and try again.")

        existing = self._get_existing_player(ctx.guild)
        if existing:
            if getattr(existing, "channel", None) != ctx.author.voice.channel:
                await existing.move_to(ctx.author.voice.channel)
            return await ctx.send("✅ Joined.")

        await ctx.author.voice.channel.connect(cls=LavalinkPlayer)
        await ctx.send("✅ Joined.")

    @commands.slash_command(name="music", description="Open the music controller.")
    async def music_controller(self, ctx):
        await self._send_music_controller(ctx)

    @commands.command(name="music", aliases=["controller", "musiccontroller"])
    async def music_prefix_controller(self, ctx):
        await self._send_music_controller(ctx)

    async def _send_music_controller(self, ctx):
        embed = self._build_controller_embed(ctx.guild)
        view = MusicControllerView(self, ctx.guild.id)

        # Discard any stale tracked message so _refresh_controller will post fresh
        self.controller_messages.pop(ctx.guild.id, None)

        try:
            controller_message = await ctx.send(embed=embed, view=view)
            self.controller_messages[ctx.guild.id] = controller_message
        except discord.HTTPException:
            await ctx.send("❌ Failed to spawn controller.", ephemeral=True)
            return

        self._sync_controller_update_task(ctx.guild.id)

    @commands.command(name="leave")
    async def leave(self, ctx):
        player = self._get_existing_player(ctx.guild)

        if player:
            await player.disconnect()
            self._schedule_state_persist()
            await ctx.send("👋 Left VC.")
            await self._refresh_controller(ctx.guild)

# ================== SETUP ==================

def setup(bot):
    bot.add_cog(Music(bot))
