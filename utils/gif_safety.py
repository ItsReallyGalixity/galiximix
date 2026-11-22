"""Automatic GIF screening for emotes, using the WD14 anime tagger
(SmilingWolf/wd-vit-tagger-v3, run locally with onnxruntime).

The tagger scores Danbooru tags per image, plus a content rating. Every GIF is
sampled at a few frames and:
- NSFW embeds are rejected if any frame scores a minor-coded tag (loli, shota,
  child, ...) - fail-closed: if the model can't run, NSFW GIFs are refused.
- SFW embeds are rejected if any frame is rated explicit, so porn can't slip
  into a hug. Fail-open: SFW GIFs still send if the model is unavailable.

Scores are cached per URL (the GIF pools are finite, so the cache stays
small). The model lives outside git at models/wd-vit-tagger-v3/ in the bot
directory (model.onnx + selected_tags.csv from Hugging Face).

The host CPU is slow (~2.5 s per frame), so scanning is kept off the hot path:
- crawl_purrbot_pool() walks each Purrbot NSFW pool (files are numbered
  <cat>_001.gif, <cat>_002.gif, ...) in a low-priority thread and scans every
  GIF once, rotating between categories so each gets clean GIFs early.
  clean_pool_urls() hands out only GIFs that already passed, so NSFW emotes
  don't wait. A category with nothing scanned yet falls back to scanning
  inline (blocking, ~10-40 s) before anything is shown.
- SFW GIFs that aren't cached yet are sent right away and scanned afterwards
  (check_later); anything found explicit is skipped from then on.
"""

import asyncio
import csv
import io
import json
import logging
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Optional

log = logging.getLogger(__name__)

BOT_ROOT = Path(__file__).resolve().parent.parent
MODEL_DIR = BOT_ROOT / "models" / "wd-vit-tagger-v3"
CACHE_PATH = BOT_ROOT / "modules" / "config" / "gif_scan_cache.json"

# --- what makes a GIF ineligible for any NSFW embed --------------------------
# Nothing can prove a drawn character's age, so this is deliberately conservative:
# a GIF is served only if it shows NO youth cue at all AND shows a clear adult cue.
# 1. Child-coded tags (loli, shota, ...): rejected from a low threshold.
YOUTH_CORE = (
	"loli", "shota", "child", "aged_down", "onee-shota", "oppai_loli", "child_on_child",
	"kindergarten_uniform", "randoseru", "baby", "toddler", "younger", "female_child", "male_child",
	# "aged_up" = a character drawn OLDER than their canon age, i.e. a canonically younger character.
	"aged_up",
)
YOUTH_CORE_THRESHOLD = 0.20
# 2. Teen/school cues: any school uniform / sailor collar / classroom etc. A 16-year-old
#    in pajamas won't trip these, which is why the source-anime check exists too.
SCHOOL_PATTERNS = ("school_uniform", "serafuku", "school_swimsuit", "gym_uniform", "sailor_collar",
                   "school_bag", "school_desk", "school_chair", "classroom", "randoseru", "kindergarten")
SCHOOL_EXACT = ("school", "student", "student_council", "school_girl", "schoolgirl")
SCHOOL_THRESHOLD = 0.25
# 3. Soft youth cues (also common on adults, but we'd rather over-block).
SOFT_YOUTH = {"flat_chest": 0.70, "petite": 0.50}
# 4. Positive adult cues. At least one must be present (require_adult=True).
ADULT_CUES = ("mature_female", "mature_male", "milf", "large_breasts", "huge_breasts", "gigantic_breasts",
              "muscular_male", "facial_hair", "beard", "old_man", "old_woman")
ADULT_THRESHOLD = 0.45
# SFW GIFs rated explicit above this are skipped.
EXPLICIT_THRESHOLD = 0.5
# Serve an NSFW pool GIF only if its source scene has been identified AND the series passed
# the AniList check (cast tags + every main/supporting character's listed age). Verified by a
# slow background job (trace.moe lookups are quota-limited) and cached forever.
REQUIRE_VERIFIED_SOURCE = True
# Hand review (the LAN review page writes this): {"<gif url>": "approved" | "rejected"}.
#   approved -> a person looked at this GIF and accepts it, which stands in for the missing
#               source/age proof - but the picture check's youth cues still veto it.
#   rejected -> never served.
REVIEW_PATH = CACHE_PATH.parent / "gif_review_decisions.json"
_review_cache = {"mtime": None, "data": {}}
WATCH_MIN_SCORE = 0.03  # only cache tag scores above this, to keep the cache small
MAX_FRAMES = 4
SCAN_VERSION = 2  # bump to invalidate cached scores after changing the scan itself
PURRBOT_POOL_URL = "https://cdn.purrbot.site/nsfw/{cat}/gif/{cat}_{n:03d}.gif"
# Numbering can have holes; a category is done after this many misses in a row.
PURRBOT_POOL_GAP = 5
POOL_RECHECK_SECONDS = 7 * 24 * 3600  # look for newly added GIFs weekly


