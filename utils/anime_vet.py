"""Source-anime vetting for NSFW GIFs (cast tags + character ages).

Visual tagging can't tell that two characters in pajamas are 16, but the *series* can:
AniList tags every show with its cast ("Primarily Teen Cast", "Primarily Adult Cast",
"School", ...). For an NSFW GIF whose source anime is known we look those tags up and:
  - status "bad"   - teen/child cast or a school setting, or on the owners' title
                     blocklist  -> never shown in an NSFW embed
  - status "adult" - AniList marks the cast as primarily adult
  - status "unknown" - not found / lookup failed / no cast tag
On top of the tags, the show's main and supporting characters are pulled with their
listed ages (AniList's structured character data - the reliable stand-in for "Google the
scene and the characters' ages", since a GIF can't say which characters are on screen
and web search results are free text that can't be judged automatically):
  - any main/supporting character listed under 18 (or an age range that starts under 18)
    makes the whole series "bad"
  - "adult" additionally needs the known ages to be clearly adult (see _judge)
Callers that need positive proof of adult characters (NSFW actions fed from ordinary
anime reaction GIFs) require "adult"; callers that already scanned the picture only
reject "bad".
Results are cached per title for 30 days. Titles the owners never want are in
modules/config/nsfw_anime_blocklist.json (substring match, case-insensitive).
"""

import json
import logging
import time
from pathlib import Path
from typing import Optional

import aiohttp

log = logging.getLogger(__name__)

CONFIG = Path(__file__).resolve().parent.parent / "modules" / "config"
CACHE_PATH = CONFIG / "anilist_cache.json"
BLOCKLIST_PATH = CONFIG / "nsfw_anime_blocklist.json"
CACHE_TTL = 30 * 24 * 3600
ANILIST_URL = "https://graphql.anilist.co"
# Titles seeded from user reports.
DEFAULT_BLOCKED = ["citrus"]

BAD_TAGS = ("Primarily Teen Cast", "Primarily Child Cast", "School", "Kids", "Middle School",
            "Elementary School", "High School")
BAD_MIN_RANK = 30
ADULT_TAG = "Primarily Adult Cast"
ADULT_MIN_RANK = 40

_QUERY = """query($s:String){Media(search:$s,type:ANIME){id title{romaji english}
genres tags{name rank}
characters(sort:[ROLE,FAVOURITES_DESC],perPage:30){edges{role node{name{full} age}}}}}"""
CACHE_FORMAT = 2  # bump when the judging rules change so old cached verdicts are redone

_cache: Optional[dict] = None


def _norm(title: str) -> str:
	return " ".join((title or "").lower().split())


def _load(path: Path, default):
	try:
		with path.open("r", encoding="utf-8") as f:
			return json.load(f)
	except Exception:
		return default


def _save(path: Path, data) -> None:
	try:
		path.parent.mkdir(parents=True, exist_ok=True)
		with path.open("w", encoding="utf-8") as f:
			json.dump(data, f, indent=2)
	except Exception:
		log.exception("couldn't save %s", path.name)


# ---- owner title blocklist ------------------------------------------------
def blocked_titles() -> list:
	data = _load(BLOCKLIST_PATH, None)
	if data is None:
		data = list(DEFAULT_BLOCKED)
		_save(BLOCKLIST_PATH, data)
	return [str(x).lower() for x in data]


def add_blocked_title(title: str) -> None:
	titles = blocked_titles()
	t = _norm(title)
	if t and t not in titles:
		titles.append(t)
		_save(BLOCKLIST_PATH, titles)


def remove_blocked_title(title: str) -> bool:
	titles = blocked_titles()
	t = _norm(title)
	if t not in titles:
		return False
	titles.remove(t)
	_save(BLOCKLIST_PATH, titles)
	return True


def title_is_blocked(title: Optional[str]) -> bool:
	t = _norm(title or "")
	return bool(t) and any(b and b in t for b in blocked_titles())


