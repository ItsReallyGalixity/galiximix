"""
CommandAudit Cog – asks Discord what slash commands it actually has registered
for this app (install types + contexts), so "the command doesn't show up in my
DMs" can be diagnosed from the bot's own view instead of guessing.

- Logs a summary to the bot log ~30s after startup (once the command sync has run)
- !checkcommands : (bot owners) post the same summary in chat
"""

import asyncio

from disnake.ext import commands

from utils.permissions import is_bot_owner_id

# Commands worth listing individually: the user-install ones people care about.
WATCH = ("kiss", "hug", "pat", "emote", "nsfw", "strip", "verifyage")


class CommandAudit(commands.Cog):
	"""Diagnostic: what Discord has registered for our slash commands."""

	def __init__(self, bot: commands.Bot):
		self.bot = bot
		self._ran = False

	async def _summary(self) -> str:
		cmds = await self.bot.fetch_global_commands()
		def user_ok(c):
			it = getattr(c, "install_types", None)
			return bool(it and it.user)
		def dm_ok(c):
			cx = getattr(c, "contexts", None)
			return bool(cx and cx.private_channel)
		lines = [
			f"[CommandAudit] Discord has {len(cmds)} global commands registered "
			f"({sum(user_ok(c) for c in cmds)} user-installable, {sum(dm_ok(c) for c in cmds)} usable in DMs with other people)"
		]
		by_name = {c.name: c for c in cmds}
		for name in WATCH:
			c = by_name.get(name)
			if c is None:
				lines.append(f"[CommandAudit]   /{name}: NOT REGISTERED on Discord")
				continue
			it, cx = getattr(c, "install_types", None), getattr(c, "contexts", None)
			lines.append(
				f"[CommandAudit]   /{name}: install_types={'guild' if it and it.guild else ''}{'+user' if it and it.user else ''}"
				f" | contexts={'guild ' if cx and cx.guild else ''}{'bot_dm ' if cx and cx.bot_dm else ''}{'private_channel' if cx and cx.private_channel else ''}"
			)
		return "\n".join(lines)

	@commands.Cog.listener()
	async def on_ready(self):
		if self._ran:
			return
		self._ran = True
		await asyncio.sleep(30)  # let the startup command sync finish first
		try:
			print(await self._summary(), flush=True)
		except Exception as e:
			print(f"[CommandAudit] Could not fetch commands from Discord: {e}", flush=True)

	@commands.command(name="checkcommands", hidden=True, description="(Bot owners) Show what slash commands Discord has registered")
	async def checkcommands(self, ctx: commands.Context):
		if not is_bot_owner_id(ctx.author.id):
			return await ctx.send("❌ This command is restricted to the bot owners.")
		try:
			await ctx.send(f"```\n{await self._summary()}\n```")
		except Exception as e:
			await ctx.send(f"❌ Could not fetch commands from Discord: {e}")


def setup(bot: commands.Bot):
	bot.add_cog(CommandAudit(bot))
	print("[OK] CommandAudit cog loaded")
