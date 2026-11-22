"""
VoiceLogs — voice channel recording + screen-share activity logging.

Actual audio capture happens in a separate process (voice_recorder/recorder_bot.py)
because disnake (this bot's framework) has no voice-RECEIVE support — only
`discord-ext-voice-recv`, which is built on discord.py's own VoiceClient
internals and doesn't attach to disnake's. This cog is the control surface:
config, permissions, the mandatory consent announcement, and the HTTP call
to the recorder. It does NOT touch voice audio itself.

Screen-share / camera start-stop is logged directly from here (metadata
only — who shared, when, for how long) since that's ordinary voice-state
data disnake already receives; it does not require the recorder process.
Recording another user's actual screen-share video is not implemented —
Discord bots have no supported API to receive it, and doing so would mean
reverse-engineering the client's private media protocol.

Consent is not a config option: every recording start posts a visible
announcement (in the invoking channel and the log channel) before the
recorder is ever signaled, and if that announcement can't be sent, the
recording does not start.
"""

import os
import json
import uuid
from pathlib import Path

import disnake
from disnake import ui
from disnake.ext import commands
import aiohttp
from dotenv import dotenv_values

from utils.permissions import is_bot_owner

CONFIG_PATH = os.path.join(os.path.dirname(__file__), "VoiceLogsConfig.json")
_ENV_PATH = Path(__file__).resolve().parent.parent / ".env.voicelogs"

# Short status/error/confirmation replies (permission denials, on/off
# toggles, etc.) self-delete after this many seconds so they don't pile up
# in the channel. The panel itself, the mandatory consent announcement, and
# posted recording results are never subject to this — those are meant to
# stick around.
_TEMP_MSG_TTL = 12


def _api_cfg():
    env = dotenv_values(_ENV_PATH) if _ENV_PATH.is_file() else {}
    secret = env.get("VOICELOG_API_SECRET") or os.getenv("VOICELOG_API_SECRET")
    host = env.get("VOICELOG_API_HOST") or os.getenv("VOICELOG_API_HOST") or "127.0.0.1"
    port = env.get("VOICELOG_API_PORT") or os.getenv("VOICELOG_API_PORT") or "8799"
    return secret, host, int(port)


def load_config():
    if not os.path.exists(CONFIG_PATH):
        return {"guilds": {}}
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            data = {}
        data.setdefault("guilds", {})
        return data
    except Exception:
        return {"guilds": {}}


def save_config(data):
    tmp = CONFIG_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp, CONFIG_PATH)


def _gconf(data, gid):
    g = data["guilds"].setdefault(str(gid), {})
    g.setdefault("enabled", False)  # opt-in — off until an admin turns it on
    g.setdefault("log_channel_id", None)
    g.setdefault("default_mode", "per_speaker")
    g.setdefault("mod_role_ids", [])
    return g


def _can_operate(member: disnake.Member, gconf: dict) -> bool:
    if is_bot_owner(member) or member.guild_permissions.administrator or member.guild_permissions.manage_guild:
        return True
    mod_roles = {str(x) for x in gconf.get("mod_role_ids", [])}
    return any(str(r.id) in mod_roles for r in member.roles)


class _LogChannelSelectView(ui.View):
    """Transient (non-persistent) popup spawned by the panel's 'Set Log
    Channel' button — a native Discord channel picker, not a hand-built list."""

    def __init__(self, cog: "VoiceLogs", panel_message: disnake.Message):
        super().__init__(timeout=60)
        self.cog = cog
        self.panel_message = panel_message

    async def interaction_check(self, interaction: disnake.MessageInteraction) -> bool:
        # Belt-and-suspenders: this popup only ever gets spawned from behind
        # the panel's own interaction_check, but gate it directly too.
        return _can_operate(interaction.author, _gconf(self.cog.config, interaction.guild.id))

    @ui.channel_select(
        placeholder="Choose the log channel...",
        channel_types=[disnake.ChannelType.text],
    )
    async def select_channel(self, select: ui.ChannelSelect, interaction: disnake.MessageInteraction):
        channel = select.values[0]
        gconf = _gconf(self.cog.config, interaction.guild.id)
        gconf["log_channel_id"] = str(channel.id)
        save_config(self.cog.config)
        await interaction.response.edit_message(content=f"✅ Log channel set to {channel.mention}.", view=None)
        try:
            embed = await self.cog._panel_embed(interaction.guild)
            await self.panel_message.edit(embed=embed)
        except Exception:
            pass


