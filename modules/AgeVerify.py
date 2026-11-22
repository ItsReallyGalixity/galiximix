"""
AgeVerify Cog – our own 18+ gate for NSFW commands used in DMs with the bot.

Commands:
- /verifyage, !verifyage : Start age verification (the slash version is private to you)
- !unverifyage           : Withdraw your own verification
- !agereset <user_id>    : (bot owners) Clear someone's record, including a lock

The check itself lives in utils/age_verify.py; Emotes calls into it. Only the
result is stored (never the date of birth) - see that file for details.
"""

import disnake
from disnake.ext import commands

from utils import age_verify
from utils.permissions import is_bot_owner_id


class AgeVerify(commands.Cog):
	"""Age verification for 18+ commands in DMs."""

	def __init__(self, bot: commands.Bot):
		self.bot = bot

	def _prompt_kwargs(self, user_id: int) -> dict:
		"""kwargs for send(): the verify prompt, or an "already verified" note."""
		if age_verify.get_status(user_id) == "verified":
			return {"content": "✅ You're already verified. Use `!unverifyage` if you want to remove it."}
		embed, view = age_verify.build_prompt(user_id)
		# disnake's send path wants the MISSING sentinel, not None, for "no view".
		return {"embed": embed, "view": view if view is not None else disnake.utils.MISSING}

	@commands.slash_command(
		name="verifyage",
		description="Verify you're 18+ to use age-restricted commands in DMs",
		install_types=disnake.ApplicationInstallTypes.all(),
		contexts=disnake.InteractionContextTypes(guild=True, bot_dm=True, private_channel=True),
	)
	async def verifyage_slash(self, inter: disnake.ApplicationCommandInteraction):
		# Ephemeral, so nobody else sees it - even when used in a server.
		await inter.response.send_message(ephemeral=True, **self._prompt_kwargs(inter.user.id))

	@commands.command(name="verifyage", aliases=["ageverify"], description="Verify you're 18+ to use age-restricted commands in DMs")
	@commands.cooldown(1, 5, commands.BucketType.user)
	async def verifyage(self, ctx: commands.Context):
		if not isinstance(ctx.channel, disnake.DMChannel):
			return await ctx.send(
				"🔒 For privacy, run `!verifyage` in a DM with me, or use the `/verifyage` slash command "
				"(only you can see it).",
				delete_after=15,
			)
		await ctx.send(**self._prompt_kwargs(ctx.author.id))

	@commands.command(name="unverifyage", description="Remove your own age verification")
	@commands.cooldown(1, 5, commands.BucketType.user)
	async def unverifyage(self, ctx: commands.Context):
		if age_verify.revoke_verified(ctx.author.id):
			await ctx.send("🗑️ Your age verification was removed. 18+ commands in DMs are locked again until you verify.")
		else:
			await ctx.send("You don't have an age verification to remove.")

	@commands.command(name="agereset", hidden=True, description="(Bot owners) Clear a user's age-verification record")
	async def agereset(self, ctx: commands.Context, user_id: int):
		if not is_bot_owner_id(ctx.author.id):
			return await ctx.send("❌ This command is restricted to the bot owners.")
		if age_verify.clear(user_id):
			await ctx.send(f"✅ Cleared the age-verification record for `{user_id}`.")
		else:
			await ctx.send(f"`{user_id}` has no age-verification record.")


def setup(bot: commands.Bot):
	bot.add_cog(AgeVerify(bot))
	print("[OK] AgeVerify cog loaded - 18+ gate for DMs ready")
