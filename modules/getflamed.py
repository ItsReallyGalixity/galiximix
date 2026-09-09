"""
GetFlamed Cog – Fun command to roast or flame users.
"""

from disnake.ext import commands
import disnake
import random
import aiohttp

class GetFlamed(commands.Cog):

    async def _get_random_roast(self) -> str:
        # Try to fetch a roast from an external API, fallback to a static roast if it fails
        url = "https://evilinsult.com/generate_insult.php?lang=en&type=text"
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(url) as resp:
                    if resp.status == 200:
                        return await resp.text()
        except Exception:
            pass
        # Fallback roast
        return "You're as sharp as a marble."

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @commands.command(name="roastme", description="Get roasted with a random flame.")
    async def roastme(self, ctx):
        flame = await self._get_random_roast()
        await ctx.send(f"{ctx.author.mention}, {flame}")

    @commands.command(name="getflamed", description="Roast a user with a random flame.")
    async def getflamed(self, ctx, *, member:
        disnake.Member = None):
        if member is None:
            member = ctx.author
        flame = await self._get_random_roast()
        await ctx.send(f"{member.mention}, {flame}")

def setup(bot: commands.Bot) -> None:
    bot.add_cog(GetFlamed(bot))

