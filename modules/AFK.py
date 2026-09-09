import disnake
from disnake.ext import commands
from datetime import datetime

class AFK(commands.Cog):
    """AFK system: users can set themselves as AFK and notify others when mentioned."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.afk_users = {}  # {guild_id: {user_id: (reason, timestamp)}}

    @commands.slash_command(
        name="afk",
        description="Set yourself as AFK with an optional reason."
    )
    async def afk(self, ctx, *, reason:
        str = "AFK"):
        """Set your AFK status."""
        guild_id = ctx.guild.id if ctx.guild else None
        if guild_id is None:
            await ctx.send("AFK can only be set in a server.", ephemeral=True)
            return
        if guild_id not in self.afk_users:
            self.afk_users[guild_id] = {}
        self.afk_users[guild_id][ctx.author.id] = (reason, datetime.utcnow())
        await ctx.send(f"{ctx.author.mention} is now AFK: {reason}", ephemeral=True)

    @commands.Cog.listener()
    async def on_message(self, message:
        disnake.Message):
        if message.author.bot or not message.guild:
            return
        guild_id = message.guild.id
        # Remove AFK if user sends a message
        if guild_id in self.afk_users and message.author.id in self.afk_users[guild_id]:
            del self.afk_users[guild_id][message.author.id]
            try:
                await message.channel.send(f"{message.author.mention} is no longer AFK.", delete_after=10)
            except Exception:
                pass
        # If any AFK user is mentioned, delete message and notify only
        afk_mentioned = [user for user in message.mentions if guild_id in self.afk_users and user.id in self.afk_users[guild_id]]
        if afk_mentioned:
            try:
                await message.delete()
            except Exception:
                pass
            # Notify the sender about AFK status for each AFK user
            for user in afk_mentioned:
                reason, since = self.afk_users[guild_id][user.id]
                delta = datetime.utcnow() - since
                mins = int(delta.total_seconds() // 60)
                await message.channel.send(
                    f"{user.display_name} is AFK: {reason} (for {mins} min{'s' if mins != 1 else ''})",
                    delete_after=10
                )
            # DM AFK users as before
            for user in afk_mentioned:
                try:
                    await user.send(
                        f"While you were AFK, {message.author.display_name} ({message.author}) tried to talk to you in #{message.channel} in {message.guild.name}:\n"
                        f"Message: {message.content}"
                    )
                except Exception:
                    pass
            return
        # No action needed for non-AFK mentions

def setup(bot: commands.Bot):
    bot.add_cog(AFK(bot))
    print("[OK] AFK cog loaded - Users can set AFK status")

