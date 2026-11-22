"""
GalixiMix Voice Logs — recorder process.

Voice audio RECEIVE isn't supported by disnake (the main bot's framework) —
only `discord-ext-voice-recv`, which is built on discord.py's own
VoiceClient/ConnectionState internals and is not interchangeable with
disnake's. Rather than bolt an incompatible class hierarchy onto the
production bot, this is a small, separate discord.py process dedicated to
one job: join a voice channel, record it, post the result.

It is controlled over a loopback-only HTTP API by the main GalixiMix
(disnake) bot's `modules/VoiceLogs.py` cog — nothing else should ever talk
to this process, which is why the API binds 127.0.0.1 and requires a shared
secret header on every request.

Consent: this process does not decide when to record and never announces
anything itself — `modules/VoiceLogs.py` posts the "recording has started"
notice in the requesting channel *before* calling /start here, and refuses
to call /start at all if that announcement fails to send.
"""

import os
import json
import time
import uuid
import wave
import socket
import asyncio
import logging
import subprocess
from pathlib import Path

import discord
from discord.ext import commands, voice_recv
from aiohttp import web
from dotenv import dotenv_values

try:
    import davey  # Discord's mandatory voice E2EE (DAVE). discord.py core
    # already negotiates the full MLS handshake automatically whenever this
    # package is importable (see discord/voice_state.py's `has_dave` check)
    # and exposes the live, ready session as vc._connection.dave_session —
    # we don't drive the handshake ourselves, just apply its decrypt() to
    # each frame. discord-ext-voice-recv predates DAVE and has no idea any
    # of this exists; its own RTP pipeline only undoes the *outer*
    # transport encryption, which is exactly why frames were still
    # unreadable even after everything else was fixed.
    HAS_DAVE = True
except ImportError:
    davey = None
    HAS_DAVE = False

# discord.py/disnake never load libopus on their own — you have to ask.
# Without this, voice_recv's per-speaker Opus decode silently produces no
# audio even though the voice channel join itself succeeds (the bot shows
# up in the channel, but nothing is ever actually captured).
if not discord.opus.is_loaded():
    for _candidate in ("libopus.so.0", "libopus.so", "opus"):
        try:
            discord.opus.load_opus(_candidate)
            break
        except OSError:
            continue

BASE_DIR = Path(__file__).resolve().parent.parent  # /root/ubuntu ver
ENV_PATH = BASE_DIR / ".env.voicelogs"
RECORDINGS_DIR = BASE_DIR / "recordings"

_env = dotenv_values(ENV_PATH) if ENV_PATH.is_file() else {}


def _cfg(name: str, default: str = None) -> str:
    return _env.get(name) or os.getenv(name) or default


TOKEN = _cfg("VOICELOG_BOT_TOKEN")
API_SECRET = _cfg("VOICELOG_API_SECRET")
API_HOST = _cfg("VOICELOG_API_HOST", "127.0.0.1")
API_PORT = int(_cfg("VOICELOG_API_PORT", "8799"))

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] voicelogs: %(message)s",
)
log = logging.getLogger("voicelogs")

# Temporary: voice_recv's own gateway.py already logs every SSRC<->user_id
# assignment (SPEAKING/CLIENT_CONNECT/CLIENT_DISCONNECT opcodes) at DEBUG —
# turning it on to find exactly where user2's audio is leaking into user1's
# file with multiple simultaneous speakers, instead of guessing further.
logging.getLogger("discord.ext.voice_recv.gateway").setLevel(logging.DEBUG)
logging.getLogger("discord.ext.voice_recv.router").setLevel(logging.DEBUG)

if discord.opus.is_loaded():
    log.info("libopus loaded OK — audio decode is available")
else:
    log.error(
        "libopus failed to load — recordings will join the voice channel but "
        "capture NO audio. On the host: `apt-get install -y libopus0` (already "
        "present here, so this means the .so name changed or isn't on the "
        "loader path — check `ldconfig -p | grep opus`)."
    )

