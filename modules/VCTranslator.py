"""
VCTranslator.py
===============
Single-file disnake.py cog for live VC transcription + translation.
Designed as a one-of-one recreation of https://codeberg.org/scripty-bot/scripty
in Python, structured in clean logical sections within a single module.

Sections
--------
  [1] IMPORTS & OPTIONAL DEPS
  [2] WINDOWS PLATFORM BOOTSTRAP  (Opus DLL + FFmpeg discovery)
  [3] CONSTANTS & CONFIG SCHEMA
  [4] CONFIG PERSISTENCE
  [5] TEXT UTILITIES
  [6] OPUS CORRUPTION GUARD PATCH
  [7] PER-USER AUDIO SINK         (disnake-ext-voice-recv)
  [8] TRANSCRIPTION ENGINE        (Whisper → Google fallback)
  [9] TRANSLATION ENGINE          (deep-translator → LibreTranslate fallback)
  [10] SESSION MANAGER            (start / stop / restart)
  [11] COG & SLASH/PREFIX COMMANDS
  [12] SETUP ENTRY POINT

Install
-------
  pip install -U disnake.py disnake-ext-voice-recv PyNaCl aiohttp deep-translator SpeechRecognition
  pip install -U openai-whisper numpy   # optional but recommended
  # Put ffmpeg.exe in PATH or alongside libopus-0.dll
"""

from __future__ import annotations

# ============================================================
# [1] IMPORTS & OPTIONAL DEPS
# ============================================================

import asyncio
try:
    import audioop
except ImportError:
    import audioop_lts as audioop  # type: ignore  # Python 3.13+ shim
import importlib
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import wave
from collections import defaultdict, deque
from pathlib import Path
from typing import Any, Deque, Dict, List, Optional, Tuple

import aiohttp
import disnake
from disnake.ext import commands

try:
    voice_recv = importlib.import_module("disnake.ext.voice_recv")
    AudioSink = getattr(voice_recv, "AudioSink")
    VoiceRecvClient = getattr(voice_recv, "VoiceRecvClient")
    _VOICE_RECV_OK = True
except Exception:
    try:
        voice_recv = importlib.import_module("discord.ext.voice_recv")
        AudioSink = getattr(voice_recv, "AudioSink")
        VoiceRecvClient = getattr(voice_recv, "VoiceRecvClient")
        _VOICE_RECV_OK = True
    except Exception:
        voice_recv = None          # type: ignore
        AudioSink = object         # type: ignore
        VoiceRecvClient = object   # type: ignore
        _VOICE_RECV_OK = False


class DisnakeVoiceRecvClient(VoiceRecvClient, disnake.VoiceProtocol):  # type: ignore[misc, valid-type]
    """Make discord-ext-voice-recv pass disnake's VoiceProtocol check."""

    pass


def _patch_disnake_voice_connect_kwargs() -> None:
    """
    discord-ext-voice-recv was built for discord.py, whose channel.connect()
    accepts self_deaf/self_mute. Disnake's Connectable.connect() does not.
    Strip those optional kwargs anywhere the receive stack accidentally passes
    them during initial connect or reconnect.
    """
    connectable = getattr(disnake.abc, "Connectable", None)
    if connectable is None or getattr(connectable.connect, "_vcx_accepts_deaf_kwargs", False):
        return

    original_connect = connectable.connect

    async def _compat_connect(self, *args, **kwargs):
        kwargs.pop("self_deaf", None)
        kwargs.pop("self_mute", None)
        return await original_connect(self, *args, **kwargs)

    _compat_connect._vcx_accepts_deaf_kwargs = True  # type: ignore[attr-defined]
    connectable.connect = _compat_connect


_patch_disnake_voice_connect_kwargs()


# ============================================================
# [2] WINDOWS PLATFORM BOOTSTRAP
# ============================================================
# Mirrors scripty's low-level audio backend bootstrap.
# All DLL/binary discovery happens here, before anything else
# touches disnake.py voice internals.

_OPUS_SEARCH_DIRS: List[Path] = [
    # Primary — confirmed location of libopus.dll
    Path(r"C:\Users\Galix\Downloads\Galiximix Release Branch Beta"),
    # Fallback variants in case folder is renamed
    Path(r"C:\Users\Galix\Downloads\Galiximix Release Branch Beta libopus"),
    Path(r"C:\Users\Galix\Downloads\Galiximix Release Branch Beta liubopus"),
    Path(r"C:\Users\Galix\Downloads\Galiximix Release Branch Beta\libopus"),
    Path(r"C:\Users\Galix\Downloads\Galiximix Release Branch Beta\liubopus"),
]
_FFMPEG_SEARCH_DIRS: List[Path] = _OPUS_SEARCH_DIRS + [
    Path(r"C:\Users\Galix\Downloads\Galiximix Release Branch Beta\bin"),
]
# libopus.dll is tried first — that's the confirmed DLL name
_OPUS_DLL_NAMES = ("libopus.dll", "libopus-0.dll", "opus.dll")

_loaded_opus_dll: Optional[str] = None
_ffmpeg_exe: Optional[str] = None


def _expose_dirs_to_windows(dirs: List[Path]) -> None:
    if os.name != "nt":
        return
    for folder in dirs:
        try:
            if folder.exists():
                os.add_dll_directory(str(folder))
                os.environ["PATH"] = str(folder) + os.pathsep + os.environ.get("PATH", "")
        except Exception:
            pass


def _load_opus() -> Optional[str]:
    global _loaded_opus_dll
    if _loaded_opus_dll:
        return _loaded_opus_dll
    try:
        from disnake import opus as _opus
        if _opus.is_loaded():
            _loaded_opus_dll = "system-loaded"
            return _loaded_opus_dll
        for folder in _OPUS_SEARCH_DIRS:
            for name in _OPUS_DLL_NAMES:
                path = folder / name
                if path.exists():
                    try:
                        _opus.load_opus(str(path))
                        _loaded_opus_dll = str(path)
                        print(f"[VCTranslator] Opus loaded: {path}")
                        return _loaded_opus_dll
                    except Exception as exc:
                        print(f"[VCTranslator] Opus DLL failed ({path}): {exc}")
    except Exception as exc:
        print(f"[VCTranslator] Opus bootstrap error: {exc}")
    return None