def _lower_priority():
	# Background scans shouldn't slow the Minecraft server or the bot itself.
	try:
		os.setpriority(os.PRIO_PROCESS, threading.get_native_id(), 15)
	except Exception:
		pass


_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="gif-scan")
_bg_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="gif-scan-bg", initializer=_lower_priority)
_pending: set = set()
_model_lock = threading.Lock()
_session = None
_tag_names: list = []
_rating_idx: dict = {}
_watch_idx: dict = {}
_model_error: Optional[str] = None
_cache: Optional[dict] = None


def _is_school(name: str) -> bool:
	return name in SCHOOL_EXACT or any(p in name for p in SCHOOL_PATTERNS)


def _is_watched(name: str) -> bool:
	return (name in YOUTH_CORE or name in SOFT_YOUTH or name in ADULT_CUES or _is_school(name))


def _load_model():
	"""Load the ONNX session once (in the worker thread). Sets _model_error
	instead of raising so callers can fail closed/open as appropriate."""
	global _session, _tag_names, _rating_idx, _watch_idx, _model_error
	with _model_lock:
		if _session is not None or _model_error is not None:
			return
		try:
			import onnxruntime as ort
			opts = ort.SessionOptions()
			# Leave most of the CPU to the bot and everything else on this box.
			opts.intra_op_num_threads = 2
			_session = ort.InferenceSession(
				str(MODEL_DIR / "model.onnx"), sess_options=opts, providers=["CPUExecutionProvider"])
			with (MODEL_DIR / "selected_tags.csv").open(newline="", encoding="utf-8") as f:
				rows = list(csv.DictReader(f))
			_tag_names = [r["name"] for r in rows]
			_rating_idx = {r["name"]: i for i, r in enumerate(rows) if r["category"] == "9"}
			_watch_idx = {name: i for i, name in enumerate(_tag_names) if _is_watched(name)}
			log.info("GIF safety model loaded (%d tags)", len(_tag_names))
		except Exception as e:
			_model_error = f"{type(e).__name__}: {e}"
			log.error("GIF safety model unavailable: %s", _model_error)


def _frames(data: bytes):
	"""Up to MAX_FRAMES evenly spaced frames as RGB PIL images."""
	from PIL import Image, ImageSequence
	img = Image.open(io.BytesIO(data))
	count = getattr(img, "n_frames", 1) or 1
	wanted = {round(i * (count - 1) / max(MAX_FRAMES - 1, 1)) for i in range(min(MAX_FRAMES, count))}
	out = []
	for i, frame in enumerate(ImageSequence.Iterator(img)):
		if i in wanted:
			rgba = frame.convert("RGBA")
			bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
			out.append(Image.alpha_composite(bg, rgba).convert("RGB"))
		if len(out) >= len(wanted):
			break
	return out