# ---- AniList lookup ---------------------------------------------------------
async def vet(title: Optional[str]) -> dict:
	"""{'status': 'bad'|'adult'|'unknown', 'reason': str} for an anime title."""
	global _cache
	if not title or not title.strip():
		return {"status": "unknown", "reason": "no source anime known"}
	if title_is_blocked(title):
		return {"status": "bad", "reason": f"'{title}' is on the owners' title blocklist"}
	if _cache is None:
		_cache = _load(CACHE_PATH, {})
	key = _norm(title)
	hit = _cache.get(key)
	if hit and hit.get("fmt") == CACHE_FORMAT and time.time() - hit.get("at", 0) < CACHE_TTL:
		return {"status": hit["status"], "reason": hit["reason"]}

	try:
		async with aiohttp.ClientSession() as session:
			async with session.post(ANILIST_URL, json={"query": _QUERY, "variables": {"s": title}},
			                        timeout=aiohttp.ClientTimeout(total=12)) as resp:
				if resp.status == 404:
					result = {"status": "unknown", "reason": "not found on AniList"}
				elif resp.status != 200:
					return {"status": "unknown", "reason": f"AniList HTTP {resp.status}"}  # not cached
				else:
					media = ((await resp.json()).get("data") or {}).get("Media")
					result = _judge(media)
	except Exception as e:
		return {"status": "unknown", "reason": f"AniList lookup failed: {type(e).__name__}"}  # not cached
	if title_is_blocked(result.get("matched") or ""):
		result = {"status": "bad", "reason": f"matched '{result['matched']}' is on the title blocklist"}
	_cache[key] = {"status": result["status"], "reason": result["reason"], "at": time.time(), "fmt": CACHE_FORMAT}
	_save(CACHE_PATH, _cache)
	return {"status": result["status"], "reason": result["reason"]}


def _ages_in(text) -> list:
	"""All whole-number ages in an AniList age string ('16', '17-18', '24 (Anime)', ...)."""
	import re
	return [int(n) for n in re.findall(r"\d{1,3}", str(text or ""))]


def _judge(media: Optional[dict]) -> dict:
	if not media:
		return {"status": "unknown", "reason": "not found on AniList"}
	names = media.get("title") or {}
	matched = names.get("english") or names.get("romaji") or ""
	tags = {t["name"]: t.get("rank") or 0 for t in (media.get("tags") or [])}
	bad = [f"{n} {tags[n]}%" for n in BAD_TAGS if tags.get(n, 0) >= BAD_MIN_RANK]
	if bad:
		return {"status": "bad", "matched": matched, "reason": f"'{matched}': " + ", ".join(bad)}

	# Character ages (main + supporting only; background cast is irrelevant here).
	youth, adults, unknown = [], 0, 0
	for edge in ((media.get("characters") or {}).get("edges") or []):
		if edge.get("role") not in ("MAIN", "SUPPORTING"):
			continue
		node = edge.get("node") or {}
		ages = _ages_in(node.get("age"))
		if not ages:
			unknown += 1
		elif min(ages) < 18:
			youth.append(f"{(node.get('name') or {}).get('full', '?')} ({node.get('age')})")
		else:
			adults += 1
	if youth:
		return {"status": "bad", "matched": matched,
		        "reason": f"'{matched}' has under-18 main/supporting characters: " + ", ".join(youth[:4])}
	known = adults
	# "adult" needs real evidence: enough listed adult ages, and either the cast is tagged
	# primarily adult or the known ages clearly outweigh the unknown ones.
	adult_tag = tags.get(ADULT_TAG, 0) >= ADULT_MIN_RANK
	if known >= 2 and (adult_tag or known >= unknown):
		return {"status": "adult", "matched": matched,
		        "reason": f"'{matched}': {known} main/supporting characters listed 18+, none under 18"
		                  + (f", {ADULT_TAG} {tags[ADULT_TAG]}%" if adult_tag else "")}
	return {"status": "unknown", "matched": matched,
	        "reason": f"'{matched}': not enough listed adult ages ({known} known adult, {unknown} unknown)"}