if not TOKEN:
    raise SystemExit(
        f"VOICELOG_BOT_TOKEN not set in {ENV_PATH} — create a Discord bot "
        "application, invite it to your servers (Connect + Speak + View "
        "Channel), paste its token into that file, then restart this service."
    )
if not API_SECRET:
    raise SystemExit(f"VOICELOG_API_SECRET not set in {ENV_PATH}")

intents = discord.Intents.default()
intents.guilds = True
intents.voice_states = True
intents.members = True  # needed to resolve speaker -> User for filenames/labels

# No user-facing commands at all; this bot only speaks HTTP.
bot = commands.Bot(command_prefix="\0", intents=intents, help_command=None)

# guild_id -> session state
_sessions: dict[int, dict] = {}


CHANNELS = 2
SAMPLE_WIDTH = 2
SAMPLING_RATE = 48000

# Recordings run until manually stopped — no user-facing length limit. This
# is purely a disk-safety net for a genuinely forgotten/abandoned session,
# not a feature; nobody should ever actually hit it in normal use.
_SAFETY_CAP_MINUTES = 24 * 60


class RawOpusSink(voice_recv.AudioSink):
    """Captures each speaker's still-Opus-encoded packets to disk, as fast
    as physically possible, and does nothing else during the live call.

    Decoding Opus->PCM inline (the previous design) is real CPU work that
    competes with the socket-read path for Python's GIL — and this box was
    provably losing packets under load (kernel /proc/net/snmp Udp:
    RcvbufErrors climbing into the thousands during a burst). Pulling that
    work out of the live path entirely, and doing it once after the call
    ends with zero timing pressure, is how bots like Craig actually do
    this. voice_recv already decrypts and jitter-buffers for us — with
    wants_opus()=True it hands us the raw encoded frame straight from the
    buffer, skipping its own decode step too.
    """

    def __init__(self, workdir: Path, session_start: float, dave_session=None):
        super().__init__()
        self.workdir = workdir
        self.session_start = session_start
        self.dave_session = dave_session
        self._files: dict[int, "BinaryIO"] = {}
        self.participants: dict[int, str] = {}
        self.first_seen_offset: dict[int, float] = {}  # uid -> seconds into the session
        self.pkt_total = 0
        self.pkt_no_user = 0
        self.bytes_written: dict[int, int] = {}
        self.ssrcs_seen: dict[int, set] = {}  # uid -> set of SSRCs whose packets landed in their file

    def wants_opus(self) -> bool:
        return True

    def write(self, user, data) -> None:
        self.pkt_total += 1
        if user is None:
            self.pkt_no_user += 1
            return  # packet arrived before Discord told us the SSRC->user mapping
        opus_bytes = data.opus
        if not opus_bytes:
            return
        uid = user.id
        self.participants[uid] = str(user)
        ssrc = getattr(data.packet, "ssrc", None)
        prior = self.ssrcs_seen.setdefault(uid, set())
        if ssrc is not None and ssrc not in prior:
            if prior:
                log.warning(
                    "uid=%s (%s) previously only saw ssrc(s)=%s, now also seeing ssrc=%s — "
                    "this is exactly the kind of SSRC reassignment that could cross audio "
                    "between speakers if voice_recv reused the old decoder",
                    uid, user, prior, ssrc,
                )
            prior.add(ssrc)

        # Frames are stored STILL DAVE-encrypted. DAVE decrypt is real AES-GCM
        # work per packet — with several simultaneous speakers that's enough
        # aggregate CPU to start starving the socket-read path again (the
        # exact problem the raw-capture design exists to avoid). It's applied
        # once, after the call ends, alongside Opus decode — see
        # `_decode_all_speakers`. The session object itself stays valid
        # after disconnect (only reset() on a DAVE downgrade), so this is safe.
        if uid not in self._files:
            path = self.workdir / f"{uid}.opusraw"
            self._files[uid] = open(path, "wb")
            self.bytes_written[uid] = 0
            self.first_seen_offset[uid] = max(0.0, time.monotonic() - self.session_start)

        f = self._files[uid]
        seq = getattr(data.packet, "sequence", 0) & 0xFFFF
        arrival_ms = max(0, round((time.monotonic() - self.session_start) * 1000)) & 0xFFFFFFFF
        # framing: [4-byte arrival ms][2-byte RTP sequence][4-byte length][opus
        # payload]. The sequence number lets decode sort/dedupe a single
        # speaker's own stream; the arrival timestamp lets it interleave
        # *across* speakers in true chronological order for DAVE decrypt —
        # feeding a shared MLS group session's decrypt() calls in the order
        # they actually happened live, not batched one speaker at a time.
        f.write(arrival_ms.to_bytes(4, "little"))
        f.write(seq.to_bytes(2, "little"))
        f.write(len(opus_bytes).to_bytes(4, "little"))
        f.write(opus_bytes)
        self.bytes_written[uid] = self.bytes_written.get(uid, 0) + len(opus_bytes)

    def cleanup(self) -> None:
        log.info(
            "session packet summary: total=%d no_user=%d dave_active=%s "
            "resolved=%d raw_bytes_per_user=%s ssrcs_per_user=%s",
            self.pkt_total, self.pkt_no_user, self.dave_session is not None,
            self.pkt_total - self.pkt_no_user, self.bytes_written, self.ssrcs_seen,
        )
        for f in self._files.values():
            try:
                f.close()
            except Exception:
                log.warning("error closing raw opus file", exc_info=True)


