import disnake
from disnake.ext import commands
import asyncio
import os
import re
import time
import json
import edge_tts
import logging
from urllib.parse import urlparse

# Module logger setup
logger = logging.getLogger("galix.tts_helper")

# --- CONFIGURATION ---
HELPER_TOKEN = (os.getenv("HELPER_BOT_TOKEN") or "").strip() or None

DEFAULT_VOICE = "en-US-AriaNeural"
DEFAULT_RATE = "+0%"
DEFAULT_PITCH = "+0Hz"

VOICE_PRESETS = {
    "aria": "en-US-AriaNeural",       # US female (default)
    "guy": "en-US-GuyNeural",         # US male
    "jenny": "en-US-JennyNeural",     # US female, conversational
    "ryan": "en-GB-RyanNeural",       # UK male
    "sonia": "en-GB-SoniaNeural",     # UK female
    "natasha": "en-AU-NatashaNeural", # AU female
    "william": "en-AU-WilliamNeural", # AU male
}

RATE_RE = re.compile(r"^[+-]\d{1,3}%$")
PITCH_RE = re.compile(r"^[+-]\d{1,3}Hz$")

# Patterns for detecting GIF links, generic URLs, and custom emojis
GIF_URL_PATTERN = re.compile(
    r'https?://(?:'
    r'(?:[a-zA-Z0-9-]+\.)?(?:tenor\.com|tenor\.co|giphy\.com|gph\.is|redgifs\.com|gfycat\.com)(?:/[^\s<>"]*)?|'
    r'[^\s<>"]+\.(?:gif|gifv)(?:\?[^\s<>"]*)?|'
    r'[^\s<>"]+(?:[?&](?:format|mime|ext)=(?:gif|image%2Fgif))[^\s<>"]*'
    r')',
    re.IGNORECASE
)

URL_PATTERN = re.compile(r'https?://[^\s<>"]+', re.IGNORECASE)
EMOJI_PATTERN = re.compile(r'<a?:([a-zA-Z0-9_]+):[0-9]+>')

DOMAIN_NAMES = {
    "youtube.com": "a YouTube link",
    "youtu.be": "a YouTube link",
    "x.com": "a Twitter link",
    "twitter.com": "a Twitter link",
    "reddit.com": "a Reddit link",
    "twitch.tv": "a Twitch link",
    "tiktok.com": "a TikTok link",
    "instagram.com": "an Instagram link",
    "spotify.com": "a Spotify link",
    "github.com": "a GitHub link",
    "soundcloud.com": "a SoundCloud link",
    "steamcommunity.com": "a Steam link",
    "steampowered.com": "a Steam link",
}


def get_url_label(url: str) -> str:
    """Returns a natural spoken label for a URL domain, e.g. 'a YouTube link'."""
    try:
        parsed = urlparse(url)
        netloc = (parsed.netloc or "").lower().split(":")[0]
        for domain, label in DOMAIN_NAMES.items():
            if netloc == domain or netloc.endswith("." + domain):
                return label
    except Exception:
        pass
    return "a link"


def clean_speech_text(raw_text: str) -> str:
    """Sanitizes text by replacing raw URLs, GIF links, and custom emojis with spoken words."""
    if not raw_text:
        return ""
    # 1. Custom emojis: <:pepe_dance:123> -> pepe dance
    text = EMOJI_PATTERN.sub(lambda m: m.group(1).replace("_", " "), raw_text)
    # 2. GIF URLs -> " a GIF "
    text = GIF_URL_PATTERN.sub(" a GIF ", text)
    # 3. Other URLs -> domain label or "a link"
    def replace_url(match):
        return f" {get_url_label(match.group(0))} "
    text = URL_PATTERN.sub(replace_url, text)
    return re.sub(r'\s+', ' ', text).strip()


