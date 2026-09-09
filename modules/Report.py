import disnake
from disnake.ext import commands

class Report(commands.Cog):
    """
    Report system: Allows users to report other users to staff. Reports are sent to a configured channel as an embed.
    """
    def __init__(self, bot):
        self.bot = bot
        self.report_channel_ids = {}  # {guild_id: channel_id}

    @commands.slash_command(name="setreportchannel", description="Set the channel where user reports are sent.")
    @commands.has_permissions(administrator=True)
    async def setreportchannel(self, ctx, channel:
        disnake.TextChannel):
        self.report_channel_ids[ctx.guild.id] = channel.id
        await ctx.send(f"Report channel set to {channel.mention}.")

    @commands.slash_command(name="report", description="Report a user to the staff.")
    async def report(self, ctx, user:
        disnake.User, *, reason: str):
        channel_id = self.report_channel_ids.get(ctx.guild.id)
        if not channel_id:
            await ctx.send("No report channel configured for this server.", ephemeral=True)
            return
        channel = ctx.guild.get_channel(channel_id)
        if not channel:
            await ctx.send("Report channel not found. Please ask an admin to set it again.", ephemeral=True)
            return
        embed = disnake.Embed(
            title="User Report",
            description=f"**Reporter:** {ctx.author.mention}\n**Reported User:** {user.mention}\n**Reason:** {reason}",
            color=disnake.Color.red()
        )
        embed.set_footer(text=f"User ID: {user.id} | Reported by {ctx.author.id}")
        await channel.send(embed=embed)
        await ctx.send("✅ Your report has been submitted to the staff.", ephemeral=True)

def setup(bot):
    bot.add_cog(Report(bot))