def _read_raw_frames(raw_path: Path) -> list[tuple[int, int, bytes]]:
    """Parse a captured `.opusraw` file into (arrival_ms, rtp_sequence, payload) triples."""
    frames = []
    with open(raw_path, "rb") as f:
        while True:
            header = f.read(10)  # 4-byte arrival ms + 2-byte sequence + 4-byte length
            if len(header) < 10:
                break
            arrival_ms = int.from_bytes(header[0:4], "little")
            seq = int.from_bytes(header[4:6], "little")
            length = int.from_bytes(header[6:10], "little")
            payload = f.read(length)
            if len(payload) < length:
                break
            frames.append((arrival_ms, seq, payload))
    return frames


def _order_frames(frames: list[tuple[int, int, bytes]]) -> list[tuple[int, bytes]]:
    """Sort one speaker's captured frames into true RTP sequence order
    (packets can arrive/get processed out of order) and drop exact-duplicate
    sequence numbers (retransmits), keeping the last copy seen. Handles the
    16-bit sequence counter wrapping around mid-session. Returns
    (arrival_ms, payload) pairs in that order."""
    if not frames:
        return []
    by_seq: dict[int, tuple[int, bytes]] = {}
    for arrival_ms, seq, payload in frames:
        by_seq[seq] = (arrival_ms, payload)  # last write wins on a duplicate sequence

    seqs = sorted(by_seq.keys())
    # unwrap 16-bit sequence numbers into a monotonic space so sorting
    # across a wraparound (65535 -> 0) stays correct
    unwrapped: list[tuple[int, int]] = []
    offset = 0
    prev = None
    for s in seqs:
        if prev is not None and s < prev - 32768:
            offset += 65536
        unwrapped.append((s + offset, s))
        prev = s
    unwrapped.sort(key=lambda t: t[0])
    return [by_seq[s] for _, s in unwrapped]