def find_ffmpeg() -> Optional[str]:
    global _ffmpeg_exe
    if _ffmpeg_exe:
        return _ffmpeg_exe
    for folder in _FFMPEG_SEARCH_DIRS:
        for name in ("ffmpeg.exe", "ffmpeg"):
            candidate = folder / name
            if candidate.exists():
                _ffmpeg_exe = str(candidate)
                return _ffmpeg_exe
    found = shutil.which("ffmpeg")
    if found:
        _ffmpeg_exe = found
    return _ffmpeg_exe


# Run bootstrap at import time (safe on Linux/macOS — no-ops there).
_expose_dirs_to_windows(_OPUS_SEARCH_DIRS + _FFMPEG_SEARCH_DIRS)
_load_opus()


# ============================================================
# [3] CONSTANTS & CONFIG SCHEMA
# ============================================================

BASE_DIR = Path(__file__).resolve().parents[1]
CONFIG_PATH = BASE_DIR / "Servers" / "vc_translator_config.json"

OUTPUT_CHANNEL_TYPES = (
    disnake.TextChannel,
    disnake.VoiceChannel,
    disnake.StageChannel,
    disnake.Thread,
)

DEFAULT_GUILD_CONFIG: Dict[str, Any] = {
    # Core toggles
    "enabled": False,
    "translate_enabled": True,
    # Channel IDs
    "voice_channel_id": None,
    "output_channel_id": None,
    # Language
    "source_language": "auto",
    "target_language": "en",
    # Transcription backend: "whisper" | "google" | "auto"
    "transcription_backend": "whisper",
    "whisper_model": "base",
    # Audio / VAD tuning
    "chunk_seconds": 4,
    "min_rms": 250,
    "min_peak": 1000,
    "silence_flush_ms": 900,
    # Debug
    "debug_upload_wav": False,
}


# ============================================================
# [4] CONFIG PERSISTENCE
# ============================================================