def format_speech_message(author_name: str, raw_content: str, attachments=None, stickers=None, embeds=None) -> str:
    """Formats a full Discord chat message into natural, readable speech."""
    # 1. Stickers
    if stickers and not (raw_content or "").strip():
        names = [s.name for s in stickers if hasattr(s, "name") and s.name]
        if names:
            return f"{author_name} sent a sticker: {', '.join(names)}"
        return f"{author_name} sent a sticker"

    has_gif = False
    has_other_att = False

    # 2. Check attachments
    if attachments:
        for att in attachments:
            fname = (getattr(att, "filename", "") or "").lower()
            ctype = (getattr(att, "content_type", "") or "").lower()
            if fname.endswith((".gif", ".gifv")) or "image/gif" in ctype:
                has_gif = True
            else:
                has_other_att = True

    # 3. Check embeds for GIF indicators
    if embeds:
        for emb in embeds:
            if getattr(emb, "type", "") == "gifv":
                has_gif = True

    raw_text = raw_content or ""
    text = EMOJI_PATTERN.sub(lambda m: m.group(1).replace("_", " "), raw_text)

    # Detect if content contains GIF links
    if GIF_URL_PATTERN.search(text):
        has_gif = True

    text = GIF_URL_PATTERN.sub(" __GIF_TOKEN__ ", text)

    # Map other URLs to indexed tokens
    url_map = {}
    def replace_url(match):
        token = f"__URL_TOKEN_{len(url_map)}__"
        url_map[token] = get_url_label(match.group(0))
        return f" {token} "

    text = URL_PATTERN.sub(replace_url, text)
    text = re.sub(r'\s+', ' ', text).strip()

    tokens = text.split()

    # Case A: Message is purely a GIF (link or attachment)
    if (tokens and all(t == "__GIF_TOKEN__" for t in tokens)) or (not text and has_gif):
        return f"{author_name} sent a GIF"

    # Case B: Message is purely link(s)
    if tokens and all(t in url_map for t in tokens):
        if len(tokens) == 1:
            label = url_map[tokens[0]]
            return f"{author_name} sent {label}"
        else:
            return f"{author_name} sent links"

    # Case C: Pure other attachment (e.g. image, pdf, video)
    if not text and has_other_att:
        return f"{author_name} sent an attachment"

    # Case D: Mixed text with attachments
    if has_gif and "__GIF_TOKEN__" not in text:
        text = f"{text}, a GIF"
    elif has_other_att and not url_map and "__GIF_TOKEN__" not in text:
        text = f"{text}, an attachment"

    # Substitute tokens back into spoken prose
    text = text.replace("__GIF_TOKEN__", "a GIF")
    for token, label in url_map.items():
        text = text.replace(token, label)

    text = re.sub(r'\s+', ' ', text).strip()
    return f"{author_name} says: {text}"