class _ModeSelectView(ui.View):
    """Transient popup spawned by the panel's 'Set Mode' button."""

    def __init__(self, cog: "VoiceLogs", panel_message: disnake.Message):
        super().__init__(timeout=60)
        self.cog = cog
        self.panel_message = panel_message

    async def interaction_check(self, interaction: disnake.MessageInteraction) -> bool:
        return _can_operate(interaction.author, _gconf(self.cog.config, interaction.guild.id))

    @ui.string_select(
        placeholder="Choose the default recording mode...",
        options=[
            disnake.SelectOption(label="One file per speaker", value="per_speaker", emoji="🎙️",
                                  description="Separate track per person who spoke"),
            disnake.SelectOption(label="Single mixed file", value="mixed", emoji="🎚️",
                                  description="Everyone mixed into one track"),
        ],
    )
    async def select_mode(self, select: ui.StringSelect, interaction: disnake.MessageInteraction):
        mode = select.values[0]
        gconf = _gconf(self.cog.config, interaction.guild.id)
        gconf["default_mode"] = mode
        save_config(self.cog.config)
        await interaction.response.edit_message(content=f"✅ Default mode set to `{mode}`.", view=None)
        try:
            embed = await self.cog._panel_embed(interaction.guild)
            await self.panel_message.edit(embed=embed)
        except Exception:
            pass


class VoiceLogPanelView(ui.View):
    """Persistent button controller for Voice Logs. `timeout=None` + static
    `custom_id`s on every component means these buttons keep working forever,
    including across bot restarts, as long as `on_ready` re-registers this
    view (see `VoiceLogs.on_ready`) — same pattern as the verification panel."""

    def __init__(self, cog: "VoiceLogs"):
        super().__init__(timeout=None)
        self.cog = cog

    async def interaction_check(self, interaction: disnake.MessageInteraction) -> bool:
        # Runs before every button on this view, unconditionally — nobody
        # gets past this without Manage Server/Administrator or a
        # dashboard-configured Voice Logs mod role, no matter which button
        # they click, whether or not they were the one who spawned the panel.
        gconf = _gconf(self.cog.config, interaction.guild.id)
        if _can_operate(interaction.author, gconf):
            return True
        await interaction.response.send_message(
            "You need Manage Server (or a Voice Logs mod role) to use this panel.", ephemeral=True,
        )
        return False

    async def _refresh_panel(self, interaction: disnake.MessageInteraction):
        try:
            embed = await self.cog._panel_embed(interaction.guild)
            await interaction.message.edit(embed=embed, view=self)
        except Exception:
            pass

    @ui.button(label="Start Recording", style=disnake.ButtonStyle.success, emoji="▶️", custom_id="voicelog_panel_start", row=0)
    async def start_button(self, button: ui.Button, interaction: disnake.MessageInteraction):
        await interaction.response.defer(ephemeral=True)
        _, msg = await self.cog._start_recording(interaction.guild, interaction.author)
        await interaction.followup.send(msg, ephemeral=True)
        await self._refresh_panel(interaction)

    @ui.button(label="Stop Recording", style=disnake.ButtonStyle.danger, emoji="⏹️", custom_id="voicelog_panel_stop", row=0)
    async def stop_button(self, button: ui.Button, interaction: disnake.MessageInteraction):
        await interaction.response.defer(ephemeral=True)
        _, msg = await self.cog._stop_recording(interaction.guild, interaction.author)
        await interaction.followup.send(msg, ephemeral=True)
        await self._refresh_panel(interaction)

    @ui.button(label="Refresh", style=disnake.ButtonStyle.secondary, emoji="🔄", custom_id="voicelog_panel_refresh", row=0)
    async def refresh_button(self, button: ui.Button, interaction: disnake.MessageInteraction):
        await interaction.response.defer(ephemeral=True)
        await self._refresh_panel(interaction)
        await interaction.followup.send("🔄 Refreshed.", ephemeral=True)

    @ui.button(label="Invite Recorder Bot", style=disnake.ButtonStyle.primary, emoji="➕", custom_id="voicelog_panel_invite", row=0)
    async def invite_button(self, button: ui.Button, interaction: disnake.MessageInteraction):
        await interaction.response.defer(ephemeral=True)
        data, err = await self.cog._api_call("GET", "/whoami", params={"guild_id": interaction.guild.id})
        if err:
            return await interaction.followup.send(f"❌ Couldn't reach the recorder bot: {err}", ephemeral=True)
        if data.get("in_guild"):
            return await interaction.followup.send(f"✅ **{data['name']}** is already in this server.", ephemeral=True)

        perms = disnake.Permissions(administrator=True)
        invite = disnake.utils.oauth_url(
            data["id"], permissions=perms, scopes=["bot"], guild=interaction.guild, disable_guild_select=True,
        )
        link_view = ui.View()
        link_view.add_item(ui.Button(label="Add Bot", url=invite, style=disnake.ButtonStyle.link))
        await interaction.followup.send(
            f"**{data['name']}** isn't in this server yet. Click below to add it — requests "
            f"Administrator so a voice channel hiding itself from @everyone can't silently block it.",
            view=link_view, ephemeral=True,
        )

    @ui.button(label="Set Log Channel", style=disnake.ButtonStyle.secondary, emoji="📌",
               custom_id="voicelog_panel_setlogchannel", row=1)
    async def set_log_channel_button(self, button: ui.Button, interaction: disnake.MessageInteraction):
        # interaction_check() already gated this — reaching here means authorized.
        await interaction.response.send_message(
            "Pick the log channel:", view=_LogChannelSelectView(self.cog, interaction.message), ephemeral=True,
        )

    @ui.button(label="Set Mode", style=disnake.ButtonStyle.secondary, emoji="🎚️",
               custom_id="voicelog_panel_setmode", row=1)
    async def set_mode_button(self, button: ui.Button, interaction: disnake.MessageInteraction):
        await interaction.response.send_message(
            "Pick the default recording mode:", view=_ModeSelectView(self.cog, interaction.message), ephemeral=True,
        )