def _decode_all_speakers(raw_files: list[Path], wav_paths: dict[int, Path], dave_session=None) -> None:
    """Decode every speaker's raw capture together, applying DAVE decrypt in
    true chronological order *across all speakers*, not one speaker's whole
    file at a time. A shared MLS group session's per-sender ratchets are
    meant to be driven roughly in the order things actually happened live;
    batching one speaker's entire call before starting the next is a very
    different order than reality and is the leading suspect for audio
    crossing between speakers' files despite the raw capture itself being
    proven correctly separated by SSRC. Runs after the call ends, so there's
    no socket to starve no matter how long this takes."""
    from discord.ext.voice_recv.opus import Decoder as OpusDecoder

    # merge every speaker's frames into one true-chronological timeline
    global_frames: list[tuple[int, int, bytes]] = []  # (arrival_ms, uid, payload)
    for raw in raw_files:
        uid = int(raw.stem)
        for arrival_ms, payload in _order_frames(_read_raw_frames(raw)):
            global_frames.append((arrival_ms, uid, payload))
    global_frames.sort(key=lambda t: t[0])

    dave_active = dave_session is not None and dave_session.ready
    decoders: dict[int, "OpusDecoder"] = {}
    writers: dict[int, "wave.Wave_write"] = {}
    stats: dict[int, dict] = {}

    try:
        for arrival_ms, uid, payload in global_frames:
            st = stats.setdefault(uid, {"frames": 0, "bad": 0, "dave_failed": 0, "concealed": 0})
            st["frames"] += 1
            if uid not in decoders:
                decoders[uid] = OpusDecoder()
                w = wave.open(str(wav_paths[uid]), "wb")
                w.setnchannels(CHANNELS)
                w.setsampwidth(SAMPLE_WIDTH)
                w.setframerate(SAMPLING_RATE)
                writers[uid] = w
            decoder = decoders[uid]

            to_decode = payload
            if dave_active:
                try:
                    decrypted = dave_session.decrypt(uid, davey.MediaType.audio, payload)
                except Exception:
                    decrypted = None
                if not decrypted:
                    st["dave_failed"] += 1
                    to_decode = None  # falls through to PLC below

            pcm = None
            if to_decode is not None:
                try:
                    pcm = decoder.decode(to_decode, fec=False)
                except discord.opus.OpusError:
                    st["bad"] += 1
                    pcm = None
            if pcm is None:
                # A frame that failed decrypt/decode still occupies a real
                # 20ms slot in time. Skipping it outright used to just drop
                # that slot — every frame after it then gets appended
                # immediately, shifting the whole rest of the track earlier
                # and sounding like a hard skip. Concealing it with Opus's
                # own packet-loss-concealment keeps the timing correct and
                # sounds like a brief fade instead of a cut.
                try:
                    pcm = decoder.decode(None, fec=False)
                    st["concealed"] += 1
                except discord.opus.OpusError:
                    continue  # decoder has no state to conceal from yet — nothing to write
            writers[uid].writeframes(pcm)
    finally:
        for w in writers.values():
            try:
                w.close()
            except Exception:
                pass

    for uid, st in stats.items():
        if st["bad"] or st["dave_failed"]:
            log.warning(
                "uid=%s: %d/%d frames failed Opus decode, %d/%d failed DAVE decrypt "
                "(%d concealed via PLC instead of dropped)",
                uid, st["bad"], st["frames"], st["dave_failed"], st["frames"], st["concealed"],
            )


def _run_ffmpeg(args: list[str]) -> None:
    proc = subprocess.run(args, capture_output=True)
    if proc.returncode != 0:
        log.error("ffmpeg failed: %s", proc.stderr.decode(errors="replace")[-2000:])
        raise RuntimeError("ffmpeg transcode failed")


def _transcode_to_opus(wav_path: Path) -> Path:
    out = wav_path.with_suffix(".ogg")
    _run_ffmpeg(["ffmpeg", "-y", "-i", str(wav_path), "-c:a", "libopus", "-b:a", "48k", str(out)])
    return out


