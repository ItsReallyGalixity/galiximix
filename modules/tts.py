import disnake
from disnake.ext import commands
import asyncio
import os
import re
import time
import json
import edge_tts
import logging

# Module logger setup
logger = logging.getLogger("galix.tts_helper")

# --- CONFIGURATION ---
HELPER_TOKEN = os.getenv("HELPER_BOT_TOKEN")

DEFAULT_VOICE = "en-US-AriaNeural"
DEFAULT_RATE = "+0%"
DEFAULT_PITCH = "+0Hz"

# Curated shortlist for !setvoice/!voices — edge-tts has hundreds of voices,
# but most people just want "a normal-sounding voice in my accent". Users can
# still pass a raw edge-tts voice ID directly if they want something else.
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


class TTS(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.tts_path = "Servers/tts_cache"
        self.settings_path = "Global/user_voices.json"
        self.auto_channels = {}
        self.user_prefs = self.load_user_prefs()

        if not os.path.exists(self.tts_path): os.makedirs(self.tts_path)
        if not os.path.exists("Global"): os.makedirs("Global")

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
                try: return json.load(f)
                except: return {}
        return {}

    def save_user_prefs(self):
        with open(self.settings_path, "w") as f:
            json.dump(self.user_prefs, f, indent=4)

    async def cleanup_file(self, file_path: str):
        await asyncio.sleep(12)
        if os.path.exists(file_path):
            try: os.remove(file_path)
            except: pass

    async def helper_speak(self, guild_id, channel_id, text, user_id):
        helper_guild = self.helper.get_guild(guild_id)
        if not helper_guild:
            try: helper_guild = await self.helper.fetch_guild(guild_id)
            except: return

        voice_channel = helper_guild.get_channel(channel_id)
        if not voice_channel: return

        # .get()s below tolerate leftover pre-Edge-TTS prefs (old {"lang",
        # "tld", "speed"} entries) by just falling back to the defaults for
        # whichever keys aren't present, instead of erroring on the old shape.
        pref = self.user_prefs.get(str(user_id), {})
        voice = pref.get("voice", DEFAULT_VOICE)
        rate = pref.get("rate", DEFAULT_RATE)
        pitch = pref.get("pitch", DEFAULT_PITCH)

        vc = helper_guild.voice_client
        if not vc or not vc.is_connected():
            # vc can be a stale VoiceClient left behind after the underlying
            # voice session died quietly (network blip, idle timeout, etc.) —
            # truthy but no longer actually connected. Discard it and reconnect
            # fresh rather than handing a dead client to vc.play() below.
            if vc:
                try: await vc.disconnect(force=True)
                except Exception: pass
            try: vc = await voice_channel.connect()
            except Exception as e:
                print(f"DEBUG: TTS Connect Error: {e}")
                return
        elif vc.channel.id != channel_id:
            await vc.move_to(voice_channel)

        try:
            filename = os.path.join(self.tts_path, f"h_{int(time.time()*1000)}.mp3")
            communicate = edge_tts.Communicate(text, voice, rate=rate, pitch=pitch)
            await communicate.save(filename)

            if vc.is_playing(): vc.stop()
            vc.play(disnake.FFmpegPCMAudio(filename),
                    after=lambda e: self.bot.loop.create_task(self.cleanup_file(filename)))
        except Exception as e:
            print(f"DEBUG: TTS Playback Error: {e}")

    @commands.Cog.listener()
    async def on_message(self, message):
        if message.author.bot or not message.guild: return
        gid = message.guild.id
        if gid in self.auto_channels and self.auto_channels[gid] == message.channel.id:
            if message.content.startswith(('!', '?', '.', '/', '-', 'helper!')): return
            if message.author.voice and message.author.voice.channel:
                await self.helper_speak(gid, message.author.voice.channel.id,
                                        f"{message.author.display_name} says: {message.clean_content}",
                                        message.author.id)

    # --- PREFIX COMMANDS (RESTORED) ---

    @commands.command(name="helper_invite")
    async def helper_invite(self, ctx):
        """Generates the link to invite the Sub-Bot to the server."""
        if self.helper.user:
            invite_url = disnake.utils.oauth_url(self.helper.user.id, permissions=disnake.Permissions(8))
            await ctx.send(f"📥 **Invite the Sub-Bot here:**\n{invite_url}")
        else:
            await ctx.send("⏳ Helper Bot is still waking up... please try again in 5 seconds.")

    @commands.command(name="helper_join")
    async def helper_join(self, ctx):
        """Forces the Helper Bot to join your current VC."""
        if not ctx.author.voice:
            return await ctx.send("❌ Join a Voice Channel first!")
        await ctx.send("📥 Calling **Helper Bot** to your channel...")
        await self.helper_speak(ctx.guild.id, ctx.author.voice.channel.id, "Helper bot reporting for duty!", ctx.author.id)

    @commands.command(name="helper_leave")
    async def helper_leave(self, ctx):
        """Kicks the Helper Bot from the VC."""
        helper_guild = self.helper.get_guild(ctx.guild.id)
        if helper_guild and helper_guild.voice_client:
            await helper_guild.voice_client.disconnect()
            await ctx.send("👋 **Helper Bot** has left the voice channel.")
        else:
            await ctx.send("ℹ️ **Helper Bot** is not currently in a voice channel.")

    @commands.command(name="auto_tts")
    async def auto_tts(self, ctx):
        gid = ctx.guild.id
        if gid in self.auto_channels and self.auto_channels[gid] == ctx.channel.id:
            del self.auto_channels[gid]
            await ctx.send("🔇 **Auto-TTS Disabled** for this channel.")
        else:
            self.auto_channels[gid] = ctx.channel.id
            await ctx.send(f"🎙️ **Auto-TTS Enabled** for <#{ctx.channel.id}>.")

    @commands.command(name="tts")
    async def tts_command(self, ctx, *, text: str):
        if not ctx.author.voice: return await ctx.send("❌ Join a VC first.")
        await self.helper_speak(ctx.guild.id, ctx.author.voice.channel.id, text, ctx.author.id)

    @commands.command(name="voices")
    async def list_voices_cmd(self, ctx):
        listing = "\n".join(f"`{name}`" for name in VOICE_PRESETS)
        await ctx.send(
            "🎙️ **Available voice presets:**\n"
            f"{listing}\n\n"
            "Usage: `!setvoice <name> [rate] [pitch]`\n"
            "e.g. `!setvoice jenny +15% +0Hz`\n"
            "(rate/pitch are optional — you can also pass any full edge-tts voice ID instead of a preset name)"
        )

    @commands.command(name="setvoice")
    async def setvoice(self, ctx, voice: str, rate: str = DEFAULT_RATE, pitch: str = DEFAULT_PITCH):
        resolved_voice = VOICE_PRESETS.get(voice.lower(), voice)

        if not RATE_RE.match(rate):
            return await ctx.send("❌ Rate must look like `+15%` or `-10%`.")
        if not PITCH_RE.match(pitch):
            return await ctx.send("❌ Pitch must look like `+5Hz` or `-5Hz`.")

        self.user_prefs[str(ctx.author.id)] = {"voice": resolved_voice, "rate": rate, "pitch": pitch}
        self.save_user_prefs()
        await ctx.send(f"✅ Voice updated to `{resolved_voice}` (rate `{rate}`, pitch `{pitch}`).")

def setup(bot):
    bot.add_cog(TTS(bot))
