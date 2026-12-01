"""
Emotes Cog – Fun action commands (hug, kiss, etc.).

Commands:
- !hug [@user]         : Hug someone (or everyone)
- !kiss [@user]        : Kiss someone (or send kisses)
- !pat [@user]         : Pat someone
- !cuddle [@user]      : Cuddle someone (or everyone)
- !highfive [@user]    : High-five someone
- !bonk [@user]        : Bonk someone
- !slap [@user]        : Slap someone (playfully)
- !poke [@user]        : Poke someone
- !blush [@user]       : Make someone blush / blush
- !holdhands [@user]   : Hold hands with someone

Safety:
- Mentions are suppressed in bot messages to avoid pings.
- Light per-user cooldowns to prevent spam.
"""

from typing import Literal, Optional
import asyncio
from collections import OrderedDict
import hashlib
import io
import json
import logging
import os
import random
import re
import time
from pathlib import Path

import disnake
from disnake.ext import commands
import aiohttp

from utils import age_verify, gif_safety, anime_vet
from utils.permissions import BOT_OWNER_IDS, is_bot_owner_id

# Per-pair "have done this N times" counters (e.g. "Galixity and Galixia have
# kissed 572 times"), like Nekotina's. Keyed by "<action>:<lower_id>:<higher_id>"
# so the count is the same regardless of who's the author vs. the target.
COUNTS_PATH = Path(__file__).parent / "config" / "emote_counts.json"
COUNTS_PATH.parent.mkdir(parents=True, exist_ok=True)

# Discord's image proxy gets 403'd by some GIF hosts' Cloudflare (nekos.best
# blocks it while still serving the bot), which leaves an embed with no image.
# So GIFs are downloaded here and uploaded as an attachment instead of linked.
GIF_UPLOAD_MAX_BYTES = 8 * 1024 * 1024  # stays under Discord's 10 MB upload cap
GIF_FETCH_HEADERS = {"User-Agent": "GalixiMix-Discord-Bot (contact: galixityservices@gmail.com)"}


# The last few downloads, so the GIF fetched for screening isn't downloaded
# again moments later for the upload.
_recent_gif_bytes: "OrderedDict[str, bytes]" = OrderedDict()
_RECENT_GIF_KEEP = 6


# source GIF url -> where our own GIF API serves that same GIF (set by _own_api_gif). The bot keeps
# using the original url as the GIF's identity (report button, blocklist) but downloads the local copy.
LOCAL_MIRROR: dict = {}


async def download_gif(gif_url: str, *, remember: bool = True) -> Optional[bytes]:
	"""The GIF's bytes, or None if it can't be fetched or is over the upload cap.
	remember=False (background scanning) keeps it out of the upload cache."""
	if gif_url in _recent_gif_bytes:
		_recent_gif_bytes.move_to_end(gif_url)
		return _recent_gif_bytes[gif_url]
	try:
		async with aiohttp.ClientSession(headers=GIF_FETCH_HEADERS) as session:
			async with session.get(LOCAL_MIRROR.get(gif_url, gif_url), timeout=aiohttp.ClientTimeout(total=15)) as resp:
				if resp.status != 200 or (resp.content_length or 0) > GIF_UPLOAD_MAX_BYTES:
					return None
				data = bytearray()
				async for chunk in resp.content.iter_chunked(64 * 1024):
					data += chunk
					if len(data) > GIF_UPLOAD_MAX_BYTES:
						return None
	except Exception:
		return None
	if not data:
		return None
	if not remember:
		return bytes(data)
	_recent_gif_bytes[gif_url] = bytes(data)
	while len(_recent_gif_bytes) > _RECENT_GIF_KEEP:
		_recent_gif_bytes.popitem(last=False)
	return _recent_gif_bytes[gif_url]


async def set_embed_gif(embed: disnake.Embed, gif_url: str) -> None:
	"""Put gif_url in the embed as an uploaded file (sent along with the embed
	automatically). Falls back to linking the URL if the download fails or the
	GIF is too big to upload."""
	data = await download_gif(gif_url)
	if data:
		ext = os.path.splitext(gif_url.split("?", 1)[0])[1].lower() or ".gif"
		embed.set_image(file=disnake.File(io.BytesIO(data), filename=f"emote{ext}"))
	else:
		embed.set_image(url=gif_url)


def _load_counts() -> dict:
	if COUNTS_PATH.exists():
		try:
			with COUNTS_PATH.open("r", encoding="utf-8") as f:
				return json.load(f)
		except Exception:
			pass
	return {}


def _save_counts(data: dict) -> None:
	with COUNTS_PATH.open("w", encoding="utf-8") as f:
		json.dump(data, f, indent=2)


# Purrbot's NSFW GIFs come with no source-anime info, so we reverse-search each
# one on trace.moe and show the best match as the "Anime:" footer. The free tier
# only allows ~100 searches/month, so answers (including "no confident match",
# stored as null) are cached per GIF URL on disk and a quota/rate-limit
# response pauses lookups for a while. Set TRACEMOE_API_KEY for a higher quota.
SOURCE_CACHE_PATH = Path(__file__).parent / "config" / "anime_source_cache.json"
TRACEMOE_URL = "https://api.trace.moe/search"
TRACEMOE_MIN_SIMILARITY = 0.90  # trace.moe's own recommended cutoff
TRACEMOE_BACKOFF_SECONDS = 3600


def _load_source_cache() -> dict:
	if SOURCE_CACHE_PATH.exists():
		try:
			with SOURCE_CACHE_PATH.open("r", encoding="utf-8") as f:
				return json.load(f)
		except Exception:
			pass
	return {}


def _save_source_cache(data: dict) -> None:
	with SOURCE_CACHE_PATH.open("w", encoding="utf-8") as f:
		json.dump(data, f, indent=2)


# NSFW GIF report/blocklist. Every NSFW embed gets a "Report" button; one press
# removes the image from that message, permanently blocks that GIF URL (so the
# fetcher skips it from then on) and DMs the bot owners. "served" maps the short
# id in the button's custom_id back to the GIF URL - the embed itself only holds
# attachment://, and the id survives bot restarts because clicks are handled by
# a listener, not an in-memory view. Pools are finite, so "served" stays small.
NSFW_GIF_BLOCKLIST_PATH = Path(__file__).parent / "config" / "nsfw_gif_blocklist.json"
NSFW_REPORT_PREFIX = "nsfwgif:report:"
NSFW_GIF_FETCH_ATTEMPTS = 6


def _gif_id(url: str) -> str:
	return hashlib.sha256(url.encode("utf-8")).hexdigest()[:24]


def _load_gif_blocklist() -> dict:
	data = {}
	if NSFW_GIF_BLOCKLIST_PATH.exists():
		try:
			with NSFW_GIF_BLOCKLIST_PATH.open("r", encoding="utf-8") as f:
				data = json.load(f)
		except Exception:
			data = {}
	data.setdefault("blocked", {})
	data.setdefault("served", {})
	return data


def _save_gif_blocklist(data: dict) -> None:
	with NSFW_GIF_BLOCKLIST_PATH.open("w", encoding="utf-8") as f:
		json.dump(data, f, indent=2)


def _is_report_button(item) -> bool:
	return (getattr(item, "custom_id", None) or "").startswith(NSFW_REPORT_PREFIX)


# Correct-ish past tense for the counter line ("have {done} N times"). Actions
# not listed fall back to a neutral phrasing so nothing reads as broken grammar.
PAST_TENSE = {
	"hug": "hugged", "kiss": "kissed", "cheekkiss": "kissed on the cheek",
	"pat": "patted", "cuddle": "cuddled", "highfive": "high-fived",
	"bonk": "bonked", "slap": "slapped", "poke": "poked",
	"holdhands": "held hands", "wave": "waved", "smile": "smiled",
	"laugh": "laughed", "dance": "danced", "bite": "bitten",
	"tickle": "tickled", "wink": "winked", "thumbsup": "given a thumbs up",
	"stare": "stared", "cry": "cried", "sad": "been sad", "pout": "pouted", "angry": "been angry", "nom": "nommed",
	"sleep": "slept", "boop": "booped", "dab": "dabbed", "facepalm": "facepalmed",
	# Neko emotes
	"neko": "gone neko with", "purr": "purred at", "meow": "meowed at",
	"nuzzle": "nuzzled", "knead": "kneaded", "hiss": "hissed at",
	"scratch": "scratched", "pounce": "pounced on", "catnap": "catnapped with",
	"earwiggle": "wiggled cat ears at",
	# Wolf emotes
	"wolf": "gone wolf with", "howl": "howled with", "growl": "growled at",
	"packhug": "pack-hugged", "tailwag": "wagged their tail at", "earperk": "perked wolf ears at",
	"sniff": "sniffed", "chomp": "chomped", "prowl": "prowled around",
	"fluff": "fluffed",
}

# Emotes reachable through /emote (see the "More emotions", "Neko Emotes", and "Wolf Emotes" sections).
EXTRA_EMOTE_NAMES = (
	"baka", "bleh", "blowkiss", "bored", "carry", "catnap", "chomp", "confused",
	"earperk", "earwiggle", "feed", "fluff", "growl", "handshake", "hiss", "howl",
	"kabedon", "kick", "knead", "lappillow", "lurk", "meow", "neko", "nod", "nope",
	"nuzzle", "nya", "packhug", "pounce", "prowl", "punch", "purr", "run",
	"scratch", "shake", "shocked", "shoot", "sip", "smug", "sniff", "spin",
	"tailwag", "teehee", "think", "wag", "wolf", "yawn", "yeet",
)

# nekos.best is SFW-only, so age-restricted actions pull their anime GIF from
# Purrbot's NSFW pool instead (api.purrbot.site). Keyed by the action's title
# with everything but a-z/0-9 stripped; a list means "pick one at random".
# Actions with no matching Purrbot pool keep the anime-flavoured Tenor search.
NSFW_PURRBOT_CATEGORIES = {
	"blowjob": ["blowjob"], "suck": ["blowjob"], "deepthroat": ["blowjob"],
	"cum": ["cum"], "cumslut": ["cum"],
	"anal": ["anal"], "pegging": ["anal"], "strapon": ["anal", "fuck"],
	"ride": ["fuck"],
	"fingering": ["solo"], "masturbate": ["solo", "solo_male"], "edging": ["solo", "solo_male"],
	"facesit": ["pussylick"], "69": ["blowjob", "pussylick"],
	"orgy": ["threesome_fff", "threesome_ffm", "threesome_mmf"],
	"gangbang": ["threesome_ffm", "threesome_mmf"],
	"spitroast": ["threesome_ffm", "threesome_mmf"],
	"eatout": ["pussylick"], "fuck": ["fuck"], "doggystyle": ["fuck"],
	"missionary": ["fuck"], "mount": ["fuck"], "grind": ["fuck"],
	"creampie": ["cum"], "facefuck": ["blowjob"],
	"yuri": ["yuri"], "yaoi": ["yaoi"],
	"threesome": ["threesome_fff", "threesome_ffm", "threesome_mmf"],
	"cowgirl": ["fuck"], "reversecowgirl": ["fuck"], "spooning": ["fuck"],
	"orgasm": ["solo", "solo_male"], "facial": ["cum"], "swallow": ["cum"],
	"standing": ["fuck"], "bendover": ["fuck"], "squirt": ["pussylick"], "cumshot": ["cum"],
	"bounce": ["fuck"], "slobber": ["blowjob"], "stroke": ["solo_male"],
}

# Actions with no nekos.best category of their own, mapped to the closest SFW
# anime reaction GIF instead of dropping to a plain Tenor search.
NEKOS_CATEGORY_OVERRIDES = {
	"boop": "poke", "makeout": "kiss", "spank": "slap",
	"dominate": "kabedon", "seduce": "blowkiss",
	"grope": "poke", "choke": "shake", "spit": "bleh", "lick": "bleh",
	"sub": "pout", "leash": "carry",
	"dab": "smug", "flipoff": "angry", "unflip": "shrug", "peace": "wave",
	"pindown": "kabedon",
	"tease": "smug", "neckkiss": "peck", "nibble": "bite",
	"lapdance": "lappillow", "massage": "pat", "twerk": "dance",
	"frenchkiss": "kiss", "liftup": "carry",
	"lapsit": "lappillow", "smother": "cuddle", "worship": "peck",
	"strip": "dance",
}


class EmoteBackView(disnake.ui.View):
	"""Buttons shown under a targeted emote so the target can reciprocate
	("{verb} back") or wave it off ("Reject") - like Nekotina's kiss-back UI.
	Only the targeted user can press either button."""

	def __init__(self, cog: "Emotes", *, author, target, title: str, desc_self: str,
	             desc_target: str, desc_all: str, emoji: str, gif_query: str,
	             nekos_category: Optional[str], verb_label: str):
		super().__init__(timeout=300)
		self.cog = cog
		self.author = author
		self.target = target
		self.title = title
		self.desc_self = desc_self
		self.desc_target = desc_target
		self.desc_all = desc_all
		self.emoji = emoji
		self.gif_query = gif_query
		self.nekos_category = nekos_category
		self.message: Optional[disnake.Message] = None

		back_button = disnake.ui.Button(style=disnake.ButtonStyle.success, label=f"{verb_label} back", emoji=emoji)
		back_button.callback = self._on_back
		reject_button = disnake.ui.Button(style=disnake.ButtonStyle.danger, label="Reject", emoji="❌")
		reject_button.callback = self._on_reject
		self.add_item(back_button)
		self.add_item(reject_button)

	async def interaction_check(self, interaction: disnake.MessageInteraction) -> bool:
		# The NSFW "Report" button is answered by Emotes._on_nsfw_gif_report,
		# for anyone who can see the message - stay out of its way.
		if interaction.data.custom_id.startswith(NSFW_REPORT_PREFIX):
			return False
		if interaction.user.id != self.target.id:
			await interaction.response.send_message("Only the person this was sent to can respond to it.", ephemeral=True)
			return False
		return True

	def _disable_responses(self):
		# Report stays usable after the back/reject buttons are spent or expire.
		for child in self.children:
			if not _is_report_button(child):
				child.disabled = True

	async def _lock(self):
		self._disable_responses()
		self.stop()
		if self.message:
			try:
				await self.message.edit(view=self)
			except Exception:
				pass

	async def _on_back(self, interaction: disnake.MessageInteraction):
		await interaction.response.defer(with_message=True)
		await self._lock()
		# The target performs the same action back on the original author.
		await self.cog._send_action(
			interaction,
			title=self.title,
			desc_self=self.desc_self,
			desc_target=self.desc_target,
			desc_all=self.desc_all,
			target=self.author,
			emoji=self.emoji,
			gif_query=self.gif_query,
			nekos_category=self.nekos_category,
			allow_back=False,
		)

	async def _on_reject(self, interaction: disnake.MessageInteraction):
		for child in self.children:
			child.disabled = True
		# The rejected action's (possibly NSFW) image is replaced below, so
		# there's nothing left to report.
		for child in [c for c in self.children if _is_report_button(c)]:
			self.remove_item(child)
		self.stop()
		await interaction.response.defer()
		verb_label = self.title.split(" ", 1)[-1] if " " in self.title else self.title
		embed = disnake.Embed(
			color=disnake.Color.red(),
			title="❌ Rejected",
			description=f"{self.target.mention} rejected {self.author.mention}'s {verb_label.lower()}.",
		)
		gif_url, anime_name = await self.cog._get_nekosbest_gif("nope")
		if gif_url:
			await set_embed_gif(embed, gif_url)
			if anime_name:
				embed.set_footer(text=f"Anime: {anime_name}")
		await interaction.edit_original_response(embed=embed, view=self, attachments=[])

	async def on_timeout(self):
		self._disable_responses()
		if self.message:
			try:
				await self.message.edit(view=self)
			except Exception:
				pass


class _SlashActionCtx:
	"""Lets the prefix emote command bodies run from slash commands (/nsfw,
	/strip, /emote). `author` is the performer (the person who sent it), and
	replies are written into `inter`'s already-deferred message.
	`nsfw_preapproved` tells _check_nsfw that /nsfw has already done the DM, age
	and consent checks."""
	nsfw_preapproved = True

	def __init__(self, inter: disnake.Interaction, author):
		self._inter = inter
		self.author = author
		self.channel = inter.channel

	async def send(self, *, embed=None, view=disnake.utils.MISSING, allowed_mentions=None, **_):
		# view=None (not MISSING) so the consent buttons are removed from the message.
		return await self._inter.edit_original_response(
			content=None, embed=embed, view=None if view is disnake.utils.MISSING else view,
			allowed_mentions=allowed_mentions)