def _mix_tracks(tracks: list[tuple[Path, float]], out_path: Path) -> Path:
    """Mix per-speaker WAVs into one file, shifting each track by how many
    seconds into the session that speaker's first packet arrived — done
    here with ffmpeg's own `adelay`, not baked into the raw capture — the
    live capture path (RawOpusSink) does nothing but append bytes; all
    timing math happens here, after the fact."""
    if len(tracks) == 1:
        p, _ = tracks[0]
        _run_ffmpeg(["ffmpeg", "-y", "-i", str(p), "-c:a", "libopus", "-b:a", "48k", str(out_path)])
        return out_path

    args = ["ffmpeg", "-y"]
    filter_parts = []
    for i, (p, offset) in enumerate(tracks):
        args += ["-i", str(p)]
        delay_ms = max(0, round(offset * 1000))
        filter_parts.append(f"[{i}:a]adelay={delay_ms}|{delay_ms}[a{i}]")
    mixed_inputs = "".join(f"[a{i}]" for i in range(len(tracks)))
    filter_complex = (
        ";".join(filter_parts)
        + f";{mixed_inputs}amix=inputs={len(tracks)}:duration=longest:dropout_transition=2[aout]"
    )
    args += ["-filter_complex", filter_complex, "-map", "[aout]", "-c:a", "libopus", "-b:a", "64k", str(out_path)]
    _run_ffmpeg(args)
    return out_path


async def _finish_session(guild_id: int) -> dict:
    session = _sessions.pop(guild_id, None)
    if not session:
        return {"ok": False, "error": "no active session"}

    vc: "voice_recv.VoiceRecvClient" = session["vc"]
    sink: RawOpusSink = session["sink"]

    task = session.get("auto_stop_task")
    if task and not task.done():
        task.cancel()

    try:
        vc.stop_listening()
    except Exception:
        log.warning("stop_listening failed", exc_info=True)
    sink.cleanup()
    try:
        await vc.disconnect(force=True)
    except Exception:
        log.warning("disconnect failed", exc_info=True)

    workdir: Path = session["workdir"]
    duration = time.monotonic() - session["started_at"]

    # Now that the call is over and nothing is time-critical, decode every
    # speaker's raw Opus capture together, in true chronological order.
    raw_files = sorted(workdir.glob("*.opusraw"))
    if raw_files:
        wav_paths = {int(raw.stem): raw.with_suffix(".wav") for raw in raw_files}
        try:
            _decode_all_speakers(raw_files, wav_paths, sink.dave_session)
        except Exception:
            log.exception("failed to decode session in %s", workdir)
        if not _cfg("VOICELOG_KEEP_RAW_WAV"):
            for raw in raw_files:
                try:
                    raw.unlink()
                except OSError:
                    pass
    wav_files = sorted(workdir.glob("*.wav"))

    result_files: list[Path] = []
    if not wav_files:
        summary = "No audio was captured (nobody spoke, or everyone was server-muted)."
    elif session["mode"] == "mixed":
        tracks = [(p, sink.first_seen_offset.get(int(p.stem), 0.0)) for p in wav_files]
        result_files = [_mix_tracks(tracks, workdir / "mixed.ogg")]
        summary = f"{len(wav_files)} speaker(s), mixed into one track."
    else:
        result_files = [_transcode_to_opus(p) for p in wav_files]
        summary = f"{len(wav_files)} speaker(s), one file each."

    if not _cfg("VOICELOG_KEEP_RAW_WAV"):
        for p in wav_files:
            try:
                p.unlink()
            except OSError:
                pass

    manifest = {
        "session_id": session["session_id"],
        "guild_id": guild_id,
        "channel_id": session["channel_id"],
        "requested_by": session["requested_by"],
        "mode": session["mode"],
        "duration_seconds": round(duration, 1),
        "participants": sink.participants,
        "files": [str(p.relative_to(RECORDINGS_DIR)) for p in result_files],
    }
    (workdir / "manifest.json").write_text(json.dumps(manifest, indent=2))

    log_channel = bot.get_channel(session["log_channel_id"])
    if log_channel is not None:
        embed = discord.Embed(
            title="🔴 Voice recording finished",
            description=(
                f"**Channel:** <#{session['channel_id']}>\n"
                f"**Duration:** {int(duration // 60)}m {int(duration % 60)}s\n"
                f"**Mode:** {session['mode']}\n"
                f"**Speakers:** {', '.join(sink.participants.values()) or 'none'}\n"
                f"{summary}"
            ),
            color=0xE74C3C,
        )
        MAX_UPLOAD = 24 * 1024 * 1024  # stay under Discord's default 25MB cap
        to_attach = [p for p in result_files if p.stat().st_size < MAX_UPLOAD]
        too_big = [p for p in result_files if p.stat().st_size >= MAX_UPLOAD]
        if too_big:
            embed.add_field(
                name="Saved server-side (too large to upload)",
                value="\n".join(
                    f"`recordings/{p.relative_to(RECORDINGS_DIR)}` "
                    f"({p.stat().st_size // 1024 // 1024} MB)"
                    for p in too_big
                ),
                inline=False,
            )
        try:
            await log_channel.send(
                embed=embed,
                files=[discord.File(str(p), filename=p.name) for p in to_attach] or None,
            )
        except Exception:
            log.exception("failed to post recording results to log channel")

    log.info("finished recording guild=%s session=%s", guild_id, session["session_id"])
    return {"ok": True, "manifest": manifest}