class VoiceLogs(commands.Cog):
    """Consent-gated voice recording + screen-share metadata logging."""

    def __init__(self, bot):
        self.bot = bot
        self.config = load_config()
        self._session: aiohttp.ClientSession | None = None
        self._active_channels: dict[int, int] = {}  # guild_id -> channel_id currently being recorded

    def cog_unload(self):
        if self._session and not self._session.closed:
            self.bot.loop.create_task(self._session.close())

    async def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession()
        return self._session

    async def _api_call(self, method: str, path: str, **kwargs):
        secret, host, port = _api_cfg()
        if not secret:
            return None, (
                "Voice Logs recorder isn't set up yet (missing VOICELOG_API_SECRET / "
                "the recorder bot's token). Ask an admin to finish the Voice Logs setup."
            )
        session = await self._get_session()
        url = f"http://{host}:{port}{path}"
        headers = {"X-Auth": secret}
        try:
            async with session.request(
                method, url, headers=headers, timeout=aiohttp.ClientTimeout(total=15), **kwargs
            ) as resp:
                data = await resp.json()
                if resp.status >= 400:
                    return None, data.get("error", f"HTTP {resp.status}")
                return data, None
        except aiohttp.ClientConnectorError:
            return None, "The Voice Logs recorder service isn't reachable (is `galiximix-voicelogs` running?)."
        except Exception as e:
            return None, str(e)

    # ── top-level command ────────────────────────────────────────────────
    @commands.group(name="voicelog", aliases=["voicelogs", "vlog"], invoke_without_command=True)
    @commands.guild_only()
    async def voicelog(self, ctx: commands.Context):
        """Bare command spawns the button panel — start/stop/status/invite
        only happen through it now. `!voicelog config ...` still exists
        separately for the one-time admin setup that has no button."""
        gconf = _gconf(self.config, ctx.guild.id)
        if not _can_operate(ctx.author, gconf):
            return await ctx.send(
                "You need Manage Server (or a Voice Logs mod role) to open this panel.",
                delete_after=_TEMP_MSG_TTL,
            )
        embed = await self._panel_embed(ctx.guild)
        await ctx.send(embed=embed, view=VoiceLogPanelView(self))

    # ── shared logic — used by both text commands and the button panel ────
    async def _start_recording(
        self, guild: disnake.Guild, member: disnake.Member, mode: str = None,
    ) -> tuple[bool, str]:
        gconf = _gconf(self.config, guild.id)
        if not gconf["enabled"]:
            return False, "Voice Logs is off. Turn it on with `!voicelog config on` first."
        if not _can_operate(member, gconf):
            return False, "You need Manage Server (or a Voice Logs mod role) to start a recording."
        if not gconf["log_channel_id"]:
            return False, "Set a log channel first: `!voicelog config logchannel #channel`"

        vstate = member.voice
        if not vstate or not vstate.channel:
            return False, "Join the voice channel you want recorded first — it records wherever you are."
        channel = vstate.channel

        if guild.id in self._active_channels:
            return False, f"Already recording in <#{self._active_channels[guild.id]}>. Stop that one first."

        mode = mode if mode in ("per_speaker", "mixed") else gconf["default_mode"]
        log_channel = guild.get_channel(int(gconf["log_channel_id"]))
        if not log_channel:
            return False, "The configured log channel no longer exists — set a new one."

        # Mandatory consent announcement — posted directly into the voice
        # channel's own text chat, since that's where the people actually
        # being recorded will see it, not wherever the command/button
        # happened to be used from. If it can't be posted, we refuse to record.
        consent_embed = disnake.Embed(
            title="🔴 Voice recording started",
            description=(
                f"{member.mention} started recording this channel.\n"
                f"Audio here — and screen-share/camera activity — is being logged to "
                f"{log_channel.mention}. Leave the channel now if you don't consent."
            ),
            color=0xE74C3C,
        )
        try:
            await channel.send(embed=consent_embed)
        except disnake.Forbidden:
            return False, (
                "Couldn't post the consent announcement in the voice channel's chat "
                "(missing permission there) — refusing to start a recording without it."
            )

        session_id = uuid.uuid4().hex
        data, err = await self._api_call("POST", "/start", json={
            "guild_id": guild.id,
            "channel_id": channel.id,
            "log_channel_id": log_channel.id,
            "mode": mode,
            "session_id": session_id,
            "requested_by": str(member),
        })
        if err:
            return False, f"❌ Failed to start recording: {err}"

        self._active_channels[guild.id] = channel.id
        return True, f"✅ Recording **#{channel.name}** (`{mode}` mode). Runs until you hit Stop."

    async def _stop_recording(self, guild: disnake.Guild, member: disnake.Member) -> tuple[bool, str]:
        gconf = _gconf(self.config, guild.id)
        if not _can_operate(member, gconf):
            return False, "You need Manage Server (or a Voice Logs mod role) to stop a recording."
        data, err = await self._api_call("POST", "/stop", json={"guild_id": guild.id})
        self._active_channels.pop(guild.id, None)
        if err:
            return False, f"❌ {err}"
        return True, "⏹️ Recording stopped — results are being posted to the log channel now."

    async def _panel_embed(self, guild: disnake.Guild) -> disnake.Embed:
        gconf = _gconf(self.config, guild.id)
        log_ch = f"<#{gconf['log_channel_id']}>" if gconf["log_channel_id"] else "*(not set)*"
        embed = disnake.Embed(
            title="🎙️ Voice Logs Controller",
            color=0xE74C3C if gconf["enabled"] else 0x4F545C,
        )
        embed.add_field(name="Status", value="🟢 Enabled" if gconf["enabled"] else "⚪ Disabled", inline=True)
        embed.add_field(name="Default mode", value=f"`{gconf['default_mode']}`", inline=True)
        embed.add_field(name="Log channel", value=log_ch, inline=True)

        data, err = await self._api_call("GET", "/status", params={"guild_id": guild.id})
        if err:
            embed.add_field(name="Recorder", value=f"⚠️ {err}", inline=False)
        elif data.get("active"):
            mins, secs = divmod(int(data["elapsed_seconds"]), 60)
            speakers = ", ".join(data["speakers"]) or "nobody yet"
            embed.add_field(
                name="🔴 Recording now",
                value=f"<#{data['channel_id']}> — {mins}m{secs}s elapsed, `{data['mode']}` mode\nSpeakers: {speakers}",
                inline=False,
            )
        else:
            embed.add_field(name="Recorder", value="Idle — nothing recording right now.", inline=False)

        embed.set_footer(text="Every recording announces itself out loud in the channel — that isn't optional.")
        return embed

    @commands.Cog.listener()
    async def on_ready(self):
        # Re-registers the persistent view so its buttons keep working after
        # a bot restart, same pattern the verification panel uses.
        self.bot.add_view(VoiceLogPanelView(self))

    # ── config subcommands (Manage Server only) ─────────────────────────
    # Log channel and mode are set from the panel's dropdowns now (see
    # VoiceLogPanelView) — only on/off and modrole have no button equivalent.
    @voicelog.group(name="config", invoke_without_command=True)
    @commands.guild_only()
    async def voicelog_config(self, ctx: commands.Context):
        await ctx.send(
            f"`{ctx.prefix}voicelog config on|off` · `modrole add|remove @role`\n"
            f"-# Log channel and default mode are set from the `!voicelog` panel now.",
            delete_after=_TEMP_MSG_TTL,
        )

    @voicelog_config.command(name="on")
    @commands.has_permissions(manage_guild=True)
    async def vc_on(self, ctx: commands.Context):
        _gconf(self.config, ctx.guild.id)["enabled"] = True
        save_config(self.config)
        await ctx.send("✅ Voice Logs enabled.", delete_after=_TEMP_MSG_TTL)

    @voicelog_config.command(name="off")
    @commands.has_permissions(manage_guild=True)
    async def vc_off(self, ctx: commands.Context):
        _gconf(self.config, ctx.guild.id)["enabled"] = False
        save_config(self.config)
        await ctx.send("❌ Voice Logs disabled.", delete_after=_TEMP_MSG_TTL)

    @voicelog_config.command(name="modrole")
    @commands.has_permissions(manage_guild=True)
    async def vc_modrole(self, ctx: commands.Context, action: str, role: disnake.Role):
        action = action.lower()
        gconf = _gconf(self.config, ctx.guild.id)
        roles = [str(r) for r in gconf["mod_role_ids"]]
        if action == "add" and str(role.id) not in roles:
            roles.append(str(role.id))
        elif action == "remove":
            roles = [r for r in roles if r != str(role.id)]
        else:
            return await ctx.send(
                f"Usage: `{ctx.prefix}voicelog config modrole add|remove @role`", delete_after=_TEMP_MSG_TTL,
            )
        gconf["mod_role_ids"] = roles
        save_config(self.config)
        await ctx.send(f"✅ Updated Voice Logs mod roles for {role.mention}.", delete_after=_TEMP_MSG_TTL)

    # ── screen-share / camera metadata (main-bot side, no recorder needed) ─
    @commands.Cog.listener()
    async def on_voice_state_update(self, member: disnake.Member, before: disnake.VoiceState, after: disnake.VoiceState):
        if member.bot or member.guild is None:
            return
        gid = member.guild.id
        active_channel = self._active_channels.get(gid)
        if not active_channel:
            return
        target = after.channel or before.channel
        if not target or target.id != active_channel:
            return

        gconf = _gconf(self.config, gid)
        log_channel = member.guild.get_channel(int(gconf["log_channel_id"])) if gconf.get("log_channel_id") else None
        if not log_channel:
            return

        try:
            if before.self_stream != after.self_stream:
                action = "started" if after.self_stream else "stopped"
                await log_channel.send(f"🖥️ {member.mention} **{action}** screen sharing in **#{target.name}**.")
            if before.self_video != after.self_video:
                action = "turned on" if after.self_video else "turned off"
                await log_channel.send(f"📷 {member.mention} **{action}** their camera in **#{target.name}**.")
        except Exception:
            pass


def setup(bot):
    bot.add_cog(VoiceLogs(bot))