class NSFWConsentView(disnake.ui.View):
	"""Shown in a DM between two people when one sends the other an /nsfw
	action. Nothing explicit is displayed until the target - who must have
	passed our age check - presses Accept, and only the target can press it
	(which also proves they're the person in this DM). The prompt deliberately
	doesn't name the action."""

	def __init__(self, cog: "Emotes", *, command, author, target):
		super().__init__(timeout=180)
		self.cog = cog
		self.command = command
		self.author = author
		self.target = target
		self.message: Optional[disnake.Message] = None

	async def interaction_check(self, inter: disnake.MessageInteraction) -> bool:
		if inter.user.id != self.target.id:
			await inter.response.send_message("Only the person this was sent to can respond to it.", ephemeral=True)
			return False
		return True

	@disnake.ui.button(label="Accept", style=disnake.ButtonStyle.success, emoji="✅")
	async def accept(self, button: disnake.ui.Button, inter: disnake.MessageInteraction):
		# Re-check now: their verification could have been removed since the request.
		if not age_verify.is_verified(inter.user.id):
			embed, view = age_verify.build_prompt(inter.user.id)
			return await inter.response.send_message(
				embed=embed, view=view if view is not None else disnake.utils.MISSING, ephemeral=True)
		self.stop()
		await inter.response.defer()
		await self.command.callback(self.cog, _SlashActionCtx(inter, self.author), inter.user)

	@disnake.ui.button(label="Decline", style=disnake.ButtonStyle.danger, emoji="❌")
	async def decline(self, button: disnake.ui.Button, inter: disnake.MessageInteraction):
		self.stop()
		await inter.response.edit_message(
			content=f"❌ {self.target.mention} declined.", embed=None, view=None,
			allowed_mentions=disnake.AllowedMentions.none())

	async def on_timeout(self):
		if self.message:
			try:
				await self.message.edit(content="⌛ This 18+ request expired.", view=None)
			except Exception:
				pass