async def _auto_stop_after(guild_id: int, minutes: int):
    try:
        await asyncio.sleep(minutes * 60)
        log.info("guild %s hit max duration (%sm) — auto-stopping", guild_id, minutes)
        await _finish_session(guild_id)
    except asyncio.CancelledError:
        pass


# ── loopback control API ──────────────────────────────────────────────────
routes = web.RouteTableDef()


def _authorized(request: web.Request) -> bool:
    return request.headers.get("X-Auth") == API_SECRET


@routes.post("/start")
async def http_start(request: web.Request):
    if not _authorized(request):
        return web.json_response({"ok": False, "error": "unauthorized"}, status=401)
    body = await request.json()
    guild_id = int(body["guild_id"])
    channel_id = int(body["channel_id"])

    if guild_id in _sessions:
        return web.json_response({"ok": False, "error": "already recording in this guild"}, status=409)

    guild = bot.get_guild(guild_id)
    channel = guild.get_channel(channel_id) if guild else None
    if not guild:
        return web.json_response({"ok": False, "error": "recorder bot is not in that server"}, status=404)
    if not isinstance(channel, discord.VoiceChannel):
        return web.json_response({"ok": False, "error": "voice channel not found"}, status=404)

    perms = channel.permissions_for(guild.me)
    if not (perms.connect and perms.speak):
        return web.json_response(
            {"ok": False, "error": "recorder bot lacks Connect/Speak permission in that channel"},
            status=403,
        )

    session_id = body.get("session_id") or uuid.uuid4().hex
    workdir = RECORDINGS_DIR / str(guild_id) / session_id
    workdir.mkdir(parents=True, exist_ok=True)

    try:
        vc = await channel.connect(cls=voice_recv.VoiceRecvClient)
    except Exception as e:
        log.exception("failed to join voice channel")
        return web.json_response({"ok": False, "error": f"failed to join voice channel: {e}"}, status=500)

    # Voice RTP arrives as a burst of small UDP packets. The stock kernel
    # receive buffer is easily overrun (confirmed: /proc/net/snmp Udp
    # RcvbufErrors climbing into the thousands, losing >90% of a session's
    # audio) — request a much bigger one on this socket explicitly, don't
    # rely on the OS default alone.
    try:
        # vc.socket is legacy and stays discord.utils.MISSING — the real
        # socket lives on the internal connection-state object.
        sock = getattr(getattr(vc, "_connection", None), "socket", None)
        if sock is not None and sock is not discord.utils.MISSING:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 8 * 1024 * 1024)
            actual = sock.getsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF)
            log.info("voice socket SO_RCVBUF requested=8MB actual=%d bytes", actual)
        else:
            log.warning("could not find vc._connection.socket to size the receive buffer")
    except Exception:
        log.exception("failed to enlarge voice socket receive buffer")

    mode = body.get("mode") if body.get("mode") in ("per_speaker", "mixed") else "per_speaker"

    # discord.py core negotiates the full DAVE/MLS handshake on its own
    # (davey is installed) — grab a reference to the session it's managing.
    # It may not be `.ready` yet the instant we grab it (the handshake
    # finishes asynchronously over the next few websocket messages); the
    # sink checks `.ready` per-packet rather than assuming it's done here.
    dave_session = getattr(getattr(vc, "_connection", None), "dave_session", None)
    log.info("dave_session present=%s (HAS_DAVE=%s)", dave_session is not None, HAS_DAVE)

    started_at = time.monotonic()
    sink = RawOpusSink(workdir, started_at, dave_session=dave_session)
    vc.listen(sink)

    session = {
        "vc": vc,
        "sink": sink,
        "session_id": session_id,
        "log_channel_id": int(body["log_channel_id"]),
        "mode": mode,
        "workdir": workdir,
        "started_at": started_at,
        "requested_by": body.get("requested_by"),
        "channel_id": channel_id,
    }
    session["auto_stop_task"] = asyncio.create_task(_auto_stop_after(guild_id, _SAFETY_CAP_MINUTES))
    _sessions[guild_id] = session
    log.info("started recording guild=%s channel=%s mode=%s (runs until stopped, %sm safety cap)",
              guild_id, channel_id, mode, _SAFETY_CAP_MINUTES)
    return web.json_response({"ok": True, "session_id": session_id})