def _load_json(path: Path) -> Dict[str, Any]:
    if not path.exists():
        return {}
    try:
        with path.open("r", encoding="utf-8") as fp:
            data = json.load(fp)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_json(path: Path, data: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fp:
        json.dump(data, fp, indent=2, ensure_ascii=False)


def _get_guild_config(store: Dict[str, Any], guild_id: int) -> Dict[str, Any]:
    """Return a config dict for guild_id, merging defaults with stored values."""
    gid = str(guild_id)
    cfg = dict(DEFAULT_GUILD_CONFIG)
    stored = store.get(gid, {})
    if isinstance(stored, dict):
        cfg.update(stored)
    store[gid] = cfg
    return cfg


# ============================================================
# [5] TEXT UTILITIES
# ============================================================

def _clean_lang(value: str, *, allow_auto: bool = False) -> str:
    value = (value or "").strip().lower().replace("_", "-")
    if allow_auto and value == "auto":
        return "auto"
    if not value or len(value) > 16:
        raise ValueError("Use a short language code like en, es, fr, ja, ko, or auto.")
    if not all(ch.isalpha() or ch == "-" for ch in value):
        raise ValueError("Language codes may only contain letters or hyphens.")
    return value


def _normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s']", " ", (text or "").lower())).strip()


# Matches scripty's heuristic: drop hallucinated/noise transcripts
_NOISE_PHRASES = {"thanks", "thank you", "okay", "ok", "i'm sorry", "im sorry"}

def _looks_like_noise(text: str) -> bool:
    cleaned = re.sub(r"\s+", " ", (text or "")).strip()
    if not cleaned:
        return True
    words = [_normalize_text(w) for w in cleaned.split() if _normalize_text(w)]
    if len(words) <= 2 and _normalize_text(cleaned) in _NOISE_PHRASES:
        return True
    if len(words) >= 8 and len(set(words)) / max(1, len(words)) < 0.35:
        return True
    alpha = sum(1 for c in cleaned if c.isalpha())
    return len(cleaned) >= 10 and alpha / max(1, len(cleaned)) < 0.15


# ============================================================
# [6] OPUS CORRUPTION GUARD PATCH
# ============================================================
# disnake-ext-voice-recv can crash the entire listener on a single
# corrupted RTP/Opus packet. This patch makes it log and skip instead.

def _patch_opus_corruption_guard() -> None:
    """
    Monkey-patch PacketDecoder._decode_packet so that corrupted Opus
    packets produce a silent PCM frame and increment a counter rather
    than killing the listener thread.

    Mirrors scripty's equivalent recover-from-corruption logic.
    """
    try:
        opus_module = importlib.import_module("disnake.ext.voice_recv.opus")
        PacketDecoder = getattr(opus_module, "PacketDecoder")
    except Exception:
        try:
            opus_module = importlib.import_module("discord.ext.voice_recv.opus")
            PacketDecoder = getattr(opus_module, "PacketDecoder")
        except Exception:
            return

    try:
        from disnake.opus import Decoder, OpusError
    except Exception:
        return

    if getattr(PacketDecoder, "_vcx_corruption_guard", False):
        return

    _original = PacketDecoder._decode_packet

    def _guarded(self, packet):
        try:
            return _original(self, packet)
        except Exception as exc:
            text = f"{type(exc).__name__}: {exc}".lower()
            recoverable = (
                isinstance(exc, OpusError)
                or any(kw in text for kw in ("corrupt", "invalid packet", "opus"))
            )
            if not recoverable:
                raise
            # Reset the per-user decoder state.
            try:
                self._decoder = None if self.sink.wants_opus() else Decoder()
            except Exception:
                try:
                    self._decoder = Decoder()
                except Exception:
                    pass
            # Bump counter on the session if accessible.
            try:
                cog = getattr(getattr(self, "sink", None), "cog", None)
                guild_id = getattr(getattr(self, "sink", None), "guild_id", None)
                if cog and guild_id:
                    session = cog.sessions.get(guild_id)
                    if session is not None:
                        session["corrupt_packets"] = int(session.get("corrupt_packets", 0)) + 1
                        session["last_error"] = (
                            f"Skipped corrupt Opus packet: {type(exc).__name__}: {exc}"
                        )[:300]
            except Exception:
                pass
            # Return 20 ms of silence (stereo 48 kHz s16le = 3840 bytes).
            return packet, b"\x00" * 3840

    PacketDecoder._decode_packet = _guarded
    PacketDecoder._vcx_corruption_guard = True


# ============================================================
# [7] PER-USER AUDIO SINK
# ============================================================
# Mirrors scripty_audio_handler: captures disnake RTP audio,
# tracks speakers by disnake user ID (never by mixed stream),
# applies VAD gating, and flushes per-user PCM chunks to the cog queue.

class PerUserAudioSink(AudioSink):
    """
    Receives decoded disnake PCM frames from disnake-ext-voice-recv,
    buffers them per disnake user ID, and flushes chunks to the cog's
    audio processing queue when:
      - the buffer fills to chunk_seconds, OR
      - silence_flush_ms of silence follows the last voiced frame.

    Speaker identity comes from the disnake user object attached to each
    RTP packet — never from mixing or guessing.
    """

    SAMPLE_RATE = 48000
    CHANNELS = 2

    def __init__(self, cog: "ScriptyTranscriber", guild_id: int) -> None:
        if AudioSink is not object:
            super().__init__()
        self.cog = cog
        self.guild_id = guild_id
        # Per-user state
        self.buffers: Dict[int, bytearray] = defaultdict(bytearray)
        self.last_voice_at: Dict[int, float] = {}
        self.recent_rms: Dict[int, Deque[int]] = defaultdict(lambda: deque(maxlen=12))
        # Stats (mirrors scripty's receive-side metrics)
        self.stats: Dict[str, Any] = {
            "packets": 0,
            "pcm_bytes": 0,
            "unmapped_packets": 0,
            "bot_packets": 0,
            "quiet_packets": 0,
            "queued_chunks": 0,
            "last_packet_at": None,
            "last_chunk_at": None,
            "users": {},
        }

    def wants_opus(self) -> bool:
        # Receive decoded PCM — ffmpeg handles the resampling/cleanup.
        return False

    def write(self, user: Optional[disnake.User], data: Any) -> None:
        self.stats["packets"] += 1
        self.stats["last_packet_at"] = time.time()

        # Resolve speaker from user arg or data.source; drop unmapped packets.
        source = user or getattr(data, "source", None)
        if source is None:
            self.stats["unmapped_packets"] += 1
            return
        if getattr(source, "bot", False):
            self.stats["bot_packets"] += 1
            return

        pcm = getattr(data, "pcm", None)
        if not pcm:
            self.stats["quiet_packets"] += 1
            return

        cfg = self.cog._get_cfg(self.guild_id)
        min_rms      = int(cfg.get("min_rms", 250))
        min_peak     = int(cfg.get("min_peak", 1000))
        chunk_sec    = max(2, min(15, int(cfg.get("chunk_seconds", 4))))
        silence_ms   = max(200, min(3000, int(cfg.get("silence_flush_ms", 900))))
        max_buf_bytes = self.SAMPLE_RATE * self.CHANNELS * 2 * chunk_sec

        # Voice activity detection on the mono downmix.
        try:
            mono = audioop.tomono(pcm, 2, 0.5, 0.5)
            rms  = audioop.rms(mono, 2)
            peak = audioop.max(mono, 2)
        except Exception:
            rms = peak = 0

        user_id = int(source.id)
        u = self.stats["users"].setdefault(str(user_id), {
            "name": str(source), "packets": 0, "pcm_bytes": 0,
            "chunks": 0, "last_rms": 0, "last_peak": 0, "last_packet_at": None,
        })
        u["packets"]       += 1
        u["pcm_bytes"]     += len(pcm)
        u["last_rms"]       = rms
        u["last_peak"]      = peak
        u["last_packet_at"] = time.time()
        self.stats["pcm_bytes"] += len(pcm)
        self.recent_rms[user_id].append(rms)

        now = time.time()
        is_voice = rms >= min_rms and peak >= min_peak

        if is_voice:
            self.last_voice_at[user_id] = now
            self.buffers[user_id].extend(pcm)
        else:
            self.stats["quiet_packets"] += 1
            # Keep a short tail after speech to avoid clipping syllables.
            if now - self.last_voice_at.get(user_id, 0) < 0.55 and self.buffers[user_id]:
                self.buffers[user_id].extend(pcm)
            else:
                # Flush on silence if buffer has content.
                since_voice = now - self.last_voice_at.get(user_id, 0)
                if self.buffers[user_id] and since_voice >= silence_ms / 1000:
                    self._flush(user_id)
                return

        if len(self.buffers[user_id]) >= max_buf_bytes:
            self._flush(user_id, max_bytes=max_buf_bytes)

    def _flush(self, user_id: int, *, max_bytes: Optional[int] = None) -> None:
        buf = self.buffers.get(user_id)
        if not buf:
            return
        min_bytes = self.SAMPLE_RATE * self.CHANNELS * 2  # ~1 second minimum
        if len(buf) < min_bytes:
            buf.clear()
            return
        if max_bytes is None:
            chunk = bytes(buf)
            buf.clear()
        else:
            chunk = bytes(buf[:max_bytes])
            del buf[:max_bytes]
        self.stats["queued_chunks"] += 1
        self.stats["last_chunk_at"] = time.time()
        u = self.stats["users"].setdefault(str(user_id), {})
        u["chunks"] = int(u.get("chunks", 0)) + 1
        self.cog._enqueue_audio(self.guild_id, user_id, chunk, self.SAMPLE_RATE, self.CHANNELS)

    def cleanup(self) -> None:
        for uid in list(self.buffers):
            self._flush(uid)
        self.buffers.clear()


# ============================================================
# [8] TRANSCRIPTION ENGINE
# ============================================================
# Mirrors scripty_decoders + scripty_audio_handler transcription:
#   1. ffmpeg: clean raw disnake PCM → 16 kHz mono WAV
#   2. Whisper (preferred) → Google SpeechRecognition fallback

def _ffmpeg_clean(pcm: bytes, sample_rate: int, channels: int) -> Tuple[Optional[bytes], Optional[str]]:
    """
    Run a disnake PCM buffer through ffmpeg:
      - highpass/lowpass filtering
      - dynamic normalization
      - downsample to 16 kHz mono WAV for ASR

    Returns (wav_bytes, error_string).
    """
    ffmpeg = find_ffmpeg() or "ffmpeg"
    cmd = [
        ffmpeg, "-hide_banner", "-loglevel", "error",
        "-f", "s16le", "-ar", str(sample_rate), "-ac", str(channels), "-i", "pipe:0",
        "-af", "highpass=f=120,lowpass=f=7600,dynaudnorm=f=150:g=8:p=0.8,volume=0.85",
        "-ac", "1", "-ar", "16000", "-f", "wav", "pipe:1",
    ]
    try:
        proc = subprocess.run(cmd, input=pcm, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=12)
        if proc.returncode != 0:
            return None, proc.stderr.decode("utf-8", "ignore")[:300]
        return proc.stdout, None
    except Exception as exc:
        return None, f"ffmpeg error: {type(exc).__name__}: {exc}"


def _transcribe(
    wav_bytes: bytes,
    source_language: str,
    backend: str,
    whisper_model_name: str,
    whisper_cache: Dict[str, Any],
) -> Tuple[Optional[str], Optional[str]]:
    """
    Transcribe a WAV buffer.

    backend: "whisper" | "google" | "auto"
      - "whisper": Whisper only, error on failure
      - "google":  Google SpeechRecognition only
      - "auto":    Whisper → Google fallback

    whisper_cache: mutable dict shared by the cog for model reuse.

    Returns (transcript_text, error_string).
    """
    backend = (backend or "auto").lower().strip()
    if backend not in {"auto", "whisper", "google"}:
        backend = "auto"

    # Quick signal check — skip dead-quiet audio.
    try:
        with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
            raw = wf.readframes(wf.getnframes())
        rms  = audioop.rms(raw, 2)
        peak = audioop.max(raw, 2)
        if rms < 90 or peak < 350:
            return None, f"WAV too quiet (rms={rms}, peak={peak})"
    except Exception:
        rms = peak = 0

    # --- Whisper ---
    if backend in {"auto", "whisper"}:
        try:
            import numpy as np  # noqa: F401 — required by whisper
            import whisper

            name = (whisper_model_name or "base").strip().lower()
            if name not in whisper_cache:
                whisper_cache[name] = whisper.load_model(name)
            model = whisper_cache[name]

            with tempfile.NamedTemporaryFile(suffix=".wav", delete=True) as tmp:
                tmp.write(wav_bytes)
                tmp.flush()
                options: Dict[str, Any] = {
                    "task": "transcribe",
                    "temperature": 0,
                    "condition_on_previous_text": False,
                    "fp16": False,
                    "verbose": False,
                    "no_speech_threshold": 0.72,
                    "logprob_threshold": -1.2,
                    "compression_ratio_threshold": 2.4,
                }
                if source_language != "auto":
                    options["language"] = source_language
                result = model.transcribe(tmp.name, **options)

            segments = result.get("segments") or [] if isinstance(result, dict) else []
            kept = []
            for seg in segments:
                text          = str(seg.get("text") or "").strip()
                no_speech     = float(seg.get("no_speech_prob") or 0)
                avg_logprob   = float(seg.get("avg_logprob") or 0)
                comp          = float(seg.get("compression_ratio") or 0)
                if not text:
                    continue
                if no_speech > 0.82:
                    continue
                if no_speech > 0.62 and avg_logprob < -1.35:
                    continue
                if comp > 2.7:
                    continue
                kept.append(text)

            text = " ".join(kept).strip()
            if text and not _looks_like_noise(text):
                return text, None
            if backend == "whisper":
                return None, f"Whisper returned noise/empty (rms={rms}, peak={peak})"

        except ModuleNotFoundError as exc:
            if backend == "whisper":
                return None, f"Whisper not installed: {exc.name}. Run: pip install openai-whisper numpy"
        except Exception as exc:
            if backend == "whisper":
                return None, f"Whisper failed: {type(exc).__name__}: {exc}"

    # --- Google SpeechRecognition fallback ---
    try:
        import speech_recognition as sr
        recognizer = sr.Recognizer()
        with sr.AudioFile(io.BytesIO(wav_bytes)) as source:
            audio = recognizer.record(source)
        lang = source_language if source_language != "auto" else None
        kwargs = {"language": lang} if lang else {}
        return recognizer.recognize_google(audio, **kwargs).strip(), None
    except Exception as exc:
        return None, f"Google/SpeechRecognition failed: {type(exc).__name__}: {exc}"


# ============================================================
# [9] TRANSLATION ENGINE
# ============================================================
# Mirrors scripty's translation layer:
#   Primary:  deep-translator (GoogleTranslator)
#   Fallback: self-hosted LibreTranslate via LIBRETRANSLATE_URL env var

async def _translate(text:
    str, source: str, target: str) -> str:
    """
    Translate text from source → target language.
    Returns original text on any failure so the pipeline never silently drops output.
    """
    if not text or source == target:
        return text

    # Primary: deep-translator (no API key needed)
    try:
        from deep_translator import GoogleTranslator
        src = "auto" if source == "auto" else source
        return await asyncio.to_thread(
            GoogleTranslator(source=src, target=target).translate, text
        )
    except Exception:
        pass

    # Fallback: self-hosted LibreTranslate
    libre_url = os.getenv("LIBRETRANSLATE_URL", "").strip()
    if libre_url:
        payload: Dict[str, Any] = {"q": text, "source": source, "target": target, "format": "text"}
        api_key = os.getenv("LIBRETRANSLATE_API_KEY", "").strip()
        if api_key:
            payload["api_key"] = api_key
        try:
            async with aiohttp.ClientSession() as http:
                async with http.post(
                    f"{libre_url.rstrip('/')}/translate", json=payload, timeout=aiohttp.ClientTimeout(total=20)
                ) as resp:
                    data = await resp.json()
            return data.get("translatedText") or text
        except Exception:
            pass

    return text


# ============================================================
# [10] SESSION MANAGER (mixed into the cog below)
# ============================================================
# Session lifecycle mirrors scripty_bot_utils VSU event handling:
#   start_session  → connect VoiceRecvClient, attach sink, listen
#   stop_session   → detach sink, disconnect, pop session dict
#   restart_session → used after Opus corruption kills the listener

# (Implemented as methods on ScriptyTranscriber for clean state access.)


# ============================================================
# [11] COG & COMMANDS
# ============================================================

class ScriptyTranscriber(commands.Cog, name="VCTranslator"):
    """
    Live VC transcription + translation.

    Speaker identity is tracked per disnake user ID — never by mixed audio.
    Mirrors https://codeberg.org/scripty-bot/scripty in a single Python cog.
    """

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        # Config store: { "guild_id_str": { ...config dict... } }
        self._config: Dict[str, Any] = _load_json(CONFIG_PATH)
        # Active sessions: { guild_id: { client, sink, stats... } }
        self.sessions: Dict[int, Dict[str, Any]] = {}
        # Whisper model cache: { model_name: whisper.Model }
        self._whisper_cache: Dict[str, Any] = {}
        # Bounded audio processing queue
        self._audio_queue: asyncio.Queue[Tuple[int, int, bytes, int, int]] = asyncio.Queue(maxsize=64)
        self._worker_task: Optional[asyncio.Task] = None

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    async def cog_load(self) -> None:
        _patch_opus_corruption_guard()
        self._worker_task = asyncio.create_task(self._audio_worker(), name="vcx-audio-worker")

    def cog_unload(self) -> None:
        if self._worker_task:
            self._worker_task.cancel()
        for guild_id in list(self.sessions):
            asyncio.create_task(self._stop_session(guild_id))

    # ------------------------------------------------------------------
    # Config helpers
    # ------------------------------------------------------------------

    def _get_cfg(self, guild_id: int) -> Dict[str, Any]:
        return _get_guild_config(self._config, guild_id)

    def _save_cfg(self, guild_id: int, cfg: Dict[str, Any]) -> None:
        self._config[str(guild_id)] = cfg
        _save_json(CONFIG_PATH, self._config)

    # ------------------------------------------------------------------
    # Backend status (used by status embed + start_session guard)
    # ------------------------------------------------------------------

    def _backend_status(self) -> Tuple[bool, str]:
        if not _VOICE_RECV_OK:
            return False, "discord-ext-voice-recv not installed. Run: pip install discord-ext-voice-recv"
        ffmpeg = find_ffmpeg()
        if not ffmpeg:
            return False, "ffmpeg not found. Install ffmpeg or place ffmpeg.exe in the libopus folder."
        return True, f"Ready (ffmpeg: {Path(ffmpeg).name})"

    def _get_helper_bot(self) -> Optional[commands.Bot]:
        tts = self.bot.get_cog("TTS")
        helper = getattr(tts, "helper", None)
        if helper and helper.is_ready():
            return helper
        return None

    async def _get_helper_guild(self, guild_id:
        int) -> Tuple[Optional[disnake.Guild], Optional[str]]:
        helper = self._get_helper_bot()
        if not helper:
            return None, "Helper bot is not online yet. Check HELPER_BOT_TOKEN and wait for the helper ready message."
        helper_guild = helper.get_guild(guild_id)
        if helper_guild:
            return helper_guild, None
        try:
            helper_guild = await helper.fetch_guild(guild_id)
        except Exception as exc:
            return None, f"Helper bot is not in this server or cannot fetch it: {type(exc).__name__}: {exc}"
        return helper_guild, None

    async def _disconnect_voice_client(self, client:
        Any) -> None:
        if not client:
            return
        try:
            if hasattr(client, "stop_listening") and client.is_listening():
                client.stop_listening()
        except Exception:
            pass
        try:
            await client.disconnect(force=True)
        except TypeError:
            try:
                await client.disconnect()
            except Exception:
                pass
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Audio queue & worker (mirrors scripty's async task model)
    # ------------------------------------------------------------------

    def _enqueue_audio(self, guild_id: int, user_id: int, pcm: bytes, rate: int, ch: int) -> None:
        try:
            self._audio_queue.put_nowait((guild_id, user_id, pcm, rate, ch))
        except asyncio.QueueFull:
            s = self.sessions.get(guild_id)
            if s:
                s["last_error"] = "Audio queue full — chunk dropped"

    async def _audio_worker(self) -> None:
        while True:
            item = await self._audio_queue.get()
            try:
                await self._process_chunk(*item)
            except Exception as exc:
                s = self.sessions.get(item[0])
                if s:
                    s["last_error"] = f"Worker error: {type(exc).__name__}: {exc}"[:300]
            finally:
                self._audio_queue.task_done()

    async def _process_chunk(
        self, guild_id: int, user_id: int, pcm: bytes, sample_rate: int, channels: int
    ) -> None:
        cfg = self._get_cfg(guild_id)
        s   = self.sessions.get(guild_id)
        if s:
            s["processed_chunks"] = int(s.get("processed_chunks", 0)) + 1

        # Step 1: ffmpeg clean → WAV
        wav, err = await asyncio.to_thread(_ffmpeg_clean, pcm, sample_rate, channels)
        if not wav:
            if s:
                s["empty_chunks"] = int(s.get("empty_chunks", 0)) + 1
                s["last_error"]   = err or "ffmpeg produced no output"
            return

        # Step 2: Transcribe
        text, err = await asyncio.to_thread(
            _transcribe,
            wav,
            cfg.get("source_language", "auto"),
            cfg.get("transcription_backend", "whisper"),
            cfg.get("whisper_model", "base"),
            self._whisper_cache,
        )
        if not text:
            if s:
                s["empty_chunks"] = int(s.get("empty_chunks", 0)) + 1
                s["last_error"]   = err or "No speech recognized"
            return

        # Step 3: Dedup — suppress identical transcripts within 18 s per user
        norm = _normalize_text(text)
        if s:
            recent = s.setdefault("recent_transcripts", {})
            key    = str(user_id)
            prev   = recent.get(key)
            now    = time.time()
            if prev and prev.get("text") == norm and now - float(prev.get("at", 0)) < 18:
                s["last_error"] = f"Dedup suppressed: {text[:80]}"
                return
            recent[key] = {"text": norm, "at": now}
            s["transcribed_chunks"] = int(s.get("transcribed_chunks", 0)) + 1
            s["last_text"]  = text[:200]
            s["last_error"] = None

        # Step 4: Publish to output channel
        wav_attach = wav if cfg.get("debug_upload_wav") else None
        await self._publish(guild_id, user_id, text, wav_attach)

    # ------------------------------------------------------------------
    # Publish (send transcript to output channel)
    # ------------------------------------------------------------------

    async def _publish(
        self, guild_id: int, user_id: int, text: str, wav_bytes: Optional[bytes] = None
    ) -> None:
        cfg    = self._get_cfg(guild_id)
        guild  = self.bot.get_guild(guild_id)
        if not guild:
            return
        output = guild.get_channel(cfg.get("output_channel_id") or 0)
        if not isinstance(output, OUTPUT_CHANNEL_TYPES):
            return

        # Translate if enabled
        translated = text
        if cfg.get("translate_enabled"):
            translated = await _translate(text, cfg.get("source_language", "auto"), cfg.get("target_language", "en"))

        member = guild.get_member(user_id)
        name   = member.display_name if member else f"User {user_id}"
        safe   = disnake.utils.escape_markdown(name)

        if translated and translated != text:
            content = f"**{safe}**: {translated}\n-# Original: {text}"
        else:
            content = f"**{safe}**: {text}"

        files: List[disnake.File] = []
        if wav_bytes:
            fname = f"vcx_{guild_id}_{user_id}_{int(time.time())}.wav"
            files.append(disnake.File(io.BytesIO(wav_bytes), filename=fname))

        await output.send(content[:1900], files=files, allowed_mentions=disnake.AllowedMentions.none())

    # ------------------------------------------------------------------
    # Session lifecycle
    # ------------------------------------------------------------------

    async def _start_session(self, guild:
        disnake.Guild, requester: Any) -> str:
        cfg = self._get_cfg(guild.id)
        cfg["enabled"] = True

        # Validate output channel
        output = guild.get_channel(cfg.get("output_channel_id") or 0)
        if not isinstance(output, OUTPUT_CHANNEL_TYPES):
            return (
                "Set an output channel first: `vcx output #channel` "
                "or run `vcx join` inside the channel you want captions posted in."
            )

        # Resolve voice channel
        voice = guild.get_channel(cfg.get("voice_channel_id") or 0)
        if voice is None and isinstance(requester, disnake.Member) and requester.voice:
            voice = requester.voice.channel
            cfg["voice_channel_id"] = voice.id
            self._save_cfg(guild.id, cfg)
        if not isinstance(voice, (disnake.VoiceChannel, disnake.StageChannel)):
            return "Join a voice channel first, then run `vcx join`, or set one with `vcx voice #channel`."

        if guild.id in self.sessions:
            return "Already running. Use `vcx leave` first."

        ok, note = self._backend_status()
        if not ok:
            return f"Backend not ready: {note}"

        helper_guild, helper_error = await self._get_helper_guild(guild.id)
        if helper_error or not helper_guild:
            return f"Helper bot not ready: {helper_error}"

        helper_voice = helper_guild.get_channel(voice.id)
        if not isinstance(helper_voice, (disnake.VoiceChannel, disnake.StageChannel)):
            return (
                "Helper bot cannot see that voice channel. Make sure the helper bot is in this server "
                "and has permission to view/connect/speak in the VC."
            )

        try:
            existing = helper_guild.voice_client
            if existing:
                await self._disconnect_voice_client(existing)
                await asyncio.sleep(0.5)

            client = await helper_voice.connect(cls=DisnakeVoiceRecvClient)
            sink   = PerUserAudioSink(self, guild.id)

            session: Dict[str, Any] = {
                "client": client,
                "sink":   sink,
                "listener":          "helper bot",
                "helper_guild_id":   helper_guild.id,
                "voice_channel_id":  voice.id,
                "started_at":        time.time(),
                "processed_chunks":  0,
                "transcribed_chunks": 0,
                "empty_chunks":      0,
                "corrupt_packets":   0,
                "restart_attempts":  0,
                "last_text":         None,
                "last_error":        None,
                "recent_transcripts": {},
            }
            self.sessions[guild.id] = session

            def _after(error: Optional[Exception]) -> None:
                if not error:
                    return
                s = self.sessions.get(guild.id)
                if s:
                    s["last_error"] = f"Listener stopped: {type(error).__name__}: {error}"[:300]
                    # Auto-restart on Opus corruption (up to 3 times)
                    if "corrupt" in str(error).lower() or "opus" in str(error).lower():
                        attempts = int(s.get("restart_attempts", 0))
                        if attempts < 3:
                            s["restart_attempts"] = attempts + 1
                            asyncio.run_coroutine_threadsafe(
                                self._restart_session(guild, requester, delay=1.5),
                                self.bot.loop,
                            )

            client.listen(sink, after=_after)
            await output.send(
                f"🎙️ VCTranslator started in {voice.mention}. "
                f"The helper bot is listening; main bot commands still control it."
            )
            return f"Started in {voice.mention}. Output: {output.mention}"

        except Exception as exc:
            self.sessions.pop(guild.id, None)
            return f"Failed to start: {type(exc).__name__}: {exc}"

    async def _stop_session(self, guild_id:
        int) -> str:
        session = self.sessions.pop(guild_id, None)
        if not session:
            return "VCTranslator is not running."
        sink   = session.get("sink")
        client = session.get("client")
        for fn in [
            lambda: sink.cleanup() if sink else None,
        ]:
            try:
                fn()
            except Exception:
                pass
        await self._disconnect_voice_client(client)
        return "VCTranslator stopped."

    async def _restart_session(self, guild:
        disnake.Guild, requester: Any, *, delay: float = 1.5) -> None:
        await asyncio.sleep(delay)
        old = self.sessions.pop(guild.id, None)
        if old:
            client = old.get("client")
            await self._disconnect_voice_client(client)
        try:
            await self._start_session(guild, requester)
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Embeds
    # ------------------------------------------------------------------

    def _status_embed(self, guild: disnake.Guild) -> disnake.Embed:
        cfg     = self._get_cfg(guild.id)
        ok, note = self._backend_status()
        session  = self.sessions.get(guild.id)
        voice    = guild.get_channel(cfg.get("voice_channel_id") or 0)
        output   = guild.get_channel(cfg.get("output_channel_id") or 0)

        embed = disnake.Embed(
            title="VCTranslator",
            color=disnake.Color.teal() if session else disnake.Color.blurple(),
        )
        embed.add_field(name="Backend",  value=note if ok else f"⚠️ {note}", inline=False)
        embed.add_field(name="Running",  value="✅ Yes" if session else "❌ No")
        embed.add_field(name="Listener", value=session.get("listener", "helper bot") if session else "Helper bot")
        embed.add_field(name="Voice",    value=voice.mention  if voice  else "Not set")
        embed.add_field(name="Output",   value=output.mention if output else "Not set")
        embed.add_field(
            name="Languages",
            value=f"`{cfg.get('source_language')}` → `{cfg.get('target_language')}`",
        )
        embed.add_field(
            name="Transcription",
            value=f"`{cfg.get('transcription_backend')}` / model `{cfg.get('whisper_model')}`",
        )
        embed.add_field(
            name="VAD",
            value=(
                f"rms `{cfg.get('min_rms')}`, peak `{cfg.get('min_peak')}`, "
                f"chunk `{cfg.get('chunk_seconds')}s`, silence flush `{cfg.get('silence_flush_ms')}ms`"
            ),
            inline=False,
        )
        if session:
            sink  = session.get("sink")
            stats = getattr(sink, "stats", {}) if sink else {}
            embed.add_field(
                name="Chunks",
                value=(
                    f"processed `{session.get('processed_chunks', 0)}` / "
                    f"transcribed `{session.get('transcribed_chunks', 0)}` / "
                    f"empty `{session.get('empty_chunks', 0)}`"
                ),
                inline=False,
            )
            embed.add_field(
                name="Receive",
                value=(
                    f"packets `{stats.get('packets', 0)}` / "
                    f"unmapped `{stats.get('unmapped_packets', 0)}` / "
                    f"quiet `{stats.get('quiet_packets', 0)}` / "
                    f"corrupt `{session.get('corrupt_packets', 0)}`"
                ),
                inline=False,
            )
            embed.add_field(name="Last Text",  value=f"`{session.get('last_text') or 'none'}`",  inline=False)
            embed.add_field(name="Last Error", value=f"`{session.get('last_error') or 'none'}`", inline=False)
        return embed

    def _users_embed(self, guild: disnake.Guild) -> disnake.Embed:
        session = self.sessions.get(guild.id)
        embed   = disnake.Embed(title="VCTranslator — Heard Users", color=disnake.Color.orange())
        if not session:
            embed.description = "Not running."
            return embed
        sink  = session.get("sink")
        stats = getattr(sink, "stats", {}) if sink else {}
        users = stats.get("users", {})
        if not users:
            embed.description = (
                "No mapped disnake users heard yet. "
                "If packets are unmapped, SSRC→member mapping hasn't resolved — "
                "try speaking for a moment."
            )
            return embed
        lines = []
        for uid, u in list(users.items())[:15]:
            member = guild.get_member(int(uid))
            label  = member.mention if member else f"`{uid}`"
            lines.append(
                f"{label}: packets `{u.get('packets', 0)}`, chunks `{u.get('chunks', 0)}`, "
                f"rms `{u.get('last_rms', 0)}`, peak `{u.get('last_peak', 0)}`"
            )
        embed.description = "\n".join(lines)
        return embed

    # ------------------------------------------------------------------
    # Commands
    # ------------------------------------------------------------------

    @commands.group(name="vctranslate", aliases=["vcx", "transcribe"], invoke_without_command=True)
    @commands.guild_only()
    async def vctranslate(self, ctx) -> None:
        """Show VCTranslator status."""
        await ctx.send(embed=self._status_embed(ctx.guild))

    @vctranslate.command(name="join", aliases=["start", "listen"])
    @commands.guild_only()
    async def cmd_join(self, ctx, target_language:
        str = "en") -> None:
        """Join your voice channel and start transcribing. Optionally specify a target language."""
        try:
            target = _clean_lang(target_language)
        except ValueError as exc:
            return await ctx.send(f"Error: {exc}")
        cfg = self._get_cfg(ctx.guild.id)
        cfg["enabled"]          = True
        cfg["output_channel_id"] = ctx.channel.id
        cfg["target_language"]   = target
        if isinstance(ctx.author, disnake.Member) and ctx.author.voice:
            cfg["voice_channel_id"] = ctx.author.voice.channel.id
        self._save_cfg(ctx.guild.id, cfg)
        await ctx.send(await self._start_session(ctx.guild, ctx.author))

    @vctranslate.command(name="leave", aliases=["stop", "disconnect"])
    @commands.guild_only()
    async def cmd_leave(self, ctx) -> None:
        """Stop transcribing and leave the voice channel."""
        await ctx.send(await self._stop_session(ctx.guild.id))

    @vctranslate.command(name="output")
    @commands.has_guild_permissions(administrator=True)
    async def cmd_output(self, ctx, channel:
        disnake.abc.GuildChannel) -> None:
        """Set the channel where transcripts are posted."""
        if not isinstance(channel, OUTPUT_CHANNEL_TYPES):
            return await ctx.send("Output must be a text, voice, stage, or thread channel.")
        cfg = self._get_cfg(ctx.guild.id)
        cfg["output_channel_id"] = channel.id
        self._save_cfg(ctx.guild.id, cfg)
        await ctx.send(f"Output channel set to {channel.mention}.")

    @vctranslate.command(name="voice")
    @commands.has_guild_permissions(administrator=True)
    async def cmd_voice(self, ctx, channel:
        disnake.VoiceChannel) -> None:
        """Set the voice channel to listen in."""
        cfg = self._get_cfg(ctx.guild.id)
        cfg["voice_channel_id"] = channel.id
        self._save_cfg(ctx.guild.id, cfg)
        await ctx.send(f"Voice channel set to {channel.mention}.")

    @vctranslate.command(name="language", aliases=["lang"])
    @commands.has_guild_permissions(administrator=True)
    async def cmd_language(
        self, ctx, target_language: str, source_language: str = "auto"
    ) -> None:
        """Set source and target languages. Use language codes (en, es, fr, ja…)."""
        try:
            target = _clean_lang(target_language)
            source = _clean_lang(source_language, allow_auto=True)
        except ValueError as exc:
            return await ctx.send(f"Error: {exc}")
        cfg = self._get_cfg(ctx.guild.id)
        cfg["source_language"]  = source
        cfg["target_language"]  = target
        cfg["translate_enabled"] = True
        self._save_cfg(ctx.guild.id, cfg)
        await ctx.send(f"Language: `{source}` → `{target}`.")

    @vctranslate.command(name="backend")
    @commands.has_guild_permissions(administrator=True)
    async def cmd_backend(
        self, ctx, backend: str = "whisper", whisper_model: str = "base"
    ) -> None:
        """Set the transcription backend (whisper / google / auto) and Whisper model size."""
        backend = backend.lower().strip()
        if backend not in {"auto", "whisper", "google"}:
            return await ctx.send("Backend must be `auto`, `whisper`, or `google`.")
        cfg = self._get_cfg(ctx.guild.id)
        cfg["transcription_backend"] = backend
        cfg["whisper_model"]         = whisper_model.strip().lower() or "base"
        self._save_cfg(ctx.guild.id, cfg)
        await ctx.send(f"Backend: `{backend}` / model `{cfg['whisper_model']}`.")

    @vctranslate.command(name="sensitivity", aliases=["vad"])
    @commands.has_guild_permissions(administrator=True)
    async def cmd_sensitivity(
        self, ctx,
        min_rms: int = 250, min_peak: int = 1000, silence_flush_ms: int = 900
    ) -> None:
        """Tune voice-activity detection. Lower = more sensitive."""
        cfg = self._get_cfg(ctx.guild.id)
        cfg["min_rms"]          = max(1,   min(10000, min_rms))
        cfg["min_peak"]         = max(1,   min(32000, min_peak))
        cfg["silence_flush_ms"] = max(200, min(3000,  silence_flush_ms))
        self._save_cfg(ctx.guild.id, cfg)
        await ctx.send(
            f"VAD: rms `{cfg['min_rms']}`, peak `{cfg['min_peak']}`, "
            f"silence flush `{cfg['silence_flush_ms']}ms`."
        )

    @vctranslate.command(name="chunk")
    @commands.has_guild_permissions(administrator=True)
    async def cmd_chunk(self, ctx, seconds:
        int = 4) -> None:
        """Set max chunk size in seconds (2–15). Restart required to take effect."""
        cfg = self._get_cfg(ctx.guild.id)
        cfg["chunk_seconds"] = max(2, min(15, seconds))
        self._save_cfg(ctx.guild.id, cfg)
        await ctx.send(f"Chunk size: `{cfg['chunk_seconds']}s`. Restart with `vcx leave` then `vcx join`.")

    @vctranslate.command(name="debugwav")
    @commands.has_guild_permissions(administrator=True)
    async def cmd_debugwav(self, ctx, enabled:
        bool = True) -> None:
        """Toggle attaching the cleaned WAV file to each transcript message."""
        cfg = self._get_cfg(ctx.guild.id)
        cfg["debug_upload_wav"] = bool(enabled)
        self._save_cfg(ctx.guild.id, cfg)
        await ctx.send(f"Debug WAV upload: `{cfg['debug_upload_wav']}`.")

    @vctranslate.command(name="debug", aliases=["status"])
    @commands.guild_only()
    async def cmd_debug(self, ctx) -> None:
        """Show detailed status embed."""
        await ctx.send(embed=self._status_embed(ctx.guild))

    @vctranslate.command(name="users", aliases=["heard"])
    @commands.guild_only()
    async def cmd_users(self, ctx) -> None:
        """Show per-user audio stats for the current session."""
        await ctx.send(embed=self._users_embed(ctx.guild))

    @commands.command(name="vcxping")
    async def cmd_ping(self, ctx) -> None:
        """Quick health check — confirms the cog is loaded."""
        await ctx.send("VCTranslator loaded. Try `vcx join en`, `vcx users`, `vcx debug`.")


# ============================================================
# [12] SETUP ENTRY POINT
# ============================================================

def setup(bot: commands.Bot) -> None:
    """Standard disnake.py cog entry point — add to your bot with `await bot.load_extension(...)`."""
    bot.add_cog(ScriptyTranscriber(bot))

