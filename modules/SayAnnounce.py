import disnake
from disnake.ext import commands


class SayAnnounce(commands.Cog):
    """
    Provides say and announcement commands for staff.
    """

    def __init__(self, bot):
        self.bot = bot

    @commands.command(name="say", help="Make the bot say something in this channel.")
    @commands.has_permissions(manage_messages=True)
    async def say(self, ctx, *, message: str):
        await ctx.send(message, allowed_mentions=disnake.AllowedMentions.none())
        try:
            await ctx.message.delete()
        except Exception:
            pass

    @commands.command(
        name="announcement",
        aliases=["announce"],
        help="Send an announcement embed to this channel.",
    )
    @commands.has_permissions(manage_messages=True)
    async def announcement(self, ctx, *, args: str):
        parts = args.split("|", 1)
        if len(parts) != 2:
            await ctx.send("Usage: !announcement <title> | <message>")
            return

        title = parts[0].strip()
        message = parts[1].strip()
        embed = disnake.Embed(
            title=title,
            description=message,
            color=disnake.Color.gold(),
        )
        embed.set_footer(text=f"Announcement by {ctx.author.display_name}")
        await ctx.send(embed=embed, allowed_mentions=disnake.AllowedMentions.none())
        try:
            await ctx.message.delete()
        except Exception:
            pass


def setup(bot):
    bot.add_cog(SayAnnounce(bot))
