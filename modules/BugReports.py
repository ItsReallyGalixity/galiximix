
import disnake
from disnake.ext import commands
import json
import os

BUGREPORTS_CONFIG_PATH = os.path.join(os.path.dirname(__file__), "BugReportsConfig.json")

def load_config():
    if not os.path.exists(BUGREPORTS_CONFIG_PATH):
        return {"guilds": {}}
    with open(BUGREPORTS_CONFIG_PATH, "r", encoding="utf-8") as f:
        return json.load(f)

def save_config(config):
    with open(BUGREPORTS_CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(config, f, indent=2)


BUGREPORT_GUILD_ID = 1483201651555696750
BUGREPORT_CHANNEL_ID = 1483766557162344488

class BugReports(commands.Cog):
    """
    Bug Reports cog: Users can report bugs/errors via command. All reports are sent to a fixed staff channel.
    """
    def __init__(self, bot):
        self.bot = bot
        self.config = load_config()

    @commands.slash_command(name="bugreport", description="Report a bug or error.")
    async def bugreport(self, ctx, *, description:
        str):
        # Always route reports to the fixed staff guild/channel.
        target_guild = self.bot.get_guild(BUGREPORT_GUILD_ID)
        if not target_guild:
            await ctx.send("Bug report server is not available. Please contact the staff.")
            return

        channel = target_guild.get_channel(BUGREPORT_CHANNEL_ID)

        # Fallback to API fetch in case channel is not cached.
        if channel is None:
            try:
                fetched = await self.bot.fetch_channel(BUGREPORT_CHANNEL_ID)
                if getattr(fetched, "guild", None) and fetched.guild.id == BUGREPORT_GUILD_ID:
                    channel = fetched
            except Exception:
                channel = None

        if not channel:
            await ctx.send("Bug report channel is not available. Please contact the staff.")
            return

        embed = disnake.Embed(title="New Bug Report", description=description, color=disnake.Color.red())
        embed.set_author(name=str(ctx.author), icon_url=ctx.author.display_avatar.url)

        if ctx.guild:
            embed.add_field(name="Reported From", value=f"{ctx.guild.name} ({ctx.guild.id})", inline=False)

        await channel.send(embed=embed)
        await ctx.send("Your bug report has been submitted. Thank you!")

def setup(bot):
    bot.add_cog(BugReports(bot))