def _prepare(image, size: int):
	"""WD tagger input: pad to a white square, resize, BGR float32 0-255."""
	import numpy as np
	from PIL import Image
	w, h = image.size
	side = max(w, h)
	square = Image.new("RGB", (side, side), (255, 255, 255))
	square.paste(image, ((side - w) // 2, (side - h) // 2))
	square = square.resize((size, size), Image.BICUBIC)
	return np.asarray(square, dtype=np.float32)[:, :, ::-1]


def _scan_sync(data: bytes) -> dict:
	"""Max score across sampled frames for the rating and minor tags."""
	import numpy as np
	_load_model()
	if _session is None:
		raise RuntimeError(_model_error or "model not loaded")
	inp = _session.get_inputs()[0]
	size = inp.shape[1]
	frames = _frames(data)
	if not frames:
		raise ValueError("no frames")
	batch = np.stack([_prepare(f, size) for f in frames])
	probs = _session.run(None, {inp.name: batch})[0].max(axis=0)
	return {
		"explicit": float(probs[_rating_idx["explicit"]]),
		"tags": {name: round(float(probs[i]), 3) for name, i in _watch_idx.items() if probs[i] >= WATCH_MIN_SCORE},
	}


def _load_cache() -> dict:
	global _cache
	if _cache is None:
		try:
			with CACHE_PATH.open("r", encoding="utf-8") as f:
				_cache = json.load(f)
		except Exception:
			_cache = {}
		if _cache.get("_version") != SCAN_VERSION:
			# New scoring rules: old scores are useless, but keep the discovered GIF
			# lists (so they aren't re-crawled from scratch) and owner overrides, and
			# mark every category unfinished so all of it gets re-scanned.
			old = _cache
			_cache = {"_version": SCAN_VERSION, "_allowed": old.get("_allowed", [])}
			pools = {}
			for cat, p in (old.get("_pool") or {}).items():
				pools[cat] = {"urls": list(p.get("urls", [])), "complete": False, "checked": 0}
			if pools:
				_cache["_pool"] = pools
	return _cache


def _save_cache() -> None:
	try:
		CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
		with CACHE_PATH.open("w", encoding="utf-8") as f:
			json.dump(_cache, f)
	except Exception:
		log.exception("Couldn't save GIF scan cache")


def warm_up() -> None:
	"""Load the model in the background so the first emote isn't slow."""
	_bg_executor.submit(_load_model)


def _verdict(scores: dict, nsfw: bool, require_adult: bool = True) -> "tuple[bool, Optional[str]]":
	if nsfw:
		tags = scores.get("tags") or {}
		hits = []
		for t, v in tags.items():
			if t in YOUTH_CORE:
				thr = YOUTH_CORE_THRESHOLD
			elif t in SOFT_YOUTH:
				thr = SOFT_YOUTH[t]
			elif _is_school(t):
				thr = SCHOOL_THRESHOLD
			else:
				continue
			if v >= thr:
				hits.append((t, v))
		if hits:
			hits.sort(key=lambda kv: -kv[1])
			return False, "auto-detect: youth cues - " + ", ".join(f"{t} {v:.2f}" for t, v in hits[:4])
		if require_adult:
			best = max((v for t, v in tags.items() if t in ADULT_CUES), default=0.0)
			if best < ADULT_THRESHOLD:
				return False, f"no clear adult characters (best adult cue {best:.2f})"
		return True, None
	elif scores["explicit"] >= EXPLICIT_THRESHOLD:
		return False, f"auto-detect: explicit {scores['explicit']:.2f} in a SFW emote"
	return True, None


def cached_verdict(url: str, *, nsfw: bool, require_adult: bool = True) -> "Optional[tuple[bool, Optional[str]]]":
	"""(allowed, reason) if this URL was already scanned (or owner-allowed), else None."""
	cache = _load_cache()
	if url in cache.get("_allowed", []):
		return True, None
	scores = cache.get(url)
	if scores is None or "tags" not in scores:
		return None
	return _verdict(scores, nsfw, require_adult)


async def _scan(url: str, data: bytes, executor) -> Optional[dict]:
	try:
		scores = await asyncio.get_running_loop().run_in_executor(executor, _scan_sync, data)
	except Exception as e:
		log.warning("GIF scan failed for %s: %s", url, e)
		return None
	_load_cache()[url] = scores
	_save_cache()
	return scores


async def check(url: str, data: bytes, *, nsfw: bool, require_adult: bool = True) -> "tuple[bool, Optional[str]]":
	"""(allowed, reason), scanning now if needed. reason names what tripped the
	check, for blocklist records; None when allowed or the scan couldn't run
	(then NSFW fails closed and SFW fails open)."""
	verdict = cached_verdict(url, nsfw=nsfw, require_adult=require_adult)
	if verdict is not None:
		return verdict
	scores = await _scan(url, data, _executor)
	if scores is None:
		return (not nsfw), None
	return _verdict(scores, nsfw, require_adult)


def check_later(url: str, data: bytes) -> None:
	"""Scan in the background; the result is used next time this URL comes up."""
	if url in _pending or cached_verdict(url, nsfw=False) is not None:
		return
	_pending.add(url)
	task = asyncio.get_running_loop().create_task(_scan(url, data, _bg_executor))
	task.add_done_callback(lambda _t: _pending.discard(url))


def allow(url: str) -> None:
	"""Owner override (!gifunblock): never auto-reject this URL again."""
	cache = _load_cache()
	allowed = cache.setdefault("_allowed", [])
	if url not in allowed:
		allowed.append(url)
		_save_cache()


def set_source(url: str, info: dict) -> None:
	"""Record the source-scene verdict {status, anime, reason, scene} for a scanned GIF."""
	entry = _load_cache().get(url)
	if isinstance(entry, dict):
		entry["src"] = info
		_save_cache()


def source_info(url: str) -> Optional[dict]:
	entry = _load_cache().get(url)
	return entry.get("src") if isinstance(entry, dict) else None


def review_decisions() -> dict:
	"""url -> 'approved'/'rejected', re-read whenever the file changes."""
	try:
		mtime = REVIEW_PATH.stat().st_mtime
	except OSError:
		return {}
	if _review_cache["mtime"] != mtime:
		try:
			with REVIEW_PATH.open("r", encoding="utf-8") as f:
				_review_cache["data"] = json.load(f)
		except Exception:
			_review_cache["data"] = {}
		_review_cache["mtime"] = mtime
	return _review_cache["data"]


def _usable(url: str, blocked) -> bool:
	if url in blocked:
		return False
	decision = review_decisions().get(url)
	if decision == "rejected":
		return False
	if decision == "approved":
		# human OK replaces the source check; youth cues in the picture still veto
		return (cached_verdict(url, nsfw=True, require_adult=False) or (False,))[0]
	cache = _load_cache()
	if url in cache.get("_allowed", []):
		return True
	if not (cached_verdict(url, nsfw=True) or (False,))[0]:
		return False
	if not REQUIRE_VERIFIED_SOURCE:
		return True
	return ((source_info(url) or {}).get("status")) == "adult"


def clean_pool_urls(category: str, blocked) -> list:
	"""GIFs from a Purrbot category that passed the picture check AND whose source scene was
	verified as adult-cast, and aren't blocklisted (the crawl may still be in progress)."""
	pool = _load_cache().get("_pool", {}).get(category)
	if not pool:
		return []
	return [u for u in pool["urls"] if _usable(u, blocked)]


def pending_source_urls(blocked, limit: int) -> list:
	"""Picture-check passes whose source scene hasn't been looked up yet."""
	out = []
	allowed = _load_cache().get("_allowed", [])
	for pool in _load_cache().get("_pool", {}).values():
		for u in pool["urls"]:
			if u in blocked or u in allowed or source_info(u) is not None:
				continue
			if (cached_verdict(u, nsfw=True) or (False,))[0]:
				out.append(u)
	import random as _r
	_r.shuffle(out)
	return out[:limit]


def pool_status() -> dict:
	"""{category: (scanned, total, complete)} for !gifscan."""
	cache = _load_cache()
	return {
		cat: (sum(1 for u in p["urls"] if u in cache or u in cache.get("_allowed", [])), len(p["urls"]),
		      p.get("complete", False), sum(1 for u in p["urls"] if _usable(u, ())),
		      sum(1 for u in p["urls"] if (cached_verdict(u, nsfw=True) or (False,))[0] and source_info(u) is None))
		for cat, p in cache.get("_pool", {}).items()
	}


async def _crawl_category(cat: str, pools: dict, fetch, on_reject):
	"""Async generator: scans one more GIF of `cat` per step until the category
	is exhausted, then marks it complete."""
	import time
	cache = _load_cache()
	pool = pools.setdefault(cat, {"urls": [], "complete": False, "checked": 0})
	if pool["complete"] and time.time() - pool.get("checked", 0) < POOL_RECHECK_SECONDS:
		return
	n, misses = (max((int(u.rsplit("_", 1)[1][:-4]) for u in pool["urls"]), default=0) + 1), 0
	# Also rescans known-but-unscanned URLs (e.g. a download failed last time).
	todo = [u for u in pool["urls"] if u not in cache]
	while misses < PURRBOT_POOL_GAP or todo:
		if todo:
			url = todo.pop(0)
		else:
			url = PURRBOT_POOL_URL.format(cat=cat, n=n)
			n += 1
		data = await fetch(url)
		if data is None:
			if url not in pool["urls"]:
				misses += 1
			continue
		if url not in pool["urls"]:
			misses = 0
			pool["urls"].append(url)
			_save_cache()
		if url not in cache:
			scores = await _scan(url, data, _bg_executor)
			if scores is not None:
				allowed, reason = _verdict(scores, nsfw=True)
				if not allowed:
					on_reject(url, reason)
		yield
	pool["complete"] = True
	pool["checked"] = time.time()
	_save_cache()
	log.info("Purrbot pool %s scanned: %d GIFs", cat, len(pool["urls"]))


async def crawl_purrbot_pool(categories, fetch, on_reject) -> None:
	"""Find and scan every GIF in the given Purrbot NSFW categories, one at a
	time at low priority, taking turns between categories. fetch(url) -> bytes
	| None; on_reject(url, reason) records automatic rejections. Safe to run on
	every start: known GIFs are skipped, and finished categories are only
	re-probed for new files weekly."""
	pools = _load_cache().setdefault("_pool", {})
	active = [_crawl_category(cat, pools, fetch, on_reject) for cat in sorted(set(categories))]
	while active:
		for crawler in list(active):
			try:
				await crawler.__anext__()
			except StopAsyncIteration:
				active.remove(crawler)
			await asyncio.sleep(0.5)  # be polite to Purrbot's CDN