@routes.post("/stop")
async def http_stop(request: web.Request):
    if not _authorized(request):
        return web.json_response({"ok": False, "error": "unauthorized"}, status=401)
    body = await request.json()
    guild_id = int(body["guild_id"])
    result = await _finish_session(guild_id)
    return web.json_response(result, status=200 if result["ok"] else 404)


@routes.get("/status")
async def http_status(request: web.Request):
    if not _authorized(request):
        return web.json_response({"ok": False, "error": "unauthorized"}, status=401)
    guild_id = int(request.query.get("guild_id", 0))
    session = _sessions.get(guild_id)
    if not session:
        return web.json_response({"active": False})
    return web.json_response({
        "active": True,
        "channel_id": session["channel_id"],
        "mode": session["mode"],
        "elapsed_seconds": round(time.monotonic() - session["started_at"], 1),
        "speakers": list(session["sink"].participants.values()),
    })


@routes.get("/health")
async def http_health(request: web.Request):
    return web.json_response({"ok": True, "ready": bot.is_ready(), "sessions": len(_sessions)})


@routes.get("/whoami")
async def http_whoami(request: web.Request):
    if not _authorized(request):
        return web.json_response({"ok": False, "error": "unauthorized"}, status=401)
    if not bot.is_ready() or not bot.user:
        return web.json_response({"ok": False, "error": "not logged in yet"}, status=503)
    guild_id = request.query.get("guild_id")
    in_guild = False
    if guild_id:
        g = bot.get_guild(int(guild_id))
        in_guild = bool(g and g.get_member(bot.user.id))
    return web.json_response({
        "ok": True,
        "id": bot.user.id,
        "name": str(bot.user),
        "guild_count": len(bot.guilds),
        "in_guild": in_guild,
    })


async def _run_api():
    app = web.Application()
    app.add_routes(routes)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, API_HOST, API_PORT)
    await site.start()
    log.info("control API listening on %s:%s (loopback only)", API_HOST, API_PORT)


@bot.event
async def on_ready():
    log.info("Voice Logs recorder online as %s (%s), in %d guild(s)", bot.user, bot.user.id, len(bot.guilds))


async def main():
    RECORDINGS_DIR.mkdir(parents=True, exist_ok=True)
    async with bot:
        await _run_api()
        try:
            await bot.start(TOKEN)
        except discord.errors.PrivilegedIntentsRequired:
            log.error(
                "Discord rejected login: the SERVER MEMBERS intent isn't enabled for "
                "this bot application yet. Fix: discord.com/developers/applications -> "
                "this app -> Bot tab -> Privileged Gateway Intents -> enable "
                "SERVER MEMBERS INTENT -> Save Changes, then restart this service."
            )
            raise SystemExit(1)


if __name__ == "__main__":
    asyncio.run(main())