class Emotes(commands.Cog):
	def __init__(self, bot: commands.Bot):
		self.bot = bot
		self.counts = _load_counts()
		self.source_cache = _load_source_cache()
		self.gif_blocklist = _load_gif_blocklist()
		self.scene_info: dict = {}
		gif_safety.warm_up()
		self._apply_anime_blocklist()
		self._pool_crawl: Optional[asyncio.Task] = None
		self._source_task: Optional[asyncio.Task] = None

	@commands.Cog.listener()
	async def on_ready(self):
		# Pre-scan every Purrbot NSFW GIF in the background (see gif_safety).
		if self._pool_crawl is None or self._pool_crawl.done():
			categories = {c for cats in NSFW_PURRBOT_CATEGORIES.values() for c in cats}
			self._pool_crawl = asyncio.create_task(gif_safety.crawl_purrbot_pool(
				categories, lambda url: download_gif(url, remember=False), self._auto_block))
		if self._source_task is None or self._source_task.done():
			self._source_task = asyncio.create_task(self._source_verify_loop())

	def cog_unload(self):
		if self._pool_crawl is not None:
			self._pool_crawl.cancel()
		if self._source_task is not None:
			self._source_task.cancel()

	def _auto_block(self, url: str, reason: str) -> None:
		# "no clear adult characters" only means "not proven adult" - it just isn't served,
		# it isn't a finding worth a permanent blocklist entry.
		if not reason.startswith("auto-detect") or url in self.gif_blocklist["blocked"]:
			return
		self.gif_blocklist["blocked"][url] = {"reported_by": None, "reported_at": int(time.time()), "action": reason}
		_save_gif_blocklist(self.gif_blocklist)
		# trace.moe allows one request at a time; the lock also stops two
		# simultaneous commands from spending quota on the same GIF twice.
		self._tracemoe_lock = asyncio.Lock()
		self._tracemoe_blocked_until = 0.0

	def _action_key(self, title: str) -> str:
		return re.sub(r"[^a-z]", "", title.lower())

	def _pair_key(self, action_key: str, id1: int, id2: int) -> str:
		lo, hi = sorted((id1, id2))
		return f"{action_key}:{lo}:{hi}"

	def _bump_count(self, action_key: str, id1: int, id2: int) -> int:
		key = self._pair_key(action_key, id1, id2)
		self.counts[key] = self.counts.get(key, 0) + 1
		_save_counts(self.counts)
		return self.counts[key]


	# ========== NSFW Commands (Age-Restricted) ========== 
	# These commands only work in NSFW/age-restricted channels

	@commands.command(name="boobjob", aliases=["paizuri", "tittyfuck"], description="[NSFW] Give a boobjob/paizuri/tittyfuck")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def boobjob(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 Boobjob",
			desc_self="gives themselves a boobjob (how?)",
			desc_target="gives {target} a boobjob",
			desc_all="wants to give a boobjob",
			target=target,
			emoji="🍈",
			gif_query="anime boobjob",
		)

	@commands.command(name="footjob", description="[NSFW] Give a footjob")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def footjob(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 Footjob",
			desc_self="gives themselves a footjob",
			desc_target="gives {target} a footjob",
			desc_all="wants to give a footjob",
			target=target,
			emoji="🦶",
			gif_query="anime footjob",
		)

	@commands.command(name="facesit", description="[NSFW] Facesit on someone")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def facesit(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 Facesit",
			desc_self="facesits on themselves (how?)",
			desc_target="facesits on {target}",
			desc_all="wants to facesit",
			target=target,
			emoji="🍑",
			gif_query="anime facesit",
		)

	@commands.command(name="dominate", description="[NSFW] Dominate someone")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def dominate(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 Dominate",
			desc_self="dominates themselves (huh)",
			desc_target="dominates {target}",
			desc_all="wants to dominate someone",
			target=target,
			emoji="🦾",
			gif_query="anime dominate",
		)

	@commands.command(name="sub", description="[NSFW] Submit to someone (sub)")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def sub(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 Sub",
			desc_self="submits to themselves (??)",
			desc_target="submits to {target}",
			desc_all="wants to submit",
			target=target,
			emoji="🧎",
			gif_query="anime sub",
		)

	@commands.command(name="orgy", description="[NSFW] Orgy (group fun)")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def orgy(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 Orgy",
			desc_self="has an orgy with themselves (how?)",
			desc_target="has an orgy with {target}",
			desc_all="wants to have an orgy",
			target=target,
			emoji="👥",
			gif_query="anime orgy",
		)

	@commands.command(name="gangbang", description="[NSFW] Gangbang (group fun)")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def gangbang(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 Gangbang",
			desc_self="gangbangs themselves (how?)",
			desc_target="gangbangs {target}",
			desc_all="wants to gangbang someone",
			target=target,
			emoji="👥",
			gif_query="anime gangbang",
		)

	@commands.command(name="public", description="[NSFW] Public action/exhibitionism")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def public(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 Public",
			desc_self="does something public with themselves (huh)",
			desc_target="does something public with {target}",
			desc_all="wants to do something public",
			target=target,
			emoji="🌆",
			gif_query="anime public sex",
		)

	@commands.command(name="masturbate", aliases=["fap"], description="[NSFW] Masturbate")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def masturbate(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 Masturbate",
			desc_self="masturbates",
			desc_target="makes {target} masturbate",
			desc_all="wants to masturbate",
			target=target,
			emoji="🖐️",
			gif_query="anime masturbate",
		)

	@commands.command(name="edging", description="[NSFW] Edging (almost there)")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def edging(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 Edging",
			desc_self="edges themselves",
			desc_target="edges {target}",
			desc_all="wants to edge",
			target=target,
			emoji="⏳",
			gif_query="anime edging",
		)

	@commands.command(name="collar", description="[NSFW] Put a collar on someone")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def collar(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 Collar",
			desc_self="puts a collar on themselves",
			desc_target="puts a collar on {target}",
			desc_all="wants to put a collar on someone",
			target=target,
			emoji="🐾",
			gif_query="anime collar",
		)

	@commands.command(name="leash", description="[NSFW] Put a leash on someone")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def leash(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 Leash",
			desc_self="puts a leash on themselves",
			desc_target="puts a leash on {target}",
			desc_all="wants to put a leash on someone",
			target=target,
			emoji="🐕",
			gif_query="anime leash",
		)

	@commands.command(name="choke", description="[NSFW] Choke someone")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def choke(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 Choke",
			desc_self="chokes themselves (careful)",
			desc_target="chokes {target}",
			desc_all="wants to choke someone",
			target=target,
			emoji="🤏",
			gif_query="anime choke",
		)

	@commands.command(name="spit", description="[NSFW] Spit on someone")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def spit(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 Spit",
			desc_self="spits on themselves (why?)",
			desc_target="spits on {target}",
			desc_all="wants to spit on someone",
			target=target,
			emoji="🫦",
			gif_query="anime spit",
		)

	@commands.command(name="cumslut", description="[NSFW] Call someone a cumslut")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def cumslut(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 Cumslut",
			desc_self="calls themselves a cumslut",
			desc_target="calls {target} a cumslut",
			desc_all="calls everyone a cumslut",
			target=target,
			emoji="💦",
			gif_query="anime cumslut",
		)

	@commands.command(name="milking", description="[NSFW] Milk someone")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def milking(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 Milking",
			desc_self="milks themselves",
			desc_target="milks {target}",
			desc_all="wants to milk someone",
			target=target,
			emoji="🥛",
			gif_query="anime milking",
		)

	@commands.command(name="pegging", description="[NSFW] Peg someone")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def pegging(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 Pegging",
			desc_self="pegs themselves (how?)",
			desc_target="pegs {target}",
			desc_all="wants to peg someone",
			target=target,
			emoji="🔩",
			gif_query="anime pegging",
		)

	@commands.command(name="strapon", description="[NSFW] Use a strapon on someone")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def strapon(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 Strapon",
			desc_self="uses a strapon on themselves (how?)",
			desc_target="uses a strapon on {target}",
			desc_all="wants to use a strapon",
			target=target,
			emoji="🔗",
			gif_query="anime strapon",
		)

	@commands.command(name="suck", description="[NSFW] Suck on something/someone")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def suck(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 Suck",
			desc_self="sucks on themselves (how?)",
			desc_target="sucks on {target}",
			desc_all="is sucking on something...",
			target=target,
			emoji="👅",
			gif_query="anime suck",
		)

	@commands.command(name="ride", description="[NSFW] Ride someone")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def ride(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 Ride",
			desc_self="rides themselves (impressive)",
			desc_target="rides {target}",
			desc_all="wants to ride someone",
			target=target,
			emoji="🏇",
			gif_query="anime ride nsfw",
		)

	@commands.command(name="blowjob", aliases=["bj"], description="[NSFW] Give a blowjob")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def blowjob(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 Blowjob",
			desc_self="gives themselves a blowjob (how?)",
			desc_target="gives {target} a blowjob",
			desc_all="wants to give a blowjob",
			target=target,
			emoji="👄",
			gif_query="anime blowjob",
		)

	@commands.command(name="handjob", aliases=["hj"], description="[NSFW] Give a handjob")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def handjob(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 Handjob",
			desc_self="gives themselves a handjob",
			desc_target="gives {target} a handjob",
			desc_all="wants to give a handjob",
			target=target,
			emoji="🤲",
			gif_query="anime handjob",
		)

	@commands.command(name="cum", description="[NSFW] Cum (orgasm)")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def cum(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 Cum",
			desc_self="cums (aah~)",
			desc_target="makes {target} cum",
			desc_all="wants to cum",
			target=target,
			emoji="💦",
			gif_query="anime cum",
		)

	@commands.command(name="deepthroat", description="[NSFW] Deepthroat action")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def deepthroat(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 Deepthroat",
			desc_self="deepthroats themselves (how?)",
			desc_target="deepthroats {target}",
			desc_all="wants to deepthroat",
			target=target,
			emoji="👅",
			gif_query="anime deepthroat",
		)

	@commands.command(name="sixtynine", aliases=["69"], description="[NSFW] 69 position")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def sixtynine(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 69",
			desc_self="does a 69 with themselves (acrobatic)",
			desc_target="does a 69 with {target}",
			desc_all="wants to 69",
			target=target,
			emoji="🔞",
			gif_query="anime 69",
		)

	@commands.command(name="fingering", description="[NSFW] Finger someone")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def fingering(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 Fingering",
			desc_self="fingers themselves",
			desc_target="fingers {target}",
			desc_all="wants to finger someone",
			target=target,
			emoji="🖐️",
			gif_query="anime fingering",
		)

	@commands.command(name="anal", description="[NSFW] Anal action")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def anal(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 Anal",
			desc_self="does anal with themselves (ouch)",
			desc_target="does anal with {target}",
			desc_all="wants to do anal",
			target=target,
			emoji="🍑",
			gif_query="anime anal",
		)

	@commands.command(name="spitroast", description="[NSFW] Spitroast action")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def spitroast(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 Spitroast",
			desc_self="spitroasts themselves (how?)",
			desc_target="spitroasts {target}",
			desc_all="wants to spitroast someone",
			target=target,
			emoji="🍖",
			gif_query="anime spitroast",
		)

	async def _maybe_defer(self, ctx):
		"""Defer the interaction if this is a slash command, before any slow work
		(GIF fetches). Discord kills the interaction ("The application did not
		respond") if it doesn't get an initial response within 3 seconds; prefix
		commands (plain Context) have no such deadline and are left alone."""
		if isinstance(ctx, disnake.Interaction) and not ctx.response.is_done():
			await ctx.response.defer()

	async def _send_action(self, ctx, *, title:
	    str, desc_self: str, desc_target: str, desc_all: str, target: Optional[disnake.Member], emoji: str, gif_query: str, nekos_category: Optional[str] = None, allow_back: bool = True):
		await self._maybe_defer(ctx)
		author = ctx.author
		if target is not None:
			if target.id == author.id:
				description = f"{author.mention} {desc_self} {emoji}"
			else:
				description = f"{author.mention} {desc_target.format(target=target.mention)} {emoji}"
		else:
			description = f"{author.mention} {desc_all} {emoji}"

		# A specific, distinct, human target - eligible for a running pair count
		# and "{verb} back" / "Reject" buttons, like Nekotina. The counter only
		# increments once the target actually reciprocates via the "back" button
		# (allow_back=False marks that reciprocation send) - the initial action
		# doesn't count until it's accepted.
		is_pair = target is not None and target.id != author.id and not getattr(target, "bot", False)
		action_key = self._action_key(title)
		if is_pair and not allow_back:
			count = self._bump_count(action_key, author.id, target.id)
			verb_phrase = PAST_TENSE.get(action_key, "done this")
			description += f"\n*{author.mention} and {target.mention} have {verb_phrase} {count} time{'s' if count != 1 else ''}.*"

		embed = disnake.Embed(color=disnake.Color.blurple(), title=title, description=description)

		# Fetch a GIF for the action (curated anime reaction gif first, Tenor fallback)
		gif_url, anime_name = await self._fetch_action_gif(
			gif_query, nekos_category, action_key=re.sub(r"[^a-z0-9]", "", title.lower()),
			nsfw=title.startswith("🔞"))
		if gif_url:
			await set_embed_gif(embed, gif_url)
			if anime_name:
				embed.set_footer(text=f"Anime: {anime_name}")
		elif title.startswith("🔞"):
			embed.set_footer(text="No image right now: the 18+ image library only serves GIFs that passed every "
			                      "age check, and none is ready for this action yet.")

		# disnake's webhook send path requires the MISSING sentinel (not None)
		# when there's no view - passing view=None crashes with
		# AttributeError: 'NoneType' object has no attribute 'is_finished'.
		view = disnake.utils.MISSING
		report_button = None
		if gif_url and title.startswith("🔞"):
			gid = _gif_id(gif_url)
			if self.gif_blocklist["served"].get(gid) != gif_url:
				self.gif_blocklist["served"][gid] = gif_url
				_save_gif_blocklist(self.gif_blocklist)
			report_button = disnake.ui.Button(
				style=disnake.ButtonStyle.secondary, label="Report", emoji="🚩",
				custom_id=f"{NSFW_REPORT_PREFIX}{gid}")
		if is_pair and allow_back:
			verb_label = title.split(" ", 1)[-1] if " " in title else title
			view = EmoteBackView(
				self,
				author=author,
				target=target,
				title=title,
				desc_self=desc_self,
				desc_target=desc_target,
				desc_all=desc_all,
				emoji=emoji,
				gif_query=gif_query,
				nekos_category=nekos_category,
				verb_label=verb_label,
			)
		if report_button is not None:
			if view is disnake.utils.MISSING:
				# Only carries the button; clicks go to _on_nsfw_gif_report, so
				# the view can expire without the button going dead.
				view = disnake.ui.View(timeout=60)
			view.add_item(report_button)

		sent = await ctx.send(embed=embed, view=view, allowed_mentions=disnake.AllowedMentions.none())
		if view is not disnake.utils.MISSING:
			view.message = sent

	@commands.Cog.listener("on_button_click")
	async def _on_nsfw_gif_report(self, inter: disnake.MessageInteraction):
		"""Anyone who can see an NSFW emote can report its GIF (e.g. a character
		who looks underage). The image is pulled from the message at once, the
		URL is blocklisted for good, and the bot owners get a DM to review it."""
		custom_id = inter.component.custom_id or ""
		if not custom_id.startswith(NSFW_REPORT_PREFIX):
			return
		gif_url = self.gif_blocklist["served"].get(custom_id[len(NSFW_REPORT_PREFIX):])
		newly_blocked = bool(gif_url) and gif_url not in self.gif_blocklist["blocked"]
		if newly_blocked:
			self.gif_blocklist["blocked"][gif_url] = {
				"reported_by": inter.author.id,
				"reported_at": int(time.time()),
				"action": inter.message.embeds[0].title if inter.message.embeds else None,
			}
			_save_gif_blocklist(self.gif_blocklist)

		embed = inter.message.embeds[0].copy() if inter.message.embeds else disnake.Embed()
		embed.set_image(None)
		embed.set_footer(text="🚩 Image removed after a report.")
		await inter.response.edit_message(embed=embed, attachments=[], components=[])
		await inter.followup.send(
			"Thanks - that GIF has been removed and blocked, and the bot owners were notified.",
			ephemeral=True)

		if newly_blocked or not gif_url:
			await self._notify_owners_of_report(inter, gif_url, embed.title)

	async def _notify_owners_of_report(self, inter: disnake.MessageInteraction, gif_url: Optional[str], action: Optional[str]):
		alert = disnake.Embed(
			color=disnake.Color.red(),
			title="🚩 NSFW GIF reported",
			description=(
				f"**Action:** {action or 'unknown'}\n"
				f"**Reported by:** {inter.author.mention} (`{inter.author.id}`)\n"
				f"**Message:** {inter.message.jump_url}\n"
				f"**GIF:** ||{gif_url or 'unknown - not in the served list'}||\n\n"
				"It's already blocked and removed from the message. If it was a false "
				"report, `!gifunblock <url>` puts it back in rotation."
			),
		)
		for owner_id in BOT_OWNER_IDS:
			try:
				owner = self.bot.get_user(owner_id) or await self.bot.fetch_user(owner_id)
				await owner.send(embed=alert)
			except Exception:
				pass

	@commands.command(name="gifblock", hidden=True, description="(Bot owners) Block an NSFW GIF URL")
	async def gifblock(self, ctx, url: str):
		if not is_bot_owner_id(ctx.author.id):
			return await ctx.send("❌ This command is restricted to the bot owners.")
		url = url.strip("<>|")
		self.gif_blocklist["blocked"][url] = {"reported_by": ctx.author.id, "reported_at": int(time.time()), "action": "manual"}
		_save_gif_blocklist(self.gif_blocklist)
		await ctx.send(f"✅ Blocked. {len(self.gif_blocklist['blocked'])} GIF(s) on the blocklist.")

	@commands.command(name="gifunblock", hidden=True, description="(Bot owners) Unblock an NSFW GIF URL")
	async def gifunblock(self, ctx, url: str):
		if not is_bot_owner_id(ctx.author.id):
			return await ctx.send("❌ This command is restricted to the bot owners.")
		url = url.strip("<>|")
		info = self.gif_blocklist["blocked"].pop(url, None)
		if info is None:
			return await ctx.send("That URL isn't on the blocklist.")
		_save_gif_blocklist(self.gif_blocklist)
		if str(info.get("action") or "").startswith("auto-detect"):
			gif_safety.allow(url)
		await ctx.send("✅ Unblocked.")

	@commands.command(name="animeblock", hidden=True, description="(Bot owners) Never show GIFs from this anime in 18+ embeds")
	async def animeblock(self, ctx, *, title: str):
		if not is_bot_owner_id(ctx.author.id):
			return await ctx.send("❌ This command is restricted to the bot owners.")
		anime_vet.add_blocked_title(title)
		n = self._apply_anime_blocklist()
		await ctx.send(f"✅ `{title}` is blocked for 18+ embeds. {n} already-identified GIF(s) were blocklisted now.")

	@commands.command(name="animeunblock", hidden=True, description="(Bot owners) Remove an anime from the 18+ title blocklist")
	async def animeunblock(self, ctx, *, title: str):
		if not is_bot_owner_id(ctx.author.id):
			return await ctx.send("❌ This command is restricted to the bot owners.")
		await ctx.send("✅ Removed." if anime_vet.remove_blocked_title(title) else "That title isn't on the list.")

	@commands.command(name="animeblocklist", hidden=True, description="(Bot owners) Show the 18+ anime title blocklist")
	async def animeblocklist(self, ctx):
		if not is_bot_owner_id(ctx.author.id):
			return await ctx.send("❌ This command is restricted to the bot owners.")
		titles = anime_vet.blocked_titles()
		await ctx.send("**Blocked anime titles (18+ embeds):** " + (", ".join(f"`{t}`" for t in titles) or "none"))

	@commands.command(name="gifscan", hidden=True, description="(Bot owners) NSFW GIF auto-scan progress")
	async def gifscan(self, ctx):
		if not is_bot_owner_id(ctx.author.id):
			return await ctx.send("❌ This command is restricted to the bot owners.")
		status = gif_safety.pool_status()
		auto = sum(1 for info in self.gif_blocklist["blocked"].values() if str(info.get("action") or "").startswith("auto-detect"))
		lines = [f"{'✅' if done else '⏳'} `{cat}` scanned {scanned}/{total} - **{ok} servable**, {pend} awaiting source check"
		         for cat, (scanned, total, done, ok, pend) in sorted(status.items())]
		running = self._pool_crawl is not None and not self._pool_crawl.done()
		await ctx.send(
			f"**NSFW GIF auto-scan** ({'running' if running else 'idle'}) - {auto} auto-blocked\n"
			+ ("\n".join(lines) or "Not started yet."))

	@commands.command(name="gifblocklist", hidden=True, description="(Bot owners) Show recently blocked NSFW GIFs")
	async def gifblocklist(self, ctx):
		if not is_bot_owner_id(ctx.author.id):
			return await ctx.send("❌ This command is restricted to the bot owners.")
		blocked = self.gif_blocklist["blocked"]
		if not blocked:
			return await ctx.send("The NSFW GIF blocklist is empty.")
		recent = sorted(blocked.items(), key=lambda kv: kv[1].get("reported_at", 0), reverse=True)[:10]
		lines = [f"<t:{info.get('reported_at', 0)}:R> {info.get('action') or ''} ||{url}||" for url, info in recent]
		await ctx.send(f"**{len(blocked)} blocked GIF(s)** - newest 10:\n" + "\n".join(lines))

	async def _fetch_action_gif(self, tenor_query: str, nekos_category: Optional[str] = None, action_key: Optional[str] = None, nsfw: Optional[bool] = None):
		"""Return (gif_url, anime_name) for an action.

		Age-restricted actions with a Purrbot pool (NSFW_PURRBOT_CATEGORIES) use
		that first. Otherwise tries nekos.best when a category is given (or
		NEKOS_CATEGORY_OVERRIDES has one) - it returns curated, SFW-only anime
		reaction GIFs along with the name of the anime they're from (like
		Nekotina does). Falls back to a Tenor keyword search when there's no
		category or the source has nothing. For Purrbot, anime_name comes from a
		trace.moe reverse search and is None when there's no confident match;
		it's always None for the Tenor fallback.

		Every candidate goes through _screen_gif (blocklist + automatic
		detection); rejected ones are redrawn, and (None, None) comes back if
		nothing passes. nsfw marks an age-restricted embed (defaults to having
		a Purrbot pool) - those are screened for minor-coded content.
		"""
		if nsfw is None:
			nsfw = action_key in NSFW_PURRBOT_CATEGORIES
		if action_key in NSFW_PURRBOT_CATEGORIES and os.getenv("GIF_API_URL"):
			# Our own GIF API first: its library only holds GIFs that passed every 18+ check (or that
			# an owner approved by hand). While the library is still growing, an action it has nothing
			# for falls through to the existing pool below - which enforces the same checks.
			cats = list(NSFW_PURRBOT_CATEGORIES[action_key])
			random.shuffle(cats)
			for cat in cats:
				got = await self._own_api_gif("nsfw", cat)
				if got:
					return got
		if action_key in NSFW_PURRBOT_CATEGORIES:
			# 18+ policy: only ever serve a GIF that has ALREADY been fully checked: picture scan
			# (no youth cues, a clear adult cue), then its source scene identified and the series
			# verified adult-cast with every main/supporting character listed 18+. If nothing in
			# the pool has passed yet, serve nothing - never "try it".
			cats = NSFW_PURRBOT_CATEGORIES[action_key]
			for _ in range(NSFW_GIF_FETCH_ATTEMPTS):
				clean = gif_safety.clean_pool_urls(random.choice(cats), self.gif_blocklist["blocked"])
				if not clean:
					continue
				url = random.choice(clean)
				anime = (gif_safety.source_info(url) or {}).get("anime")
				if not await self._anime_ok(url, anime, need_adult=False):
					continue
				return url, anime
			return None, None
		if nsfw and action_key and os.getenv("GIF_API_URL"):
			# 18+ actions with no Purrbot pool (frenchkiss, grope, ...): our GIF API carries Danbooru
			# GIFs under the action's name that passed the same checks (or were hand-approved).
			got = await self._own_api_gif("nsfw", action_key)
			if got:
				return got
		nekos_category = nekos_category or NEKOS_CATEGORY_OVERRIDES.get(action_key)
		if nekos_category:
			for _ in range(NSFW_GIF_FETCH_ATTEMPTS):
				url, anime_name = await self._get_nekosbest_gif(nekos_category)
				if not url:
					break
				if nsfw:
					# An ordinary anime reaction GIF is only allowed in an 18+ embed when the
					# series itself is verifiably adult-cast (most kiss/poke GIFs are from
					# school romances), and the picture must still show no youth cues.
					if not await self._anime_ok(url, anime_name, need_adult=True):
						continue
					if await self._screen_gif(url, nsfw=True, require_adult=False):
						return url, anime_name
				elif await self._screen_gif(url, nsfw=False):
					return url, anime_name
			else:
				return None, None
		if nsfw:
			return None, None  # never fall back to an unvetted generic search for 18+ content
		url = await self._get_gif_url(tenor_query)
		if url and await self._screen_gif(url, nsfw=False):
			return url, None
		return None, None

	async def _verify_sources_once(self, limit: int = 4) -> int:
		"""Identify the source scene of GIFs that already passed the picture check and vet the
		series (cast tags + every main/supporting character's age). Each answer is cached
		permanently. Stops early when trace.moe's quota is exhausted. Returns how many
		GIFs got a verdict."""
		done = 0
		batch = gif_safety.pending_source_urls(self.gif_blocklist["blocked"], limit)
		if os.getenv("SCENE_API_URL"):
			await self._identify_many(batch)          # one index scan for the whole batch
		for url in batch:
			if os.getenv("SCENE_API_URL"):
				if url not in self.source_cache:
					continue                      # batch couldn't fetch it - retry next pass
			elif time.monotonic() < self._tracemoe_blocked_until:
				break
			title = await self._identify_anime(url)
			if title is None:
				if url not in self.source_cache:
					continue  # lookup failed / quota - try again later
				gif_safety.set_source(url, {"status": "unknown", "anime": None, "scene": None,
				                            "reason": "no confident scene match"})
				done += 1
				continue
			verdict = await anime_vet.vet(title)
			if verdict["status"] == "unknown" and verdict["reason"].startswith("AniList"):
				continue  # transient AniList problem - not a real answer
			gif_safety.set_source(url, {"status": verdict["status"], "anime": title, "reason": verdict["reason"],
			                            "scene": self.scene_info.get(url)})
			if verdict["status"] == "bad":
				self._auto_block(url, f"auto-detect: source anime {verdict['reason']}")
			done += 1
		return done

	async def _source_verify_loop(self):
		await asyncio.sleep(60)
		while True:
			try:
				await self._verify_sources_once(limit=24 if os.getenv("SCENE_API_URL") else 4)
			except asyncio.CancelledError:
				raise
			except Exception:
				logging.getLogger(__name__).exception("source verification pass failed")
			await asyncio.sleep(90 if os.getenv("SCENE_API_URL") else 600)

	async def _own_api_gif(self, rating: str, category: str):
		"""(source_url, anime_name) for a random GIF from our own GIF API, or None."""
		base = os.getenv("GIF_API_URL", "").rstrip("/")
		try:
			async with aiohttp.ClientSession() as session:
				async with session.get(f"{base}/v1/{rating}/{category}", timeout=aiohttp.ClientTimeout(total=8)) as resp:
					if resp.status != 200:
						return None
					item = ((await resp.json()).get("results") or [None])[0]
		except Exception:
			return None
		if not item or not item.get("source_url"):
			return None
		LOCAL_MIRROR[item["source_url"]] = item["url"]
		return item["source_url"], item.get("anime_name")

	async def _anime_ok(self, url: str, anime: Optional[str], *, need_adult: bool) -> bool:
		"""Source-series check via AniList cast tags. A series with a teen/child cast or a
		school setting (or on the owners' title blocklist) is never shown in an 18+ embed;
		with need_adult the series must also be tagged 'Primarily Adult Cast'."""
		verdict = await anime_vet.vet(anime)
		if verdict["status"] == "bad":
			self._auto_block(url, f"auto-detect: source anime {verdict['reason']}")
			return False
		if need_adult and verdict["status"] != "adult":
			return False
		return True

	def _apply_anime_blocklist(self) -> int:
		"""Blocklist every GIF already identified as coming from an owner-blocked title."""
		n = 0
		for url, title in list(self.source_cache.items()):
			if title and anime_vet.title_is_blocked(title) and url not in self.gif_blocklist["blocked"]:
				self.gif_blocklist["blocked"][url] = {
					"reported_by": None, "reported_at": int(time.time()),
					"action": f"auto-detect: source anime '{title}' is on the title blocklist"}
				n += 1
		if n:
			_save_gif_blocklist(self.gif_blocklist)
		return n

	async def _screen_gif(self, url: str, *, nsfw: bool, require_adult: bool = True) -> bool:
		"""Whether a GIF may be shown: not on the blocklist, and passes
		gif_safety's automatic check (NSFW: no minor-coded content; SFW: not
		explicit). NSFW GIFs that can't be downloaded or scanned are refused.
		Automatic NSFW rejections are added to the blocklist so owners can see
		them in !gifblocklist (and undo false positives with !gifunblock)."""
		if url in self.gif_blocklist["blocked"]:
			return False
		if not nsfw:
			# SFW: don't make people wait on a scan - an unscanned GIF goes out
			# now and is checked in the background for next time.
			verdict = gif_safety.cached_verdict(url, nsfw=False)
			if verdict is not None:
				return verdict[0]
			data = await download_gif(url)
			if data:
				gif_safety.check_later(url, data)
			return True
		data = await download_gif(url)
		if data is None:
			return False
		allowed, reason = await gif_safety.check(url, data, nsfw=True, require_adult=require_adult)
		if not allowed and reason:
			self._auto_block(url, reason)
		return allowed

	async def _get_nekosbest_gif(self, category:
	    str) -> "tuple[Optional[str], Optional[str]]":
		"""Fetch a random reaction GIF (and its source anime's name) from nekos.best
		for the given category, e.g. "hug", "pat", "slap". Returns (None, None) on
		any failure - callers should fall back to Tenor."""
		url = f"https://nekos.best/api/v2/{category}"
		try:
			async with aiohttp.ClientSession(headers={"User-Agent": "GalixiMix-Discord-Bot (contact: galixityservices@gmail.com)"}) as session:
				async with session.get(url, timeout=10) as resp:
					if resp.status != 200:
						return None, None
					data = await resp.json()
					results = data.get("results") or []
					if not results:
						return None, None
					choice = random.choice(results)
					return choice.get("url"), choice.get("anime_name")
		except Exception:
			return None, None

	async def _get_purrbot_nsfw_gif(self, category: str) -> Optional[str]:
		"""Fetch a random anime NSFW GIF URL from Purrbot for the given category
		(e.g. "blowjob", "solo"). Returns None on any failure so the caller can
		fall back to Tenor. Only ever called from age-restricted commands."""
		url = f"https://api.purrbot.site/v2/img/nsfw/{category}/gif"
		try:
			async with aiohttp.ClientSession(headers={"User-Agent": "GalixiMix-Discord-Bot (contact: galixityservices@gmail.com)"}) as session:
				async with session.get(url, timeout=10) as resp:
					if resp.status != 200:
						return None
					data = await resp.json()
					if data.get("error"):
						return None
					return data.get("link")
		except Exception:
			return None

	async def _identify_anime(self, gif_url: str) -> Optional[str]:
		"""Best-guess source anime title for a GIF via trace.moe, or None.

		Cached per URL (a confident-match miss is cached as None too). Transient
		failures and quota/rate-limit responses are not cached, so the GIF gets
		retried later; a 402/429 pauses all lookups for TRACEMOE_BACKOFF_SECONDS.
		"""
		if gif_url in self.source_cache:
			return self.source_cache[gif_url]
		# Our own scene-search API (self-hosted index built from the trace.moe database dump,
		# see /home/gal/scene-index) when configured: no quota, no rate limit. Falls back to
		# the public trace.moe otherwise.
		scene_api = os.getenv("SCENE_API_URL")
		if not scene_api and time.monotonic() < self._tracemoe_blocked_until:
			return None
		headers = {"User-Agent": "GalixiMix-Discord-Bot (contact: galixityservices@gmail.com)"}
		api_key = os.getenv("TRACEMOE_API_KEY")
		if api_key and not scene_api:
			headers["x-trace-key"] = api_key
		async with self._tracemoe_lock:
			# Another command may have looked this GIF up while we waited.
			if gif_url in self.source_cache:
				return self.source_cache[gif_url]
			try:
				async with aiohttp.ClientSession(headers=headers) as session:
					async with session.get(
						scene_api or TRACEMOE_URL,
						params={"url": gif_url, "anilistInfo": "1", "cutBorders": "1"},
						timeout=aiohttp.ClientTimeout(total=240 if scene_api else 12),
					) as resp:
						if resp.status in (402, 429) and not scene_api:
							self._tracemoe_blocked_until = time.monotonic() + TRACEMOE_BACKOFF_SECONDS
							return None
						if resp.status != 200:
							return None
						data = await resp.json()
			except Exception:
				return None
		if data.get("error"):
			return None
		return self._record_identification(gif_url, data.get("result") or [])

	def _record_identification(self, gif_url: str, results: list) -> Optional[str]:
		"""Turn a search result list into the source title (or None = no confident match),
		remember the scene, and cache the answer for this GIF permanently."""
		scene_api = os.getenv("SCENE_API_URL")
		title = None
		min_sim = float(os.getenv("SCENE_MIN_SIMILARITY", "0.90")) if scene_api else TRACEMOE_MIN_SIMILARITY
		# our own API also reports how many of the GIF's sampled frames agreed on this scene
		enough_support = (not scene_api) or (results and (results[0].get("support") or 0) >= int(os.getenv("SCENE_MIN_SUPPORT", "5")))
		if results and enough_support and (results[0].get("similarity") or 0) >= min_sim:
			ep, t0 = results[0].get("episode"), results[0].get("from")
			self.scene_info[gif_url] = (f"episode {ep}" if ep else "movie/OVA") + (f" @ {int(t0)//60}:{int(t0)%60:02d}" if t0 else "")
			anilist = results[0].get("anilist")
			if isinstance(anilist, dict):
				names = anilist.get("title") or {}
				title = names.get("english") or names.get("romaji") or names.get("native")
		self.source_cache[gif_url] = title
		_save_source_cache(self.source_cache)
		return title

	async def _identify_many(self, urls: list) -> None:
		"""Identify several GIFs with one pass over our own scene index (much cheaper than one
		pass each). Answers land in source_cache; GIFs the API couldn't download are skipped
		so they're retried later."""
		scene_api = os.getenv("SCENE_API_URL")
		todo = [u for u in urls if u not in self.source_cache]
		if not scene_api or not todo:
			return
		try:
			async with aiohttp.ClientSession() as session:
				async with session.post(scene_api.rsplit("/", 1)[0] + "/batch", json={"urls": todo[:32]},
				                        timeout=aiohttp.ClientTimeout(total=1800)) as resp:
					if resp.status != 200:
						return
					data = await resp.json()
		except Exception:
			return
		for item in data.get("results", []):
			if item.get("fetched"):
				self._record_identification(item["url"], item.get("result") or [])

	async def _get_gif_url(self, query:
	    str) -> Optional[str]:
		"""Fetch a GIF URL from Tenor API for the given query. Used as a fallback
		when there's no nekos.best category for an action, or nekos.best fails.

		Set TENOR_API_KEY env var to your own key for reliability.
		Falls back to Tenor demo key if not provided.
		"""
		api_key = os.getenv("TENOR_API_KEY") or "LIVDSRZULELA"
		url = (
			"https://tenor.googleapis.com/v2/search"
			f"?q={disnake.utils.remove_markdown(query)}"
			f"&key={api_key}&limit=20&media_filter=gif"
		)
		try:
			async with aiohttp.ClientSession() as session:
				async with session.get(url, timeout=10) as resp:
					if resp.status != 200:
						return None
					data = await resp.json()
					results = data.get("results") or []
					if not results:
						return None
					choice = random.choice(results)
					formats = (choice.get("media_formats") or {})
					gif = formats.get("gif") or formats.get("mediumgif") or formats.get("tinygif")
					if gif and gif.get("url"):
						return gif["url"]
		except Exception:
			return None
		return None

	# Action commands

	@commands.command(name="hug", description="Hug someone (or everyone)")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def hug(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="🤗 Hug",
			desc_self="gives themselves a hug",
			desc_target="hugs {target}",
			desc_all="sends hugs to everyone",
			target=target,
			emoji="🤗",
			gif_query="anime hug",
			nekos_category="hug",
		)

	@commands.slash_command(name="hug", description="Hug someone (or everyone)", install_types=disnake.ApplicationInstallTypes.all(), contexts=disnake.InteractionContextTypes(guild=True, bot_dm=True, private_channel=True))
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def hug_user(self, inter, target:
	    Optional[disnake.User] = None):
		await self._send_action(
			inter,
			title="🤗 Hug",
			desc_self="gives themselves a hug",
			desc_target="hugs {target}",
			desc_all="sends hugs to everyone",
			target=target,
			emoji="🤗",
			gif_query="anime hug",
			nekos_category="hug",
		)

	# Where a kiss lands - shared by the prefix and slash versions. "lips" keeps
	# the original behaviour/GIFs; "cheek" swaps in nekos.best's "peck" category
	# (quick cheek-kiss gifs) like Nekotina's kiss-spot toggle.
	_KISS_SPOTS = {
		"lips": dict(title="💋 Kiss", desc_target="kisses {target}", desc_self="blows a kiss",
		             desc_all="sends kisses", emoji="💋", gif_query="anime kiss", nekos_category="kiss"),
		"cheek": dict(title="😘 Cheek Kiss", desc_target="kisses {target} on the cheek", desc_self="kisses their own cheek (nice try)",
		              desc_all="sends cheek kisses", emoji="😘", gif_query="anime cheek kiss", nekos_category="peck"),
	}

	@commands.command(name="kiss", description="Kiss someone (or send kisses)")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def kiss(self, ctx, target:
	    Optional[disnake.Member] = None, spot: str = "lips"):
		spot_data = self._KISS_SPOTS.get(spot.lower(), self._KISS_SPOTS["lips"])
		await self._send_action(ctx, target=target, **spot_data)

	@commands.slash_command(name="kiss", description="Kiss someone (or send kisses)", install_types=disnake.ApplicationInstallTypes.all(), contexts=disnake.InteractionContextTypes(guild=True, bot_dm=True, private_channel=True))
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def kiss_user(self, inter, target:
	    Optional[disnake.User] = None, spot: Literal["lips", "cheek"] = "lips"):
		await self._send_action(inter, target=target, **self._KISS_SPOTS[spot])

	@commands.command(name="pat", description="Pat someone")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def pat(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="🫱 Pat",
			desc_self="pats themselves",
			desc_target="pats {target}",
			desc_all="pats everyone",
			target=target,
			emoji="🫱",
			gif_query="anime pat head",
			nekos_category="pat",
		)

	@commands.slash_command(name="pat", description="Pat someone", install_types=disnake.ApplicationInstallTypes.all(), contexts=disnake.InteractionContextTypes(guild=True, bot_dm=True, private_channel=True))
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def pat_user(self, inter, target:
	    Optional[disnake.User] = None):
		await self._send_action(
			inter,
			title="🫱 Pat",
			desc_self="pats themselves",
			desc_target="pats {target}",
			desc_all="pats everyone",
			target=target,
			emoji="🫱",
			gif_query="anime pat head",
			nekos_category="pat",
		)

	@commands.command(name="cuddle", description="Cuddle someone (or everyone)")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def cuddle(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="🫂 Cuddle",
			desc_self="needs cuddles",
			desc_target="cuddles {target}",
			desc_all="sends cuddles to everyone",
			target=target,
			emoji="🫂",
			gif_query="anime cuddle",
			nekos_category="cuddle",
		)

	@commands.slash_command(name="cuddle", description="Cuddle someone (or everyone)", install_types=disnake.ApplicationInstallTypes.all(), contexts=disnake.InteractionContextTypes(guild=True, bot_dm=True, private_channel=True))
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def cuddle_user(self, inter, target:
	    Optional[disnake.User] = None):
		await self._send_action(
			inter,
			title="🫂 Cuddle",
			desc_self="needs cuddles",
			desc_target="cuddles {target}",
			desc_all="sends cuddles to everyone",
			target=target,
			emoji="🫂",
			gif_query="anime cuddle",
			nekos_category="cuddle",
		)

	@commands.command(name="highfive", aliases=["high-five"], description="High-five someone")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def highfive(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="✋ High-five",
			desc_self="high-fives themselves",
			desc_target="high-fives {target}",
			desc_all="high-fives everyone",
			target=target,
			emoji="✋",
			gif_query="anime highfive",
			nekos_category="highfive",
		)

	@commands.slash_command(name="highfive", description="High-five someone", install_types=disnake.ApplicationInstallTypes.all(), contexts=disnake.InteractionContextTypes(guild=True, bot_dm=True, private_channel=True))
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def highfive_user(self, inter, target:
	    Optional[disnake.User] = None):
		await self._send_action(
			inter,
			title="✋ High-five",
			desc_self="high-fives themselves",
			desc_target="high-fives {target}",
			desc_all="high-fives everyone",
			target=target,
			emoji="✋",
			gif_query="anime highfive",
			nekos_category="highfive",
		)

	@commands.command(name="bonk", description="Bonk someone")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def bonk(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="🔨 Bonk",
			desc_self="bonks themselves",
			desc_target="bonks {target} (bonk!)",
			desc_all="bonks everyone",
			target=target,
			emoji="🔨",
			gif_query="anime bonk",
			nekos_category="bonk",
		)

	@commands.slash_command(name="bonk", description="Bonk someone", install_types=disnake.ApplicationInstallTypes.all(), contexts=disnake.InteractionContextTypes(guild=True, bot_dm=True, private_channel=True))
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def bonk_user(self, inter, target:
	    Optional[disnake.User] = None):
		await self._send_action(
			inter,
			title="🔨 Bonk",
			desc_self="bonks themselves",
			desc_target="bonks {target} (bonk!)",
			desc_all="bonks everyone",
			target=target,
			emoji="🔨",
			gif_query="anime bonk",
			nekos_category="bonk",
		)

	@commands.command(name="slap", description="Slap someone (playfully)")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def slap(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="👋 Slap",
			desc_self="slaps themselves",
			desc_target="slaps {target}",
			desc_all="slaps everyone",
			target=target,
			emoji="👋",
			gif_query="anime slap",
			nekos_category="slap",
		)

	@commands.slash_command(name="slap", description="Slap someone (playfully)", install_types=disnake.ApplicationInstallTypes.all(), contexts=disnake.InteractionContextTypes(guild=True, bot_dm=True, private_channel=True))
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def slap_user(self, inter, target:
	    Optional[disnake.User] = None):
		await self._send_action(
			inter,
			title="👋 Slap",
			desc_self="slaps themselves",
			desc_target="slaps {target}",
			desc_all="slaps everyone",
			target=target,
			emoji="👋",
			gif_query="anime slap",
			nekos_category="slap",
		)

	@commands.command(name="poke", description="Poke someone")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def poke(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="👉 Poke",
			desc_self="pokes themselves",
			desc_target="pokes {target}",
			desc_all="pokes everyone",
			target=target,
			emoji="👉",
			gif_query="anime poke",
			nekos_category="poke",
		)

	@commands.slash_command(name="poke", description="Poke someone", install_types=disnake.ApplicationInstallTypes.all(), contexts=disnake.InteractionContextTypes(guild=True, bot_dm=True, private_channel=True))
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def poke_user(self, inter, target:
	    Optional[disnake.User] = None):
		await self._send_action(
			inter,
			title="👉 Poke",
			desc_self="pokes themselves",
			desc_target="pokes {target}",
			desc_all="pokes everyone",
			target=target,
			emoji="👉",
			gif_query="anime poke",
			nekos_category="poke",
		)

	@commands.command(name="blush", description="Blush or make someone blush")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def blush(self, ctx, target:
	    Optional[disnake.Member] = None):
		# Try to fetch an anime blush GIF
		gif_url, anime_name = await self._fetch_action_gif("anime blush", nekos_category="blush")

		author = ctx.author
		if target is not None:
			if target.id == author.id:
				description = f"{author.mention} blushes 😊"
			else:
				description = f"{author.mention} makes {target.mention} blush 😊"
		else:
			description = f"{author.mention} blushes 😊"

		embed = disnake.Embed(color=disnake.Color.blurple(), title="😊 Blush", description=description)
		if gif_url:
			await set_embed_gif(embed, gif_url)
			if anime_name:
				embed.set_footer(text=f"Anime: {anime_name}")
		else:
			embed.set_footer(text="Tip: Set TENOR_API_KEY for reliable GIFs")

		await ctx.send(embed=embed, allowed_mentions=disnake.AllowedMentions.none())

	@commands.slash_command(name="blush", description="Blush or make someone blush", install_types=disnake.ApplicationInstallTypes.all(), contexts=disnake.InteractionContextTypes(guild=True, bot_dm=True, private_channel=True))
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def blush_user(self, inter, target:
	    Optional[disnake.User] = None):
		await self._maybe_defer(inter)
		# Try to fetch an anime blush GIF
		gif_url, anime_name = await self._fetch_action_gif("anime blush", nekos_category="blush")

		author = inter.author
		if target is not None:
			if target.id == author.id:
				description = f"{author.mention} blushes 😊"
			else:
				description = f"{author.mention} makes {target.mention} blush 😊"
		else:
			description = f"{author.mention} blushes 😊"

		embed = disnake.Embed(color=disnake.Color.blurple(), title="😊 Blush", description=description)
		if gif_url:
			await set_embed_gif(embed, gif_url)
			if anime_name:
				embed.set_footer(text=f"Anime: {anime_name}")
		else:
			embed.set_footer(text="Tip: Set TENOR_API_KEY for reliable GIFs")

		await inter.send(embed=embed, allowed_mentions=disnake.AllowedMentions.none())

	@commands.command(name="holdhands", aliases=["hold-hands", "holdhand"], description="Hold hands with someone")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def holdhands(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="🤝 Hold Hands",
			desc_self="holds their own hand",
			desc_target="holds hands with {target}",
			desc_all="wants to hold hands",
			target=target,
			emoji="🤝",
			gif_query="anime holding hands",
			nekos_category="handhold",
		)

	@commands.slash_command(name="holdhands", description="Hold hands with someone", install_types=disnake.ApplicationInstallTypes.all(), contexts=disnake.InteractionContextTypes(guild=True, bot_dm=True, private_channel=True))
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def holdhands_user(self, inter, target:
	    Optional[disnake.User] = None):
		await self._send_action(
			inter,
			title="🤝 Hold Hands",
			desc_self="holds their own hand",
			desc_target="holds hands with {target}",
			desc_all="wants to hold hands",
			target=target,
			emoji="🤝",
			gif_query="anime holding hands",
			nekos_category="handhold",
		)

	@commands.command(name="wave", description="Wave at someone")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def wave(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="👋 Wave",
			desc_self="waves at themselves",
			desc_target="waves at {target}",
			desc_all="waves at everyone",
			target=target,
			emoji="👋",
			gif_query="anime wave",
			nekos_category="wave",
		)

	@commands.slash_command(name="wave", description="Wave at someone", install_types=disnake.ApplicationInstallTypes.all(), contexts=disnake.InteractionContextTypes(guild=True, bot_dm=True, private_channel=True))
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def wave_user(self, inter, target:
	    Optional[disnake.User] = None):
		await self._send_action(
			inter,
			title="👋 Wave",
			desc_self="waves at themselves",
			desc_target="waves at {target}",
			desc_all="waves at everyone",
			target=target,
			emoji="👋",
			gif_query="anime wave",
			nekos_category="wave",
		)

	@commands.command(name="smile", description="Smile at someone")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def smile(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="😊 Smile",
			desc_self="smiles",
			desc_target="smiles at {target}",
			desc_all="smiles at everyone",
			target=target,
			emoji="😊",
			gif_query="anime smile",
			nekos_category="smile",
		)

	@commands.slash_command(name="smile", description="Smile at someone", install_types=disnake.ApplicationInstallTypes.all(), contexts=disnake.InteractionContextTypes(guild=True, bot_dm=True, private_channel=True))
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def smile_user(self, inter, target:
	    Optional[disnake.User] = None):
		await self._send_action(
			inter,
			title="😊 Smile",
			desc_self="smiles",
			desc_target="smiles at {target}",
			desc_all="smiles at everyone",
			target=target,
			emoji="😊",
			gif_query="anime smile",
			nekos_category="smile",
		)

	@commands.command(name="laugh", aliases=["lol"], description="Laugh")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def laugh(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="😂 Laugh",
			desc_self="laughs",
			desc_target="laughs at {target}",
			desc_all="laughs",
			target=target,
			emoji="😂",
			gif_query="anime laugh",
			nekos_category="laugh",
		)

	@commands.slash_command(name="laugh", description="Laugh", install_types=disnake.ApplicationInstallTypes.all(), contexts=disnake.InteractionContextTypes(guild=True, bot_dm=True, private_channel=True))
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def laugh_user(self, inter, target:
	    Optional[disnake.User] = None):
		await self._send_action(
			inter,
			title="😂 Laugh",
			desc_self="laughs",
			desc_target="laughs at {target}",
			desc_all="laughs",
			target=target,
			emoji="😂",
			gif_query="anime laugh",
			nekos_category="laugh",
		)

	@commands.command(name="dance", description="Dance")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def dance(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="💃 Dance",
			desc_self="dances",
			desc_target="dances with {target}",
			desc_all="dances",
			target=target,
			emoji="💃",
			gif_query="anime dance",
			nekos_category="dance",
		)

	@commands.slash_command(name="dance", description="Dance", install_types=disnake.ApplicationInstallTypes.all(), contexts=disnake.InteractionContextTypes(guild=True, bot_dm=True, private_channel=True))
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def dance_user(self, inter, target:
	    Optional[disnake.User] = None):
		await self._send_action(
			inter,
			title="💃 Dance",
			desc_self="dances",
			desc_target="dances with {target}",
			desc_all="dances",
			target=target,
			emoji="💃",
			gif_query="anime dance",
			nekos_category="dance",
		)

	@commands.command(name="bite", description="Bite someone (playfully)")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def bite(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="😬 Bite",
			desc_self="bites themselves",
			desc_target="bites {target}",
			desc_all="bites everyone",
			target=target,
			emoji="😬",
			gif_query="anime bite",
			nekos_category="bite",
		)

	@commands.slash_command(name="bite", description="Bite someone (playfully)", install_types=disnake.ApplicationInstallTypes.all(), contexts=disnake.InteractionContextTypes(guild=True, bot_dm=True, private_channel=True))
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def bite_user(self, inter, target:
	    Optional[disnake.User] = None):
		await self._send_action(
			inter,
			title="😬 Bite",
			desc_self="bites themselves",
			desc_target="bites {target}",
			desc_all="bites everyone",
			target=target,
			emoji="😬",
			gif_query="anime bite",
			nekos_category="bite",
		)

	@commands.command(name="tickle", description="Tickle someone")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def tickle(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="🤭 Tickle",
			desc_self="tickles themselves",
			desc_target="tickles {target}",
			desc_all="tickles everyone",
			target=target,
			emoji="🤭",
			gif_query="anime tickle",
			nekos_category="tickle",
		)

	@commands.slash_command(name="tickle", description="Tickle someone", install_types=disnake.ApplicationInstallTypes.all(), contexts=disnake.InteractionContextTypes(guild=True, bot_dm=True, private_channel=True))
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def tickle_user(self, inter, target:
	    Optional[disnake.User] = None):
		await self._send_action(
			inter,
			title="🤭 Tickle",
			desc_self="tickles themselves",
			desc_target="tickles {target}",
			desc_all="tickles everyone",
			target=target,
			emoji="🤭",
			gif_query="anime tickle",
			nekos_category="tickle",
		)

	@commands.command(name="wink", description="Wink at someone")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def wink(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="😉 Wink",
			desc_self="winks",
			desc_target="winks at {target}",
			desc_all="winks at everyone",
			target=target,
			emoji="😉",
			gif_query="anime wink",
			nekos_category="wink",
		)

	@commands.slash_command(name="wink", description="Wink at someone", install_types=disnake.ApplicationInstallTypes.all(), contexts=disnake.InteractionContextTypes(guild=True, bot_dm=True, private_channel=True))
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def wink_user(self, inter, target:
	    Optional[disnake.User] = None):
		await self._send_action(
			inter,
			title="😉 Wink",
			desc_self="winks",
			desc_target="winks at {target}",
			desc_all="winks at everyone",
			target=target,
			emoji="😉",
			gif_query="anime wink",
			nekos_category="wink",
		)

	@commands.command(name="thumbsup", aliases=["thumbup"], description="Give a thumbs up")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def thumbsup(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="👍 Thumbs Up",
			desc_self="gives themselves a thumbs up",
			desc_target="gives {target} a thumbs up",
			desc_all="gives everyone a thumbs up",
			target=target,
			emoji="👍",
			gif_query="anime thumbs up",
			nekos_category="thumbsup",
		)

	@commands.slash_command(name="thumbsup", description="Give a thumbs up", install_types=disnake.ApplicationInstallTypes.all(), contexts=disnake.InteractionContextTypes(guild=True, bot_dm=True, private_channel=True))
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def thumbsup_user(self, inter, target:
	    Optional[disnake.User] = None):
		await self._send_action(
			inter,
			title="👍 Thumbs Up",
			desc_self="gives themselves a thumbs up",
			desc_target="gives {target} a thumbs up",
			desc_all="gives everyone a thumbs up",
			target=target,
			emoji="👍",
			gif_query="anime thumbs up",
			nekos_category="thumbsup",
		)

	@commands.command(name="stare", description="Stare at someone")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def stare(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="👀 Stare",
			desc_self="stares at themselves",
			desc_target="stares at {target}",
			desc_all="stares",
			target=target,
			emoji="👀",
			gif_query="anime stare",
			nekos_category="stare",
		)

	@commands.slash_command(name="stare", description="Stare at someone", install_types=disnake.ApplicationInstallTypes.all(), contexts=disnake.InteractionContextTypes(guild=True, bot_dm=True, private_channel=True))
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def stare_user(self, inter, target:
	    Optional[disnake.User] = None):
		await self._send_action(
			inter,
			title="👀 Stare",
			desc_self="stares at themselves",
			desc_target="stares at {target}",
			desc_all="stares",
			target=target,
			emoji="👀",
			gif_query="anime stare",
			nekos_category="stare",
		)

	@commands.command(name="cry", description="Cry (or cry to someone)")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def cry(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="😭 Cry",
			desc_self="cries",
			desc_target="cries to {target}",
			desc_all="cries",
			target=target,
			emoji="😭",
			gif_query="anime cry",
			nekos_category="cry",
		)

	@commands.slash_command(name="cry", description="Cry (or cry to someone)", install_types=disnake.ApplicationInstallTypes.all(), contexts=disnake.InteractionContextTypes(guild=True, bot_dm=True, private_channel=True))
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def cry_user(self, inter, target:
	    Optional[disnake.User] = None):
		await self._send_action(
			inter,
			title="😭 Cry",
			desc_self="cries",
			desc_target="cries to {target}",
			desc_all="cries",
			target=target,
			emoji="😭",
			gif_query="anime cry",
			nekos_category="cry",
		)

	@commands.command(name="sad", description="Feel sad (or tell someone you're sad)")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def sad(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="😢 Sad",
			desc_self="feels sad",
			desc_target="is sad and looks at {target}",
			desc_all="feels sad",
			target=target,
			emoji="😢",
			gif_query="anime sad",
			nekos_category="cry",
		)

	@commands.slash_command(name="sad", description="Feel sad (or tell someone you're sad)", install_types=disnake.ApplicationInstallTypes.all(), contexts=disnake.InteractionContextTypes(guild=True, bot_dm=True, private_channel=True))
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def sad_user(self, inter, target:
	    Optional[disnake.User] = None):
		await self._send_action(
			inter,
			title="😢 Sad",
			desc_self="feels sad",
			desc_target="is sad and looks at {target}",
			desc_all="feels sad",
			target=target,
			emoji="😢",
			gif_query="anime sad",
			nekos_category="cry",
		)

	@commands.command(name="pout", description="Pout")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def pout(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="😤 Pout",
			desc_self="pouts",
			desc_target="pouts at {target}",
			desc_all="pouts",
			target=target,
			emoji="😤",
			gif_query="anime pout",
			nekos_category="pout",
		)

	@commands.slash_command(name="pout", description="Pout", install_types=disnake.ApplicationInstallTypes.all(), contexts=disnake.InteractionContextTypes(guild=True, bot_dm=True, private_channel=True))
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def pout_user(self, inter, target:
	    Optional[disnake.User] = None):
		await self._send_action(
			inter,
			title="😤 Pout",
			desc_self="pouts",
			desc_target="pouts at {target}",
			desc_all="pouts",
			target=target,
			emoji="😤",
			gif_query="anime pout",
			nekos_category="pout",
		)

	@commands.command(name="angry", aliases=["mad"], description="Get angry")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def angry(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="😠 Angry",
			desc_self="is angry at themselves",
			desc_target="is angry at {target}",
			desc_all="is angry",
			target=target,
			emoji="😠",
			gif_query="anime angry",
			nekos_category="angry",
		)

	@commands.slash_command(name="angry", description="Get angry", install_types=disnake.ApplicationInstallTypes.all(), contexts=disnake.InteractionContextTypes(guild=True, bot_dm=True, private_channel=True))
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def angry_user(self, inter, target:
	    Optional[disnake.User] = None):
		await self._send_action(
			inter,
			title="😠 Angry",
			desc_self="is angry at themselves",
			desc_target="is angry at {target}",
			desc_all="is angry",
			target=target,
			emoji="😠",
			gif_query="anime angry",
			nekos_category="angry",
		)

	@commands.command(name="nom", aliases=["eat"], description="Nom on something")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def nom(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="😋 Nom",
			desc_self="noms on food",
			desc_target="noms on {target}",
			desc_all="is nomming",
			target=target,
			emoji="😋",
			gif_query="anime eating",
			nekos_category="nom",
		)

	@commands.slash_command(name="nom", description="Nom on something", install_types=disnake.ApplicationInstallTypes.all(), contexts=disnake.InteractionContextTypes(guild=True, bot_dm=True, private_channel=True))
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def nom_user(self, inter, target:
	    Optional[disnake.User] = None):
		await self._send_action(
			inter,
			title="😋 Nom",
			desc_self="noms on food",
			desc_target="noms on {target}",
			desc_all="is nomming",
			target=target,
			emoji="😋",
			gif_query="anime eating",
			nekos_category="nom",
		)

	@commands.command(name="sleep", description="Go to sleep")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def sleep(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="😴 Sleep",
			desc_self="falls asleep",
			desc_target="sleeps with {target}",
			desc_all="is sleeping",
			target=target,
			emoji="😴",
			gif_query="anime sleep",
			nekos_category="sleep",
		)

	@commands.slash_command(name="sleep", description="Go to sleep", install_types=disnake.ApplicationInstallTypes.all(), contexts=disnake.InteractionContextTypes(guild=True, bot_dm=True, private_channel=True))
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def sleep_user(self, inter, target:
	    Optional[disnake.User] = None):
		await self._send_action(
			inter,
			title="😴 Sleep",
			desc_self="falls asleep",
			desc_target="sleeps with {target}",
			desc_all="is sleeping",
			target=target,
			emoji="😴",
			gif_query="anime sleep",
			nekos_category="sleep",
		)

	@commands.command(name="boop", description="Boop someone playfully")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def boop(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="🔔 Boop",
			desc_self="gives themselves a boop",
			desc_target="boops {target}",
			desc_all="boops everyone",
			target=target,
			emoji="👆",
			gif_query="boop",
		)

	@commands.slash_command(name="boop", description="Boop someone playfully", install_types=disnake.ApplicationInstallTypes.all(), contexts=disnake.InteractionContextTypes(guild=True, bot_dm=True, private_channel=True))
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def boop_user(self, inter, target:
	    Optional[disnake.User] = None):
		await self._send_action(
			inter,
			title="🔔 Boop",
			desc_self="gives themselves a boop",
			desc_target="boops {target}",
			desc_all="boops everyone",
			target=target,
			emoji="👆",
			gif_query="boop",
		)

	@commands.command(name="dab", description="Do a dab (fun)" )
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def dab(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="💫 Dab",
			desc_self="dabs proudly",
			desc_target="dabs with {target}",
			desc_all="dabs",
			target=target,
			emoji="💃",
			gif_query="anime dab",
		)

	@commands.slash_command(name="dab", description="Do a dab (fun)", install_types=disnake.ApplicationInstallTypes.all(), contexts=disnake.InteractionContextTypes(guild=True, bot_dm=True, private_channel=True))
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def dab_user(self, inter, target:
	    Optional[disnake.User] = None):
		await self._send_action(
			inter,
			title="💫 Dab",
			desc_self="dabs proudly",
			desc_target="dabs with {target}",
			desc_all="dabs",
			target=target,
			emoji="💃",
			gif_query="anime dab",
		)

	@commands.command(name="cheer", description="Cheer for someone or something")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def cheer(self, ctx, target:
	    Optional[disnake.Member] = None, *, message: Optional[str] = None):
		# Custom cheer message support
		author = ctx.author
		if target is not None:
			if target.id == author.id:
				desc = f"{author.mention} cheers loudly! {message or ''}"
			else:
				desc = f"{author.mention} cheers for {target.mention}! {message or ''}"
		else:
			desc = f"{author.mention} cheers! {message or ''}"

		embed = disnake.Embed(color=disnake.Color.gold(), title="🎉 Cheer", description=desc)
		gif_url, anime_name = await self._fetch_action_gif("anime cheer", nekos_category="happy")
		if gif_url:
			await set_embed_gif(embed, gif_url)
			if anime_name:
				embed.set_footer(text=f"Anime: {anime_name}")
		await ctx.send(embed=embed, allowed_mentions=disnake.AllowedMentions.none())

	@commands.slash_command(name="cheer", description="Cheer for someone or something", install_types=disnake.ApplicationInstallTypes.all(), contexts=disnake.InteractionContextTypes(guild=True, bot_dm=True, private_channel=True))
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def cheer_user(self, inter, target:
	    Optional[disnake.User] = None, *, message: Optional[str] = None):
		await self._maybe_defer(inter)
		# Custom cheer message support
		author = inter.author
		if target is not None:
			if target.id == author.id:
				desc = f"{author.mention} cheers loudly! {message or ''}"
			else:
				desc = f"{author.mention} cheers for {target.mention}! {message or ''}"
		else:
			desc = f"{author.mention} cheers! {message or ''}"

		embed = disnake.Embed(color=disnake.Color.gold(), title="🎉 Cheer", description=desc)
		gif_url, anime_name = await self._fetch_action_gif("anime cheer", nekos_category="happy")
		if gif_url:
			await set_embed_gif(embed, gif_url)
			if anime_name:
				embed.set_footer(text=f"Anime: {anime_name}")
		await inter.send(embed=embed, allowed_mentions=disnake.AllowedMentions.none())

	@commands.command(name="congrats", description="Congratulate someone")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def congrats(self, ctx, target:
	    Optional[disnake.Member] = None, *, reason: Optional[str] = None):
		author = ctx.author
		if target is not None:
			if target.id == author.id:
				desc = f"{author.mention} congratulates themselves! {reason or ''}"
			else:
				desc = f"{author.mention} congratulates {target.mention}! {reason or ''}"
		else:
			desc = f"{author.mention} sends congratulations! {reason or ''}"

		embed = disnake.Embed(color=disnake.Color.green(), title="🎊 Congratulations", description=desc)
		gif_url, anime_name = await self._fetch_action_gif("anime congratulations", nekos_category="clap")
		if gif_url:
			await set_embed_gif(embed, gif_url)
			if anime_name:
				embed.set_footer(text=f"Anime: {anime_name}")
		await ctx.send(embed=embed, allowed_mentions=disnake.AllowedMentions.none())

	@commands.slash_command(name="congrats", description="Congratulate someone", install_types=disnake.ApplicationInstallTypes.all(), contexts=disnake.InteractionContextTypes(guild=True, bot_dm=True, private_channel=True))
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def congrats_user(self, inter, target:
	    Optional[disnake.User] = None, *, reason: Optional[str] = None):
		await self._maybe_defer(inter)
		author = inter.author
		if target is not None:
			if target.id == author.id:
				desc = f"{author.mention} congratulates themselves! {reason or ''}"
			else:
				desc = f"{author.mention} congratulates {target.mention}! {reason or ''}"
		else:
			desc = f"{author.mention} sends congratulations! {reason or ''}"

		embed = disnake.Embed(color=disnake.Color.green(), title="🎊 Congratulations", description=desc)
		gif_url, anime_name = await self._fetch_action_gif("anime congratulations", nekos_category="clap")
		if gif_url:
			await set_embed_gif(embed, gif_url)
			if anime_name:
				embed.set_footer(text=f"Anime: {anime_name}")
		await inter.send(embed=embed, allowed_mentions=disnake.AllowedMentions.none())

	@commands.command(name="facepalm", description="Perform a facepalm")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def facepalm(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="🤦 Facepalm",
			desc_self="facepalms",
			desc_target="facepalms at {target}",
			desc_all="facepalms",
			target=target,
			emoji="🤦",
			gif_query="facepalm",
			nekos_category="facepalm",
		)

	@commands.slash_command(name="facepalm", description="Perform a facepalm", install_types=disnake.ApplicationInstallTypes.all(), contexts=disnake.InteractionContextTypes(guild=True, bot_dm=True, private_channel=True))
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def facepalm_user(self, inter, target:
	    Optional[disnake.User] = None):
		await self._send_action(
			inter,
			title="🤦 Facepalm",
			desc_self="facepalms",
			desc_target="facepalms at {target}",
			desc_all="facepalms",
			target=target,
			emoji="🤦",
			gif_query="facepalm",
			nekos_category="facepalm",
		)

	@commands.command(name="shrug", description="Shrug (I don't know)")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def shrug(self, ctx):
		author = ctx.author
		desc = f"{author.mention} shrugs ¯\\_(ツ)_/¯"
		embed = disnake.Embed(color=disnake.Color.light_grey(), title="🤷 Shrug", description=desc)
		gif_url, anime_name = await self._fetch_action_gif("anime shrug", nekos_category="shrug")
		if gif_url:
			await set_embed_gif(embed, gif_url)
			if anime_name:
				embed.set_footer(text=f"Anime: {anime_name}")
		await ctx.send(embed=embed, allowed_mentions=disnake.AllowedMentions.none())

	@commands.slash_command(name="shrug", description="Shrug (I don't know)", install_types=disnake.ApplicationInstallTypes.all(), contexts=disnake.InteractionContextTypes(guild=True, bot_dm=True, private_channel=True))
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def shrug_user(self, inter):
		await self._maybe_defer(inter)
		author = inter.author
		desc = f"{author.mention} shrugs ¯\\_(ツ)_/¯"
		embed = disnake.Embed(color=disnake.Color.light_grey(), title="🤷 Shrug", description=desc)
		gif_url, anime_name = await self._fetch_action_gif("anime shrug", nekos_category="shrug")
		if gif_url:
			await set_embed_gif(embed, gif_url)
			if anime_name:
				embed.set_footer(text=f"Anime: {anime_name}")
		await inter.send(embed=embed, allowed_mentions=disnake.AllowedMentions.none())

	@commands.command(name="flipoff", aliases=["flip_off", "middlefinger"], description="Flip someone off (rude gesture)")
	@commands.cooldown(1, 6, commands.BucketType.user)
	async def flipoff(self, ctx, target:
	    Optional[disnake.Member] = None):
		# Non-graphic rude gesture; keep content minimal and respectful
		author = ctx.author
		if target is not None and target.id != author.id:
			desc = f"{author.mention} gives {target.mention} a cheeky flip-off 🤨"
		elif target is not None and target.id == author.id:
			desc = f"{author.mention} flips themselves off (honestly) 🤦"
		else:
			desc = f"{author.mention} flips someone off somewhere 🤨"
		embed = disnake.Embed(color=disnake.Color.dark_gold(), title="🖕 Flip Off", description=desc)
		gif, _ = await self._fetch_action_gif("flip off", action_key="flipoff")
		if gif:
			await set_embed_gif(embed, gif)
		await ctx.send(embed=embed, allowed_mentions=disnake.AllowedMentions.none())

	@commands.slash_command(name="flipoff", description="Flip someone off (rude gesture)", install_types=disnake.ApplicationInstallTypes.all(), contexts=disnake.InteractionContextTypes(guild=True, bot_dm=True, private_channel=True))
	@commands.cooldown(1, 6, commands.BucketType.user)
	async def flipoff_user(self, inter, target:
	    Optional[disnake.User] = None):
		await self._maybe_defer(inter)
		# Non-graphic rude gesture; keep content minimal and respectful
		author = inter.author
		if target is not None and target.id != author.id:
			desc = f"{author.mention} gives {target.mention} a cheeky flip-off 🤨"
		elif target is not None and target.id == author.id:
			desc = f"{author.mention} flips themselves off (honestly) 🤦"
		else:
			desc = f"{author.mention} flips someone off somewhere 🤨"
		embed = disnake.Embed(color=disnake.Color.dark_gold(), title="🖕 Flip Off", description=desc)
		gif, _ = await self._fetch_action_gif("flip off", action_key="flipoff")
		if gif:
			await set_embed_gif(embed, gif)
		await inter.send(embed=embed, allowed_mentions=disnake.AllowedMentions.none())

	@commands.command(name="tableflip", aliases=["flip"], description="Flip a table (fun)")
	@commands.cooldown(1, 6, commands.BucketType.user)
	async def tableflip(self, ctx):
		# Classic table flip emoticon
		embed = disnake.Embed(color=disnake.Color.red(), title="(╯°□°)╯︵ ┻━┻", description=f"{ctx.author.mention} flips the table!")
		gif, anime_name = await self._fetch_action_gif("table flip", nekos_category="tableflip")
		if gif:
			await set_embed_gif(embed, gif)
			if anime_name:
				embed.set_footer(text=f"Anime: {anime_name}")
		await ctx.send(embed=embed, allowed_mentions=disnake.AllowedMentions.none())

	@commands.slash_command(name="tableflip", description="Flip a table (fun)", install_types=disnake.ApplicationInstallTypes.all(), contexts=disnake.InteractionContextTypes(guild=True, bot_dm=True, private_channel=True))
	@commands.cooldown(1, 6, commands.BucketType.user)
	async def tableflip_user(self, inter):
		await self._maybe_defer(inter)
		# Classic table flip emoticon
		embed = disnake.Embed(color=disnake.Color.red(), title="(╯°□°)╯︵ ┻━┻", description=f"{inter.author.mention} flips the table!")
		gif, anime_name = await self._fetch_action_gif("table flip", nekos_category="tableflip")
		if gif:
			await set_embed_gif(embed, gif)
			if anime_name:
				embed.set_footer(text=f"Anime: {anime_name}")
		await inter.send(embed=embed, allowed_mentions=disnake.AllowedMentions.none())

	@commands.command(name="unflip", aliases=["fix"], description="Put the table back down")
	@commands.cooldown(1, 6, commands.BucketType.user)
	async def unflip(self, ctx):
		embed = disnake.Embed(color=disnake.Color.green(), title="┬─┬ ノ( ゜-゜ノ)", description=f"{ctx.author.mention} calmly puts the table back")
		gif, _ = await self._fetch_action_gif("table put back", action_key="unflip")
		if gif:
			await set_embed_gif(embed, gif)
		await ctx.send(embed=embed, allowed_mentions=disnake.AllowedMentions.none())

	@commands.slash_command(name="unflip", description="Put the table back down", install_types=disnake.ApplicationInstallTypes.all(), contexts=disnake.InteractionContextTypes(guild=True, bot_dm=True, private_channel=True))
	@commands.cooldown(1, 6, commands.BucketType.user)
	async def unflip_user(self, inter):
		await self._maybe_defer(inter)
		embed = disnake.Embed(color=disnake.Color.green(), title="┬─┬ ノ( ゜-゜ノ)", description=f"{inter.author.mention} calmly puts the table back")
		gif, _ = await self._fetch_action_gif("table put back", action_key="unflip")
		if gif:
			await set_embed_gif(embed, gif)
		await inter.send(embed=embed, allowed_mentions=disnake.AllowedMentions.none())

	@commands.command(name="salute", description="Salute someone")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def salute(self, ctx, target:
	    Optional[disnake.Member] = None):
		author = ctx.author
		if target is not None and target.id != author.id:
			desc = f"{author.mention} salutes {target.mention} 🇺🇸"
		elif target is not None and target.id == author.id:
			desc = f"{author.mention} salutes themselves 🇺🇸"
		else:
			desc = f"{author.mention} gives a crisp salute 🇺🇸"
		embed = disnake.Embed(color=disnake.Color.blue(), title="🫡 Salute", description=desc)
		gif, anime_name = await self._fetch_action_gif("anime salute", nekos_category="salute")
		if gif:
			await set_embed_gif(embed, gif)
			if anime_name:
				embed.set_footer(text=f"Anime: {anime_name}")
		await ctx.send(embed=embed, allowed_mentions=disnake.AllowedMentions.none())

	@commands.slash_command(name="salute", description="Salute someone", install_types=disnake.ApplicationInstallTypes.all(), contexts=disnake.InteractionContextTypes(guild=True, bot_dm=True, private_channel=True))
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def salute_user(self, inter, target:
	    Optional[disnake.User] = None):
		await self._maybe_defer(inter)
		author = inter.author
		if target is not None and target.id != author.id:
			desc = f"{author.mention} salutes {target.mention} 🇺🇸"
		elif target is not None and target.id == author.id:
			desc = f"{author.mention} salutes themselves 🇺🇸"
		else:
			desc = f"{author.mention} gives a crisp salute 🇺🇸"
		embed = disnake.Embed(color=disnake.Color.blue(), title="🫡 Salute", description=desc)
		gif, anime_name = await self._fetch_action_gif("anime salute", nekos_category="salute")
		if gif:
			await set_embed_gif(embed, gif)
			if anime_name:
				embed.set_footer(text=f"Anime: {anime_name}")
		await inter.send(embed=embed, allowed_mentions=disnake.AllowedMentions.none())

	@commands.command(name="peace", aliases=["v","✌"], description="Send a peace sign")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def peace(self, ctx, target:
	    Optional[disnake.Member] = None):
		author = ctx.author
		if target is not None and target.id != author.id:
			desc = f"{author.mention} sends peace to {target.mention} ✌️"
		else:
			desc = f"{author.mention} sends peace ✌️"
		embed = disnake.Embed(color=disnake.Color.teal(), title="✌️ Peace", description=desc)
		gif, _ = await self._fetch_action_gif("anime peace sign", action_key="peace")
		if gif:
			await set_embed_gif(embed, gif)
		await ctx.send(embed=embed, allowed_mentions=disnake.AllowedMentions.none())

	# ========== NSFW Commands (Age-Restricted) ==========
	# These commands only work in NSFW/age-restricted channels

	async def _check_nsfw(self, ctx) -> bool:
		"""NSFW commands work in age-restricted channels (Discord enforces 18+
		there) and in DMs with the bot for users who passed our own age check
		(utils/age_verify). Anyone else in a DM gets the verification prompt.
		/nsfw does its own checks first and marks its ctx preapproved."""
		if getattr(ctx, "nsfw_preapproved", False):
			return True
		if isinstance(ctx.channel, disnake.DMChannel):
			if age_verify.is_verified(ctx.author.id):
				return True
			embed, view = age_verify.build_prompt(ctx.author.id)
			await ctx.send(embed=embed, view=view if view is not None else disnake.utils.MISSING)
			return False
		if not ctx.channel.is_nsfw():
			embed = disnake.Embed(
				color=disnake.Color.red(),
				title="🔞 Age Restricted",
				description="This command can only be used in age-restricted (NSFW) channels.\n\nServer admins can mark a channel as age-restricted in channel settings."
			)
			await ctx.send(embed=embed, delete_after=10)
			return False
		return True

	@commands.slash_command(name="peace", description="Send a peace sign", install_types=disnake.ApplicationInstallTypes.all(), contexts=disnake.InteractionContextTypes(guild=True, bot_dm=True, private_channel=True))
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def peace_user(self, inter, target:
	    Optional[disnake.User] = None):
		await self._maybe_defer(inter)
		author = inter.author
		if target is not None and target.id != author.id:
			desc = f"{author.mention} sends peace to {target.mention} ✌️"
		else:
			desc = f"{author.mention} sends peace ✌️"
		embed = disnake.Embed(color=disnake.Color.teal(), title="✌️ Peace", description=desc)
		gif, _ = await self._fetch_action_gif("anime peace sign", action_key="peace")
		if gif:
			await set_embed_gif(embed, gif)
		await inter.send(embed=embed, allowed_mentions=disnake.AllowedMentions.none())

	@commands.command(name="spank", description="[NSFW] Spank someone")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def spank(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 Spank",
			desc_self="spanks themselves",
			desc_target="spanks {target}",
			desc_all="is spanking",
			target=target,
			emoji="👋",
			gif_query="anime spank",
		)

	@commands.command(name="lick", description="[NSFW] Lick someone")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def lick(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 Lick",
			desc_self="licks themselves",
			desc_target="licks {target}",
			desc_all="is licking",
			target=target,
			emoji="👅",
			gif_query="anime lick",
		)

	@commands.command(name="grope", description="[NSFW] Grope someone")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def grope(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 Grope",
			desc_self="gropes themselves",
			desc_target="gropes {target}",
			desc_all="is groping",
			target=target,
			emoji="🤚",
			gif_query="anime grope",
		)

	@commands.command(name="seduce", description="[NSFW] Seduce someone")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def seduce(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 Seduce",
			desc_self="tries to seduce themselves",
			desc_target="seduces {target}",
			desc_all="is being seductive",
			target=target,
			emoji="😏",
			gif_query="anime seduce",
		)

	@commands.command(name="strip", description="[NSFW] Strip tease")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def strip(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 Strip",
			desc_self="does a strip tease",
			desc_target="strips for {target}",
			desc_all="is stripping",
			target=target,
			emoji="💃",
			gif_query="anime strip tease",
		)

	@commands.command(name="makeout", description="[NSFW] Make out with someone")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def makeout(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 Make Out",
			desc_self="makes out with themselves (somehow)",
			desc_target="makes out with {target}",
			desc_all="wants to make out",
			target=target,
			emoji="💋",
			gif_query="anime make out",
		)

	@commands.command(name="eatout", aliases=["cunnilingus", "godown"], description="[NSFW] Go down on someone")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def eatout(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 Eat Out",
			desc_self="goes down on themselves (impressive)",
			desc_target="goes down on {target}",
			desc_all="wants to go down on someone",
			target=target,
			emoji="👅",
			gif_query="anime cunnilingus",
		)

	@commands.command(name="fuck", aliases=["pound", "screw"], description="[NSFW] Fuck someone")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def fuck(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 Fuck",
			desc_self="fucks themselves (how?)",
			desc_target="fucks {target}",
			desc_all="is looking to fuck",
			target=target,
			emoji="🍆",
			gif_query="anime sex",
		)

	@commands.command(name="doggystyle", aliases=["doggy"], description="[NSFW] Take someone from behind")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def doggystyle(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 Doggystyle",
			desc_self="does it doggystyle with themselves (somehow)",
			desc_target="takes {target} from behind",
			desc_all="wants it doggystyle",
			target=target,
			emoji="🐕",
			gif_query="anime doggystyle",
		)

	@commands.command(name="missionary", description="[NSFW] Go missionary with someone")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def missionary(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 Missionary",
			desc_self="goes missionary with themselves (somehow)",
			desc_target="goes missionary with {target}",
			desc_all="wants to go missionary",
			target=target,
			emoji="🛏️",
			gif_query="anime missionary",
		)

	@commands.command(name="mount", aliases=["straddle"], description="[NSFW] Mount someone")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def mount(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 Mount",
			desc_self="mounts themselves (how?)",
			desc_target="mounts {target}",
			desc_all="is looking to mount someone",
			target=target,
			emoji="🏇",
			gif_query="anime mount",
		)

	@commands.command(name="creampie", description="[NSFW] Give someone a creampie")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def creampie(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 Creampie",
			desc_self="gives themselves a creampie (somehow)",
			desc_target="gives {target} a creampie",
			desc_all="wants to give a creampie",
			target=target,
			emoji="💦",
			gif_query="anime creampie",
		)

	@commands.command(name="facefuck", description="[NSFW] Fuck someone's face")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def facefuck(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 Face Fuck",
			desc_self="facefucks themselves (how?)",
			desc_target="facefucks {target}",
			desc_all="wants to facefuck someone",
			target=target,
			emoji="😮",
			gif_query="anime facefuck",
		)

	@commands.command(name="pindown", aliases=["pin"], description="[NSFW] Pin someone down")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def pindown(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 Pin Down",
			desc_self="pins themselves down (why?)",
			desc_target="pins {target} down",
			desc_all="is looking to pin someone down",
			target=target,
			emoji="⛓️",
			gif_query="anime pin down",
		)

	@commands.command(name="grind", aliases=["grindon"], description="[NSFW] Grind on someone")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def grind(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 Grind",
			desc_self="grinds on themselves (somehow)",
			desc_target="grinds on {target}",
			desc_all="wants to grind on someone",
			target=target,
			emoji="🔥",
			gif_query="anime grind",
		)

	@commands.command(name="yuri", description="[NSFW] Share a yuri moment with someone")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def yuri(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 Yuri",
			desc_self="has a yuri moment with themselves (somehow)",
			desc_target="has a yuri moment with {target}",
			desc_all="is in the mood for some yuri",
			target=target,
			emoji="🌸",
			gif_query="anime yuri",
		)

	@commands.command(name="yaoi", description="[NSFW] Share a yaoi moment with someone")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def yaoi(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 Yaoi",
			desc_self="has a yaoi moment with themselves (somehow)",
			desc_target="has a yaoi moment with {target}",
			desc_all="is in the mood for some yaoi",
			target=target,
			emoji="🌹",
			gif_query="anime yaoi",
		)

	@commands.command(name="threesome", aliases=["3some"], description="[NSFW] Invite someone to a threesome")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def threesome(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 Threesome",
			desc_self="has a threesome with themselves (impressive)",
			desc_target="invites {target} to a threesome",
			desc_all="is looking for a threesome",
			target=target,
			emoji="👯",
			gif_query="anime threesome",
		)

	@commands.command(name="cowgirl", description="[NSFW] Get on top of someone")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def cowgirl(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 Cowgirl",
			desc_self="rides themselves cowgirl (how?)",
			desc_target="gets on top of {target} cowgirl",
			desc_all="wants to go cowgirl",
			target=target,
			emoji="🤠",
			gif_query="anime cowgirl",
		)

	@commands.command(name="reversecowgirl", aliases=["revcowgirl"], description="[NSFW] Go reverse cowgirl on someone")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def reversecowgirl(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 Reverse Cowgirl",
			desc_self="goes reverse cowgirl on themselves (how?)",
			desc_target="goes reverse cowgirl on {target}",
			desc_all="wants to go reverse cowgirl",
			target=target,
			emoji="🔄",
			gif_query="anime reverse cowgirl",
		)

	@commands.command(name="spooning", aliases=["spoon"], description="[NSFW] Spoon with someone")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def spooning(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 Spooning",
			desc_self="spoons with themselves (lonely)",
			desc_target="spoons {target} from behind",
			desc_all="wants to be spooned",
			target=target,
			emoji="🥄",
			gif_query="anime spooning",
		)

	@commands.command(name="orgasm", aliases=["climax"], description="[NSFW] Reach the finish line")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def orgasm(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 Orgasm",
			desc_self="reaches climax all by themselves",
			desc_target="reaches climax with {target}",
			desc_all="is reaching climax",
			target=target,
			emoji="🥵",
			gif_query="anime orgasm",
		)

	@commands.command(name="facial", description="[NSFW] Give someone a facial")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def facial(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 Facial",
			desc_self="gives themselves a facial (somehow)",
			desc_target="gives {target} a facial",
			desc_all="wants to give a facial",
			target=target,
			emoji="💦",
			gif_query="anime facial",
		)

	@commands.command(name="swallow", description="[NSFW] Swallow it all")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def swallow(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 Swallow",
			desc_self="swallows it all (alone)",
			desc_target="swallows it all for {target}",
			desc_all="is ready to swallow",
			target=target,
			emoji="😋",
			gif_query="anime swallow",
		)

	@commands.command(name="tease", description="[NSFW] Tease someone")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def tease(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 Tease",
			desc_self="teases themselves",
			desc_target="teases {target}",
			desc_all="is being a tease",
			target=target,
			emoji="😈",
			gif_query="anime tease",
		)

	@commands.command(name="neckkiss", aliases=["hickey"], description="[NSFW] Kiss someone's neck")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def neckkiss(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 Neck Kiss",
			desc_self="kisses their own neck (flexible)",
			desc_target="kisses {target}'s neck",
			desc_all="wants neck kisses",
			target=target,
			emoji="😘",
			gif_query="anime neck kiss",
		)

	@commands.command(name="nibble", description="[NSFW] Nibble on someone")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def nibble(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 Nibble",
			desc_self="nibbles on themselves",
			desc_target="nibbles on {target}",
			desc_all="wants to nibble on someone",
			target=target,
			emoji="🦷",
			gif_query="anime nibble bite",
		)

	@commands.command(name="lapdance", description="[NSFW] Give someone a lap dance")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def lapdance(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 Lap Dance",
			desc_self="gives themselves a lap dance (sad)",
			desc_target="gives {target} a lap dance",
			desc_all="is offering lap dances",
			target=target,
			emoji="💃",
			gif_query="anime lap dance",
		)

	@commands.command(name="massage", aliases=["rubdown"], description="[NSFW] Give someone a sensual massage")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def massage(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 Massage",
			desc_self="massages themselves",
			desc_target="gives {target} a slow, sensual massage",
			desc_all="is offering massages",
			target=target,
			emoji="💆",
			gif_query="anime massage",
		)

	@commands.command(name="twerk", description="[NSFW] Twerk for someone")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def twerk(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 Twerk",
			desc_self="twerks for themselves",
			desc_target="twerks for {target}",
			desc_all="is twerking",
			target=target,
			emoji="🍑",
			gif_query="anime twerk",
		)

	@commands.command(name="standing", aliases=["standup"], description="[NSFW] Take someone standing up")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def standing(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 Standing",
			desc_self="does it standing up with themselves (somehow)",
			desc_target="takes {target} standing up",
			desc_all="wants to do it standing up",
			target=target,
			emoji="🧍",
			gif_query="anime standing sex",
		)

	@commands.command(name="bendover", aliases=["bend"], description="[NSFW] Bend someone over")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def bendover(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 Bend Over",
			desc_self="bends themselves over",
			desc_target="bends {target} over",
			desc_all="wants to bend someone over",
			target=target,
			emoji="🍑",
			gif_query="anime bend over",
		)

	@commands.command(name="squirt", description="[NSFW] Make someone squirt")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def squirt(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 Squirt",
			desc_self="makes themselves squirt (impressive)",
			desc_target="makes {target} squirt",
			desc_all="wants to make someone squirt",
			target=target,
			emoji="💦",
			gif_query="anime squirt",
		)

	@commands.command(name="cumshot", description="[NSFW] Finish on someone")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def cumshot(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 Cumshot",
			desc_self="finishes on themselves (somehow)",
			desc_target="finishes on {target}",
			desc_all="is about to finish",
			target=target,
			emoji="💦",
			gif_query="anime cumshot",
		)

	@commands.command(name="frenchkiss", aliases=["french"], description="[NSFW] French kiss someone")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def frenchkiss(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 French Kiss",
			desc_self="french kisses themselves (how?)",
			desc_target="gives {target} a deep french kiss",
			desc_all="wants a deep french kiss",
			target=target,
			emoji="👄",
			gif_query="anime french kiss",
		)

	@commands.command(name="liftup", description="[NSFW] Lift someone up against the wall")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def liftup(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 Lift Up",
			desc_self="lifts themselves up (impressive)",
			desc_target="lifts {target} up against the wall",
			desc_all="wants to lift someone up",
			target=target,
			emoji="🧱",
			gif_query="anime lift up wall",
		)

	@commands.command(name="bounce", description="[NSFW] Bounce on someone")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def bounce(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 Bounce",
			desc_self="bounces on themselves (how?)",
			desc_target="bounces on {target}",
			desc_all="wants to bounce on someone",
			target=target,
			emoji="🍑",
			gif_query="anime bounce",
		)

	@commands.command(name="slobber", aliases=["sloppy"], description="[NSFW] Give someone a sloppy blowjob")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def slobber(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 Slobber",
			desc_self="gets sloppy with themselves (somehow)",
			desc_target="gives {target} a slow, sloppy blowjob",
			desc_all="is in the mood to get sloppy",
			target=target,
			emoji="💦",
			gif_query="anime sloppy blowjob",
		)

	@commands.command(name="lapsit", aliases=["sitlap"], description="[NSFW] Sit on someone's lap")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def lapsit(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 Lap Sit",
			desc_self="sits on their own lap (physics?)",
			desc_target="sits on {target}'s lap",
			desc_all="wants somebody's lap",
			target=target,
			emoji="🪑",
			gif_query="anime lap sit",
		)

	@commands.command(name="smother", description="[NSFW] Smother someone against your chest")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def smother(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 Smother",
			desc_self="smothers themselves (how?)",
			desc_target="pulls {target} in and smothers them",
			desc_all="wants to smother someone",
			target=target,
			emoji="🤗",
			gif_query="anime smother",
		)

	@commands.command(name="worship", description="[NSFW] Worship someone's body")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def worship(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 Worship",
			desc_self="worships their own body",
			desc_target="worships {target}'s body",
			desc_all="wants to worship someone",
			target=target,
			emoji="🙇",
			gif_query="anime worship kiss",
		)

	@commands.command(name="stroke", description="[NSFW] Stroke someone slowly")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def stroke(self, ctx, target:
	    Optional[disnake.Member] = None):
		if not await self._check_nsfw(ctx):
			return
		await self._send_action(
			ctx,
			title="🔞 Stroke",
			desc_self="strokes themselves",
			desc_target="slowly strokes {target}",
			desc_all="is in the mood to stroke",
			target=target,
			emoji="✋",
			gif_query="anime stroke",
		)

	# ========== More emotions ==========
	# Every remaining nekos.best reaction category as a prefix command. They share
	# one /emote slash command (Discord caps a bot at 100 global slash commands),
	# which works in servers and in DMs, including from a user install.

	@commands.command(name="baka", description="Call someone a baka")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def baka(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="😤 Baka",
			desc_self="calls themselves a baka",
			desc_target="calls {target} a baka",
			desc_all="calls everyone a baka",
			target=target,
			emoji="😤",
			gif_query="anime baka",
			nekos_category="baka",
		)

	@commands.command(name="bleh", description="Stick your tongue out at someone")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def bleh(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="😛 Bleh",
			desc_self="sticks their tongue out at themselves",
			desc_target="sticks their tongue out at {target}",
			desc_all="sticks their tongue out",
			target=target,
			emoji="😛",
			gif_query="anime bleh",
			nekos_category="bleh",
		)

	@commands.command(name="blowkiss", aliases=["kissblow"], description="Blow a kiss to someone")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def blowkiss(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="😘 Blow Kiss",
			desc_self="blows themselves a kiss",
			desc_target="blows {target} a kiss",
			desc_all="blows a kiss to everyone",
			target=target,
			emoji="😘",
			gif_query="anime blow kiss",
			nekos_category="blowkiss",
		)

	@commands.command(name="bored", description="Be bored (or bored of someone)")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def bored(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="🥱 Bored",
			desc_self="is bored of themselves",
			desc_target="is bored of {target}",
			desc_all="is bored",
			target=target,
			emoji="🥱",
			gif_query="anime bored",
			nekos_category="bored",
		)

	@commands.command(name="carry", description="Carry someone")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def carry(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="🤲 Carry",
			desc_self="carries themselves (how?)",
			desc_target="carries {target}",
			desc_all="is offering to carry someone",
			target=target,
			emoji="🤲",
			gif_query="anime carry",
			nekos_category="carry",
		)

	@commands.command(name="confused", description="Look confused")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def confused(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="😕 Confused",
			desc_self="is confused by themselves",
			desc_target="is confused by {target}",
			desc_all="is confused",
			target=target,
			emoji="😕",
			gif_query="anime confused",
			nekos_category="confused",
		)

	@commands.command(name="feed", description="Feed someone")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def feed(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="🍰 Feed",
			desc_self="feeds themselves",
			desc_target="feeds {target}",
			desc_all="is feeding everyone",
			target=target,
			emoji="🍰",
			gif_query="anime feed",
			nekos_category="feed",
		)

	@commands.command(name="handshake", aliases=["shakehands"], description="Shake someone's hand")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def handshake(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="🤝 Handshake",
			desc_self="shakes their own hand",
			desc_target="shakes {target}'s hand",
			desc_all="wants to shake hands",
			target=target,
			emoji="🤝",
			gif_query="anime handshake",
			nekos_category="handshake",
		)

	@commands.command(name="kabedon", description="Pin someone against the wall")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def kabedon(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="🧱 Kabedon",
			desc_self="kabedons themselves (how?)",
			desc_target="pins {target} against the wall",
			desc_all="is looking for someone to kabedon",
			target=target,
			emoji="🧱",
			gif_query="anime kabedon",
			nekos_category="kabedon",
		)

	@commands.command(name="kick", description="Kick someone (playfully, just a GIF)")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def kick(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="🦵 Kick",
			desc_self="kicks themselves",
			desc_target="kicks {target}",
			desc_all="kicks the air",
			target=target,
			emoji="🦵",
			gif_query="anime kick",
			nekos_category="kick",
		)

	@commands.command(name="lappillow", aliases=["lapsleep"], description="Offer someone a lap pillow")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def lappillow(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="😌 Lap Pillow",
			desc_self="uses their own lap as a pillow",
			desc_target="offers {target} a lap pillow",
			desc_all="is offering lap pillows",
			target=target,
			emoji="😌",
			gif_query="anime lap pillow",
			nekos_category="lappillow",
		)

	@commands.command(name="lurk", description="Lurk in the shadows")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def lurk(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="👀 Lurk",
			desc_self="lurks behind themselves",
			desc_target="lurks behind {target}",
			desc_all="is lurking",
			target=target,
			emoji="👀",
			gif_query="anime lurk",
			nekos_category="lurk",
		)

	@commands.command(name="nod", description="Nod along")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def nod(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="🙆 Nod",
			desc_self="nods to themselves",
			desc_target="nods at {target}",
			desc_all="nods",
			target=target,
			emoji="🙆",
			gif_query="anime nod",
			nekos_category="nod",
		)

	@commands.command(name="nope", description="Refuse someone")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def nope(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="🙅 Nope",
			desc_self="says nope to themselves",
			desc_target="says nope to {target}",
			desc_all="says nope",
			target=target,
			emoji="🙅",
			gif_query="anime nope",
			nekos_category="nope",
		)

	@commands.command(name="nya", aliases=["nyan"], description="Say nya~")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def nya(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="🐱 Nya",
			desc_self="nyas at themselves",
			desc_target="nyas at {target}",
			desc_all="says nya~",
			target=target,
			emoji="🐱",
			gif_query="anime nya",
			nekos_category="nya",
		)

	@commands.command(name="punch", description="Punch someone (playfully)")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def punch(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="👊 Punch",
			desc_self="punches themselves",
			desc_target="punches {target}",
			desc_all="throws a punch",
			target=target,
			emoji="👊",
			gif_query="anime punch",
			nekos_category="punch",
		)

	@commands.command(name="run", aliases=["runaway"], description="Run away")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def run(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="🏃 Run",
			desc_self="runs away from themselves",
			desc_target="runs away from {target}",
			desc_all="runs away",
			target=target,
			emoji="🏃",
			gif_query="anime run away",
			nekos_category="run",
		)

	@commands.command(name="shake", description="Shake someone")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def shake(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="😵 Shake",
			desc_self="shakes themselves",
			desc_target="shakes {target} by the shoulders",
			desc_all="shakes it off",
			target=target,
			emoji="😵",
			gif_query="anime shake",
			nekos_category="shake",
		)

	@commands.command(name="shocked", aliases=["shock"], description="Be shocked")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def shocked(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="😱 Shocked",
			desc_self="is shocked at themselves",
			desc_target="is shocked by {target}",
			desc_all="is shocked",
			target=target,
			emoji="😱",
			gif_query="anime shocked",
			nekos_category="shocked",
		)

	@commands.command(name="shoot", aliases=["fingergun"], description="Finger-gun someone (playfully)")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def shoot(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="😎 Shoot",
			desc_self="finger-guns themselves",
			desc_target="finger-guns {target}",
			desc_all="finger-guns everyone",
			target=target,
			emoji="😎",
			gif_query="anime finger gun",
			nekos_category="shoot",
		)

	@commands.command(name="sip", description="Sip a drink")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def sip(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="☕ Sip",
			desc_self="sips their drink",
			desc_target="sips a drink at {target}",
			desc_all="sips a drink",
			target=target,
			emoji="☕",
			gif_query="anime sip tea",
			nekos_category="sip",
		)

	@commands.command(name="smug", description="Look smug")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def smug(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="😏 Smug",
			desc_self="is smug about themselves",
			desc_target="smugs at {target}",
			desc_all="is feeling smug",
			target=target,
			emoji="😏",
			gif_query="anime smug",
			nekos_category="smug",
		)

	@commands.command(name="spin", description="Spin around")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def spin(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="💫 Spin",
			desc_self="spins around",
			desc_target="spins around {target}",
			desc_all="spins",
			target=target,
			emoji="💫",
			gif_query="anime spin",
			nekos_category="spin",
		)

	@commands.command(name="teehee", aliases=["giggle"], description="Giggle")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def teehee(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="🤭 Teehee",
			desc_self="giggles to themselves",
			desc_target="giggles at {target}",
			desc_all="giggles",
			target=target,
			emoji="🤭",
			gif_query="anime giggle",
			nekos_category="teehee",
		)

	@commands.command(name="think", description="Think hard")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def think(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="🤔 Think",
			desc_self="thinks about themselves",
			desc_target="thinks about {target}",
			desc_all="is thinking",
			target=target,
			emoji="🤔",
			gif_query="anime think",
			nekos_category="think",
		)

	@commands.command(name="wag", description="Wag your tail")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def wag(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="🐕 Wag",
			desc_self="wags their tail",
			desc_target="wags their tail at {target}",
			desc_all="wags their tail",
			target=target,
			emoji="🐕",
			gif_query="anime wag tail",
			nekos_category="wag",
		)

	@commands.command(name="yawn", description="Yawn")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def yawn(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="🥱 Yawn",
			desc_self="yawns",
			desc_target="yawns at {target}",
			desc_all="yawns",
			target=target,
			emoji="🥱",
			gif_query="anime yawn",
			nekos_category="yawn",
		)

	@commands.command(name="yeet", description="Yeet someone")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def yeet(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="🚀 Yeet",
			desc_self="yeets themselves",
			desc_target="yeets {target}",
			desc_all="yeets something",
			target=target,
			emoji="🚀",
			gif_query="anime yeet",
			nekos_category="yeet",
		)

	# ========== Neko Emotes ==========

	@commands.command(name="neko", aliases=["catgirl", "nekogirl"], description="Show off your cute neko side")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def neko(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="🐱 Neko",
			desc_self="goes full neko mode~",
			desc_target="sends neko vibes to {target}~",
			desc_all="unleashes maximum neko energy~",
			target=target,
			emoji="🐱",
			gif_query="anime neko catgirl",
			nekos_category="neko",
		)

	@commands.command(name="purr", aliases=["purring"], description="Purr happily like a cat")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def purr(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="😺 Purr",
			desc_self="purrs softly to themselves~",
			desc_target="purrs happily against {target}~",
			desc_all="purrs contentedly~",
			target=target,
			emoji="😺",
			gif_query="anime catgirl purr",
			nekos_category="nya",
		)

	@commands.command(name="meow", aliases=["mew"], description="Meow like a kitty")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def meow(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="🐾 Meow",
			desc_self="meows softly to themselves~",
			desc_target="meows adorably at {target}~",
			desc_all="lets out a cute meow~",
			target=target,
			emoji="🐾",
			gif_query="anime catgirl meow",
			nekos_category="nya",
		)

	@commands.command(name="nuzzle", aliases=["rubcheek", "catrub"], description="Nuzzle affectionately like a neko")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def nuzzle(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="😻 Nuzzle",
			desc_self="nuzzles into a cozy blanket~",
			desc_target="nuzzles affectionately against {target}~",
			desc_all="wants to nuzzle someone~",
			target=target,
			emoji="😻",
			gif_query="anime neko nuzzle",
			nekos_category="cuddle",
		)

	@commands.command(name="knead", aliases=["biscuits", "makinbiscuits"], description="Knead paws like a cozy kitty")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def knead(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="🐾 Knead",
			desc_self="kneads their paws making biscuits~",
			desc_target="kneads their paws happily on {target}~",
			desc_all="starts making biscuits with their paws~",
			target=target,
			emoji="🐾",
			gif_query="anime cat knead paws",
			nekos_category="nya",
		)

	@commands.command(name="hiss", aliases=["cathiss"], description="Hiss like an annoyed kitty")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def hiss(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="😾 Hiss",
			desc_self="hisses at their own reflection!",
			desc_target="hisses fiercely at {target}!",
			desc_all="lets out an angry kitty hiss!",
			target=target,
			emoji="😾",
			gif_query="anime catgirl hiss",
			nekos_category="angry",
		)

	@commands.command(name="scratch", aliases=["claw", "catclaw"], description="Playfully scratch someone with kitty claws")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def scratch(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="🙀 Scratch",
			desc_self="scratches behind their own ears",
			desc_target="playfully swipes at {target} with kitty claws!",
			desc_all="sharpens their kitty claws!",
			target=target,
			emoji="🙀",
			gif_query="anime catgirl scratch",
			nekos_category="slap",
		)

	@commands.command(name="pounce", aliases=["catpounce"], description="Pounce on someone like a playful neko")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def pounce(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="🐱 Pounce",
			desc_self="pounces on their own tail!",
			desc_target="pounces playfully onto {target}!",
			desc_all="leaps into a playful pounce!",
			target=target,
			emoji="🐱",
			gif_query="anime catgirl pounce",
			nekos_category="hug",
		)

	@commands.command(name="catnap", aliases=["nekonap", "curled"], description="Curl up for a cozy catnap")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def catnap(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="💤 Catnap",
			desc_self="curls up in a sunbeam for a cozy catnap~",
			desc_target="curls up next to {target} for a cozy catnap~",
			desc_all="curls up into a ball for a catnap~",
			target=target,
			emoji="💤",
			gif_query="anime catgirl sleep",
			nekos_category="sleep",
		)

	@commands.command(name="earwiggle", aliases=["nekoears", "catears"], description="Wiggle your cat ears")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def earwiggle(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="🐱 Earwiggle",
			desc_self="wiggles their cat ears happily~",
			desc_target="wiggles their cat ears at {target}~",
			desc_all="wiggles their fluffy cat ears~",
			target=target,
			emoji="🐱",
			gif_query="anime neko ears wiggle",
			nekos_category="nya",
		)

	# ========== Wolf Emotes ==========

	@commands.command(name="wolf", aliases=["okami", "wolfgirl", "wolfboy"], description="Show off your inner wolf")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def wolf(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="🐺 Wolf",
			desc_self="lets their inner wolf shine!",
			desc_target="shows off their wolf side to {target}!",
			desc_all="unleashes their inner wolf!",
			target=target,
			emoji="🐺",
			gif_query="anime wolf ears",
			nekos_category="wag",
		)

	@commands.command(name="howl", aliases=["awoo", "wolfhowl"], description="Let out a wolf howl")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def howl(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="🌙 Howl",
			desc_self="howls at the moon! Awooo~",
			desc_target="howls at the moon with {target}! Awooo~",
			desc_all="lets out a mighty wolf howl! Awooo~",
			target=target,
			emoji="🌙",
			gif_query="anime wolf howl awoo",
			nekos_category="wag",
		)

	@commands.command(name="growl", aliases=["wolfgrowl", "snarl"], description="Growl like a fierce wolf")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def growl(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="🐺 Growl",
			desc_self="lets out a low warning growl",
			desc_target="growls fiercely at {target}!",
			desc_all="lets out a fierce wolf growl!",
			target=target,
			emoji="🐺",
			gif_query="anime wolf growl",
			nekos_category="angry",
		)

	@commands.command(name="packhug", aliases=["wolfhug", "packcuddle"], description="Pull someone into a warm wolf-pack hug")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def packhug(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="🐺 Packhug",
			desc_self="wraps their own fluffy tail around themselves",
			desc_target="pulls {target} into a warm wolf-pack hug!",
			desc_all="opens their arms for a big wolf-pack hug!",
			target=target,
			emoji="🐺",
			gif_query="anime wolf hug",
			nekos_category="hug",
		)

	@commands.command(name="tailwag", aliases=["wolfwag", "wagtail"], description="Wag your fluffy wolf tail excitedly")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def tailwag(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="🐺 Tailwag",
			desc_self="wags their fluffy wolf tail happily!",
			desc_target="wags their fluffy wolf tail excitedly at {target}!",
			desc_all="wags their fluffy wolf tail at full speed!",
			target=target,
			emoji="🐺",
			gif_query="anime wolf tail wag",
			nekos_category="wag",
		)

	@commands.command(name="earperk", aliases=["wolfears", "perkup"], description="Perk up your wolf ears")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def earperk(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="🐺 Earperk",
			desc_self="perks up their wolf ears alertly!",
			desc_target="perks up their wolf ears at {target}!",
			desc_all="perks up their wolf ears, listening closely!",
			target=target,
			emoji="🐺",
			gif_query="anime wolf ears perk",
			nekos_category="wag",
		)

	@commands.command(name="sniff", aliases=["wolfsniff"], description="Sniff curiously like a wolf")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def sniff(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="🐺 Sniff",
			desc_self="sniffs the air curiously",
			desc_target="sniffs {target} curiously like a wolf!",
			desc_all="sniffs around for snacks and adventure!",
			target=target,
			emoji="🐺",
			gif_query="anime wolf sniff",
			nekos_category="poke",
		)

	@commands.command(name="chomp", aliases=["wolfbite", "fangs"], description="Playfully chomp someone with wolf fangs")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def chomp(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="🦷 Chomp",
			desc_self="chomps on a snack!",
			desc_target="playfully chomps on {target} with wolf fangs!",
			desc_all="snaps their wolf fangs playfully!",
			target=target,
			emoji="🦷",
			gif_query="anime wolf bite",
			nekos_category="bite",
		)

	@commands.command(name="prowl", aliases=["stalk", "wolfprowl"], description="Prowl through the shadows like a wolf")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def prowl(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="🌑 Prowl",
			desc_self="prowls quietly through the shadows",
			desc_target="prowls silently around {target} like a wolf...",
			desc_all="prowls through the night like a lone wolf...",
			target=target,
			emoji="🌑",
			gif_query="anime wolf prowl",
			nekos_category="lurk",
		)

	@commands.command(name="fluff", aliases=["flufftail", "brush"], description="Fluff up your wolf tail (or fluff someone's tail)")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def fluff(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="✨ Fluff",
			desc_self="fluffs up their big bushy wolf tail!",
			desc_target="gently fluffs up {target}'s tail and ears!",
			desc_all="shows off maximum wolf fluffiness!",
			target=target,
			emoji="✨",
			gif_query="anime fluffy wolf tail",
			nekos_category="pat",
		)

	def _resolve_extra_emote(self, name: str) -> "Optional[commands.Command]":
		cmd = self.bot.get_command(name.strip().lower().lstrip("!"))
		if cmd is not None and cmd.cog is self and cmd.name in EXTRA_EMOTE_NAMES:
			return cmd
		return None

	@commands.slash_command(
		name="emote",
		description="Send an emotion or action GIF (yawn, smug, punch, nya, ...)",
		install_types=disnake.ApplicationInstallTypes.all(),
		contexts=disnake.InteractionContextTypes(guild=True, bot_dm=True, private_channel=True),
	)
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def emote_slash(
		self,
		inter: disnake.ApplicationCommandInteraction,
		action: str = commands.Param(description="Which emotion or action", autocomplete=True),
		target: Optional[disnake.User] = commands.Param(default=None, description="Who to send it to (optional)"),
	):
		cmd = self._resolve_extra_emote(action)
		if cmd is None:
			return await inter.response.send_message("❌ I don't know that emote - pick one from the list.", ephemeral=True)
		await inter.response.defer()
		await cmd.callback(self, _SlashActionCtx(inter, inter.user), target)

	@emote_slash.autocomplete("action")
	async def emote_action_autocomplete(self, inter: disnake.ApplicationCommandInteraction, string: str):
		query = string.strip().lower()
		names = sorted(EXTRA_EMOTE_NAMES)
		matches = [n for n in names if n.startswith(query)] + [n for n in names if query in n and not n.startswith(query)]
		return matches[:25]

	@commands.command(name="emote", aliases=["emotes"], description="List the extra emotes you can use with /emote")
	async def emote_prefix(self, ctx: commands.Context):
		# Also stops the slash->prefix bridge from auto-creating a !emote that
		# would run the slash handler with a fake interaction.
		names = ", ".join(f"`{n}`" for n in sorted(EXTRA_EMOTE_NAMES))
		await ctx.send(
			f"💞 Use `/emote` (works in DMs too), or just `!name [@user]`:\n{names}")

	# ========== /nsfw - 18+ actions in DMs ==========
	# Discord caps a bot at 100 global slash commands, so the ~70 NSFW actions
	# share one /nsfw command with an action picker instead of one each. It only
	# exists in DMs (never servers) and reuses the prefix commands' bodies.

	def _nsfw_commands(self) -> "dict[str, commands.Command]":
		return {c.name: c for c in self.get_commands() if (c.description or "").startswith("[NSFW]")}

	def _resolve_nsfw_command(self, name: str) -> "Optional[commands.Command]":
		cmd = self.bot.get_command(name.strip().lower().lstrip("!"))
		if cmd is not None and cmd.cog is self and (cmd.description or "").startswith("[NSFW]"):
			return cmd
		return None

	@commands.slash_command(
		name="nsfw",
		description="Send an 18+ interaction in a DM (everyone involved must verify their age)",
		install_types=disnake.ApplicationInstallTypes.all(),
		contexts=disnake.InteractionContextTypes(bot_dm=True, private_channel=True),
	)
	@commands.cooldown(1, 8, commands.BucketType.user)
	async def nsfw_slash(
		self,
		inter: disnake.ApplicationCommandInteraction,
		action: str = commands.Param(description="What to do", autocomplete=True),
		target: Optional[disnake.User] = commands.Param(default=None, description="The other person in this DM"),
	):
		await self._nsfw_slash_flow(inter, action, target)

	@commands.slash_command(
		name="strip",
		description="Strip for someone (18+, DMs only - they must verify their age)",
		install_types=disnake.ApplicationInstallTypes.all(),
		contexts=disnake.InteractionContextTypes(bot_dm=True, private_channel=True),
	)
	@commands.cooldown(1, 8, commands.BucketType.user)
	async def strip_slash(
		self,
		inter: disnake.ApplicationCommandInteraction,
		target: Optional[disnake.User] = commands.Param(default=None, description="The other person in this DM"),
	):
		await self._nsfw_slash_flow(inter, "strip", target)

	async def _nsfw_slash_flow(self, inter: disnake.ApplicationCommandInteraction, action: str, target: "Optional[disnake.User]"):
		"""Shared by /nsfw and the per-action slash commands like /strip, so they
		all follow the same DM-only, age-check and consent rules."""
		# Servers are never allowed, whatever the command's registered contexts say.
		if inter.guild_id is not None or inter.context.guild:
			return await inter.response.send_message(
				"🔞 This only works in DMs. In a server, use the `!` commands in an age-restricted channel.", ephemeral=True)

		if not age_verify.is_verified(inter.user.id):
			embed, view = age_verify.build_prompt(inter.user.id)
			return await inter.response.send_message(
				embed=embed, view=view if view is not None else disnake.utils.MISSING, ephemeral=True)

		cmd = self._resolve_nsfw_command(action)
		if cmd is None:
			return await inter.response.send_message("❌ I don't know that action - pick one from the list.", ephemeral=True)

		# DM with the bot itself: nobody else is in the chat, so just run it.
		if inter.context.bot_dm:
			await inter.response.defer()
			return await cmd.callback(self, _SlashActionCtx(inter, inter.user), None)

		# DM with another person. Group DMs are refused (can't verify everyone in
		# them); an unknown channel type fails closed too.
		if getattr(inter.channel, "type", None) != disnake.ChannelType.private:
			return await inter.response.send_message("🔞 This only works in a 1-on-1 DM, not group chats.", ephemeral=True)
		if target is None or target.bot or target.id == inter.user.id:
			return await inter.response.send_message("Pick the other person in this DM as the `target`.", ephemeral=True)
		if not age_verify.is_verified(target.id):
			# Same message whether they never verified or were denied.
			return await inter.response.send_message(
				f"🔞 {target.mention} hasn't verified their age, so this can't be sent. "
				"They can do it with `/verifyage`.",
				ephemeral=True, allowed_mentions=disnake.AllowedMentions.none())

		view = NSFWConsentView(self, command=cmd, author=inter.user, target=target)
		await inter.response.send_message(
			f"🔞 {inter.user.mention} sent {target.mention} an 18+ interaction request. "
			f"Nothing is shown until {target.mention} accepts.",
			view=view, allowed_mentions=disnake.AllowedMentions.none())
		view.message = await inter.original_response()

	@nsfw_slash.autocomplete("action")
	async def nsfw_action_autocomplete(self, inter: disnake.ApplicationCommandInteraction, string: str):
		query = string.strip().lower()
		names = sorted(self._nsfw_commands())
		matches = [n for n in names if n.startswith(query)] + [n for n in names if query in n and not n.startswith(query)]
		return matches[:25]

	@commands.command(name="nsfw", hidden=True, description="Use /nsfw in a DM")
	async def nsfw_prefix(self, ctx: commands.Context):
		# Also stops the slash->prefix bridge from auto-creating a !nsfw that
		# would run the slash handler with a fake interaction.
		await ctx.send(
			"🔞 `/nsfw` is a slash command for DMs. In a server, use the individual commands "
			"(like `!blowjob`) in an age-restricted channel.",
			delete_after=15)


def setup(bot: commands.Bot):
	bot.add_cog(Emotes(bot))
