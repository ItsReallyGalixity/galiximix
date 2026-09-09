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

from typing import Optional
import os
import random

import disnake
from disnake.ext import commands
import aiohttp


class Emotes(commands.Cog):
	def __init__(self, bot: commands.Bot):
		self.bot = bot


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

	async def _send_action(self, ctx, *, title:
	    str, desc_self: str, desc_target: str, desc_all: str, target: Optional[disnake.Member], emoji: str, gif_query: str):
		author = ctx.author
		if target is not None:
			if target.id == author.id:
				description = f"{author.mention} {desc_self} {emoji}"
			else:
				description = f"{author.mention} {desc_target.format(target=target.mention)} {emoji}"
		else:
			description = f"{author.mention} {desc_all} {emoji}"

		embed = disnake.Embed(color=disnake.Color.blurple(), title=title, description=description)
		
		# Fetch GIF for the action
		gif_url = await self._get_gif_url(gif_query)
		if gif_url:
			embed.set_image(url=gif_url)
		
		await ctx.send(embed=embed, allowed_mentions=disnake.AllowedMentions.none())

	async def _get_gif_url(self, query:
	    str) -> Optional[str]:
		"""Fetch a GIF URL from Tenor API for the given query.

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
		)

	@commands.command(name="kiss", description="Kiss someone (or send kisses)")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def kiss(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="💋 Kiss",
			desc_self="blows a kiss",
			desc_target="kisses {target}",
			desc_all="sends kisses",
			target=target,
			emoji="💋",
			gif_query="anime kiss",
		)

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
		)

	@commands.command(name="blush", description="Blush or make someone blush")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def blush(self, ctx, target:
	    Optional[disnake.Member] = None):
		# Try to fetch an anime blush GIF
		gif_url = await self._get_gif_url("anime blush")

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
			embed.set_image(url=gif_url)
		else:
			embed.set_footer(text="Tip: Set TENOR_API_KEY for reliable GIFs")

		await ctx.send(embed=embed, allowed_mentions=disnake.AllowedMentions.none())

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
		)

	@commands.command(name="cry", description="Cry")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def cry(self, ctx, target:
	    Optional[disnake.Member] = None):
		await self._send_action(
			ctx,
			title="😢 Cry",
			desc_self="cries",
			desc_target="cries at {target}",
			desc_all="cries",
			target=target,
			emoji="😢",
			gif_query="anime cry",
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
		gif_url = await self._get_gif_url("anime cheer")
		if gif_url:
			embed.set_image(url=gif_url)
		await ctx.send(embed=embed, allowed_mentions=disnake.AllowedMentions.none())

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
		gif_url = await self._get_gif_url("anime congratulations")
		if gif_url:
			embed.set_image(url=gif_url)
		await ctx.send(embed=embed, allowed_mentions=disnake.AllowedMentions.none())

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
		)

	@commands.command(name="shrug", description="Shrug (I don't know)")
	@commands.cooldown(1, 4, commands.BucketType.user)
	async def shrug(self, ctx):
		author = ctx.author
		desc = f"{author.mention} shrugs ¯\\_(ツ)_/¯"
		embed = disnake.Embed(color=disnake.Color.light_grey(), title="🤷 Shrug", description=desc)
		await ctx.send(embed=embed, allowed_mentions=disnake.AllowedMentions.none())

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
		gif = await self._get_gif_url("flip off")
		if gif:
			embed.set_image(url=gif)
		await ctx.send(embed=embed, allowed_mentions=disnake.AllowedMentions.none())

	@commands.command(name="tableflip", aliases=["flip"], description="Flip a table (fun)")
	@commands.cooldown(1, 6, commands.BucketType.user)
	async def tableflip(self, ctx):
		# Classic table flip emoticon
		embed = disnake.Embed(color=disnake.Color.red(), title="(╯°□°)╯︵ ┻━┻", description=f"{ctx.author.mention} flips the table!")
		gif = await self._get_gif_url("table flip")
		if gif:
			embed.set_image(url=gif)
		await ctx.send(embed=embed, allowed_mentions=disnake.AllowedMentions.none())

	@commands.command(name="unflip", aliases=["fix"], description="Put the table back down")
	@commands.cooldown(1, 6, commands.BucketType.user)
	async def unflip(self, ctx):
		embed = disnake.Embed(color=disnake.Color.green(), title="┬─┬ ノ( ゜-゜ノ)", description=f"{ctx.author.mention} calmly puts the table back")
		gif = await self._get_gif_url("table put back")
		if gif:
			embed.set_image(url=gif)
		await ctx.send(embed=embed, allowed_mentions=disnake.AllowedMentions.none())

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
		gif = await self._get_gif_url("anime salute")
		if gif:
			embed.set_image(url=gif)
		await ctx.send(embed=embed, allowed_mentions=disnake.AllowedMentions.none())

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
		gif = await self._get_gif_url("anime peace sign")
		if gif:
			embed.set_image(url=gif)
		await ctx.send(embed=embed, allowed_mentions=disnake.AllowedMentions.none())

	# ========== NSFW Commands (Age-Restricted) ==========
	# These commands only work in NSFW/age-restricted channels

	async def _check_nsfw(self, ctx) -> bool:
		"""Check if command is used in an NSFW channel."""
		if isinstance(ctx.channel, disnake.DMChannel):
			return True  # Allow in DMs
		if not ctx.channel.is_nsfw():
			embed = disnake.Embed(
				color=disnake.Color.red(),
				title="🔞 Age Restricted",
				description="This command can only be used in age-restricted (NSFW) channels.\n\nServer admins can mark a channel as age-restricted in channel settings."
			)
			await ctx.send(embed=embed, delete_after=10)
			return False
		return True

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


def setup(bot: commands.Bot):
	bot.add_cog(Emotes(bot))