class TTS(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.tts_path = "Servers/tts_cache"
        self.settings_path = "Global/user_voices.json"
        self.auto_channels = {}
        self.user_prefs = self.load_user_prefs()

        if not os.path.exists(self.tts_path):
            os.makedirs(self.tts_path)
        if not os.path.exists("Global"):
            os.makedirs("Global")

        intents = disnake.Intents.none()
        intents.guilds = True
        intents.voice_states = True
        self.helper = commands.Bot(
            command_prefix=commands.when_mentioned,
            intents=intents,
        )

        @self.helper.event
        async def on_ready():
            print(f"[OK] Helper Bot (Sub-Bot) is ONLINE as {self.helper.user}")

        if HELPER_TOKEN:
            self.bot.loop.create_task(self.start_helper())

    async def start_helper(self):
        try:
            await self.helper.start(HELPER_TOKEN)
        except Exception as e:
            logger.error(f"Failed to start Helper Bot: {e}")

    def load_user_prefs(self):
        if os.path.exists(self.settings_path):
            with open(self.settings_path, "r") as f:
                try:
                    return json.load(f)
                except Exception:
                    return {}
        return {}

    def save_user_prefs(self):
        with open(self.settings_path, "w") as f:
            json.dump(self.user_prefs, f, indent=4)

    async def cleanup_file(self, file_path: str):
        await asyncio.sleep(12)
        if os.path.exists(file_path):
            try:
                os.remove(file_path)
            except Exception:
                pass

    async def _send_feedback(self, target, message: str):
        """Sends feedback message to a ctx, interaction, or channel."""
        try:
            if isinstance(target, disnake.ApplicationCommandInteraction):
                if target.response.is_done():
                    await target.followup.send(message, ephemeral=True)
                else:
                    await target.response.send_message(message, ephemeral=True)
            elif isinstance(target, commands.Context):
                await target.send(message, delete_after=10)
            elif isinstance(target, (disnake.TextChannel, disnake.Thread)):
                await target.send(message, delete_after=10)
        except Exception:
            pass

    async def helper_speak(self, guild_id: int, channel_id: int, text: str, user_id: int, feedback_target=None):
        if not text or not text.strip():
            return
        # Clean URLs, emojis, and GIF links to ensure no raw links are spoken
        clean_text = clean_speech_text(text.strip())
        if not clean_text:
            return
        if len(clean_text) > 500:
            clean_text = clean_text[:500] + "..."

        target_bot = None
        target_guild = None

        # Prefer helper sub-bot if available and in the guild
        if self.helper and self.helper.is_ready():
            helper_guild = self.helper.get_guild(guild_id)
            if not helper_guild:
                try:
                    helper_guild = await self.helper.fetch_guild(guild_id)
                except Exception:
                    helper_guild = None
            if helper_guild:
                target_bot = self.helper
                target_guild = helper_guild

        # Graceful fallback to main bot if helper bot is offline or not invited to this guild
        if not target_bot or not target_guild:
            main_guild = self.bot.get_guild(guild_id)
            if not main_guild:
                try:
                    main_guild = await self.bot.fetch_guild(guild_id)
                except Exception:
                    main_guild = None
            if main_guild:
                target_bot = self.bot
                target_guild = main_guild

        if not target_bot or not target_guild:
            logger.error(f"TTS: Neither helper bot nor main bot could access guild {guild_id}")
            if feedback_target:
                await self._send_feedback(feedback_target, "❌ Cannot access this server.")
            return

        voice_channel = target_guild.get_channel(channel_id)
        if not voice_channel:
            try:
                voice_channel = await target_bot.fetch_channel(channel_id)
            except Exception as e:
                logger.error(f"TTS: Could not fetch voice channel {channel_id}: {e}")
                if feedback_target:
                    await self._send_feedback(feedback_target, "❌ Could not find or access your voice channel.")
                return

        pref = self.user_prefs.get(str(user_id), {})
        voice = pref.get("voice", DEFAULT_VOICE)
        rate = pref.get("rate", DEFAULT_RATE)
        pitch = pref.get("pitch", DEFAULT_PITCH)

        vc = target_guild.voice_client
        if not vc or not vc.is_connected():
            if vc:
                try:
                    await vc.disconnect(force=True)
                except Exception:
                    pass
            try:
                vc = await voice_channel.connect()
            except Exception as e:
                logger.error(f"TTS: Voice connect error: {e}")
                if feedback_target:
                    await self._send_feedback(feedback_target, f"❌ Failed to connect to voice channel: {e}")
                return
        elif vc.channel.id != channel_id:
            try:
                await vc.move_to(voice_channel)
            except Exception as e:
                logger.error(f"TTS: Move channel error: {e}")

        filename = os.path.join(self.tts_path, f"h_{int(time.time()*1000)}.mp3")
        generated = False

        # 1. Primary TTS: Edge-TTS
        try:
            communicate = edge_tts.Communicate(clean_text, voice, rate=rate, pitch=pitch)
            await communicate.save(filename)
            generated = True
        except Exception as e:
            logger.warning(f"Edge-TTS failed ({e}). Falling back to gTTS...")

        # 2. Secondary TTS Fallback: Google TTS
        if not generated:
            try:
                from gtts import gTTS
                tts = gTTS(text=clean_text, lang="en")
                await asyncio.to_thread(tts.save, filename)
                generated = True
            except Exception as e2:
                logger.error(f"Both Edge-TTS and gTTS failed: {e2}")
                if feedback_target:
                    await self._send_feedback(feedback_target, "❌ Failed to generate TTS audio.")
                return

        # 3. Playback
        try:
            if vc.is_playing():
                vc.stop()
            vc.play(
                disnake.FFmpegPCMAudio(filename),
                after=lambda e: self.bot.loop.create_task(self.cleanup_file(filename))
            )
        except Exception as e:
            logger.error(f"TTS Playback Error: {e}")
            if feedback_target:
                await self._send_feedback(feedback_target, f"❌ Audio playback error: {e}")

    @commands.Cog.listener()
    async def on_message(self, message):
        if message.author.bot or not message.guild:
            return
        gid = message.guild.id
        if gid in self.auto_channels and self.auto_channels[gid] == message.channel.id:
            # Ignore bot command prefixes
            if message.content and message.content.startswith(('!', '?', '.', '/', '-', 'helper!')):
                return
            if message.author.voice and message.author.voice.channel:
                speech_text = format_speech_message(
                    message.author.display_name,
                    message.clean_content,
                    attachments=message.attachments,
                    stickers=message.stickers,
                    embeds=message.embeds
                )
                if not speech_text or not speech_text.strip():
                    return
                await self.helper_speak(
                    gid,
                    message.author.voice.channel.id,
                    speech_text,
                    message.author.id,
                    feedback_target=message.channel
                )

    # --- PREFIX COMMANDS ---

    @commands.command(name="helper_invite")
    async def helper_invite(self, ctx):
        """Generates the link to invite the Sub-Bot to the server."""
        if self.helper and self.helper.user:
            invite_url = disnake.utils.oauth_url(self.helper.user.id, permissions=disnake.Permissions(8))
            await ctx.send(f"📥 **Invite the Helper Bot here:**\n{invite_url}")
        else:
            await ctx.send("⏳ Helper Bot is still waking up... please try again in a few seconds.")

    @commands.command(name="helper_join")
    async def helper_join(self, ctx):
        """Forces the Helper Bot to join your current VC."""
        if not ctx.author.voice or not ctx.author.voice.channel:
            return await ctx.send("❌ Join a Voice Channel first!", delete_after=10)
        await ctx.send("📥 Calling **Helper Bot** to your channel...")
        await self.helper_speak(
            ctx.guild.id,
            ctx.author.voice.channel.id,
            "Helper bot reporting for duty!",
            ctx.author.id,
            feedback_target=ctx
        )

    @commands.command(name="helper_leave")
    async def helper_leave(self, ctx):
        """Kicks the Helper Bot from the VC."""
        disconnected = False
        if self.helper:
            helper_guild = self.helper.get_guild(ctx.guild.id)
            if helper_guild and helper_guild.voice_client:
                await helper_guild.voice_client.disconnect(force=True)
                disconnected = True

        main_guild = self.bot.get_guild(ctx.guild.id)
        if main_guild and main_guild.voice_client:
            await main_guild.voice_client.disconnect(force=True)
            disconnected = True

        if disconnected:
            await ctx.send("👋 Left the voice channel.")
        else:
            await ctx.send("ℹ️ Not currently in a voice channel.")

    @commands.command(name="auto_tts")
    async def auto_tts(self, ctx):
        """Toggles automatic TTS in this text channel."""
        gid = ctx.guild.id
        if gid in self.auto_channels and self.auto_channels[gid] == ctx.channel.id:
            del self.auto_channels[gid]
            await ctx.send("🔇 **Auto-TTS Disabled** for this channel.")
        else:
            self.auto_channels[gid] = ctx.channel.id
            await ctx.send(f"🎙️ **Auto-TTS Enabled** for <#{ctx.channel.id}>.")

    @commands.command(name="tts")
    async def tts_command(self, ctx, *, text: str):
        """Speaks the provided text in your current voice channel."""
        if not ctx.author.voice or not ctx.author.voice.channel:
            return await ctx.send("❌ Join a Voice Channel first!", delete_after=10)
        await self.helper_speak(
            ctx.guild.id,
            ctx.author.voice.channel.id,
            text,
            ctx.author.id,
            feedback_target=ctx
        )

    @commands.command(name="voices")
    async def list_voices_cmd(self, ctx):
        """Lists available voice presets."""
        listing = "\n".join(f"• `{name}`: `{val}`" for name, val in VOICE_PRESETS.items())
        await ctx.send(
            "🎙️ **Available voice presets:**\n"
            f"{listing}\n\n"
            "Usage: `!setvoice <name> [rate] [pitch]`\n"
            "e.g. `!setvoice guy +10% +0Hz`\n"
            "(rate/pitch are optional — you can also pass any edge-tts voice ID directly)"
        )

    @commands.command(name="setvoice")
    async def setvoice(self, ctx, voice: str, rate: str = DEFAULT_RATE, pitch: str = DEFAULT_PITCH):
        """Customizes your TTS voice, rate, and pitch."""
        resolved_voice = VOICE_PRESETS.get(voice.lower(), voice)

        if not RATE_RE.match(rate):
            return await ctx.send("❌ Rate must look like `+15%` or `-10%`.", delete_after=10)
        if not PITCH_RE.match(pitch):
            return await ctx.send("❌ Pitch must look like `+5Hz` or `-5Hz`.", delete_after=10)

        self.user_prefs[str(ctx.author.id)] = {"voice": resolved_voice, "rate": rate, "pitch": pitch}
        self.save_user_prefs()
        await ctx.send(f"✅ Voice updated to `{resolved_voice}` (rate `{rate}`, pitch `{pitch}`).", delete_after=10)

    # --- SLASH COMMANDS ---

    @commands.slash_command(name="tts", description="Speak text in your current voice channel")
    async def slash_tts(
        self,
        inter: disnake.ApplicationCommandInteraction,
        text: str = commands.Param(description="The text to speak")
    ):
        if not inter.author.voice or not inter.author.voice.channel:
            return await inter.response.send_message("❌ Join a Voice Channel first!", ephemeral=True)
        await inter.response.send_message(f"🎙️ Speaking: *{text[:100]}*", ephemeral=True)
        await self.helper_speak(
            inter.guild.id,
            inter.author.voice.channel.id,
            text,
            inter.author.id,
            feedback_target=inter
        )

    @commands.slash_command(name="voices", description="List available voice presets for TTS")
    async def slash_voices(self, inter: disnake.ApplicationCommandInteraction):
        listing = "\n".join(f"• `{name}`: `{val}`" for name, val in VOICE_PRESETS.items())
        await inter.response.send_message(
            "🎙️ **Available voice presets:**\n"
            f"{listing}\n\n"
            "Usage: `/setvoice voice:<name> rate:<rate> pitch:<pitch>`\n"
            "e.g. `/setvoice voice:guy rate:+10%`",
            ephemeral=True
        )

    @commands.slash_command(name="setvoice", description="Customize your TTS voice, rate, and pitch")
    async def slash_setvoice(
        self,
        inter: disnake.ApplicationCommandInteraction,
        voice: str = commands.Param(
            description="Choose a voice preset or enter an edge-tts voice ID",
            choices=list(VOICE_PRESETS.keys())
        ),
        rate: str = commands.Param(default=DEFAULT_RATE, description="Speech rate (e.g. +0%, +15%, -10%)"),
        pitch: str = commands.Param(default=DEFAULT_PITCH, description="Speech pitch (e.g. +0Hz, +5Hz, -5Hz)")
    ):
        resolved_voice = VOICE_PRESETS.get(voice.lower(), voice)

        if not RATE_RE.match(rate):
            return await inter.response.send_message("❌ Rate must look like `+15%` or `-10%`.", ephemeral=True)
        if not PITCH_RE.match(pitch):
            return await inter.response.send_message("❌ Pitch must look like `+5Hz` or `-5Hz`.", ephemeral=True)

        self.user_prefs[str(inter.author.id)] = {"voice": resolved_voice, "rate": rate, "pitch": pitch}
        self.save_user_prefs()
        await inter.response.send_message(f"✅ Voice updated to `{resolved_voice}` (rate `{rate}`, pitch `{pitch}`).", ephemeral=True)


def setup(bot):
    bot.add_cog(TTS(bot))