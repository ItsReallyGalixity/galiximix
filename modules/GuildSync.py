"""
GuildSync — writes the bot's live guild list to Global/bot_guilds.json
so the dashboard always knows which servers the bot is actually in.
"""

import json
import os
from pathlib import Path
from disnake.ext import commands

GUILD_FILE = Path("Global/bot_guilds.json")


def _write(bot):
    GUILD_FILE.parent.mkdir(parents=True, exist_ok=True)
    data = {str(g.id): g.name for g in bot.guilds}
    with open(GUILD_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


class GuildSync(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @commands.Cog.listener()
    async def on_ready(self):
        _write(self.bot)

    @commands.Cog.listener()
    async def on_guild_join(self, guild):
        _write(self.bot)

    @commands.Cog.listener()
    async def on_guild_remove(self, guild):
        _write(self.bot)


def setup(bot):
    bot.add_cog(GuildSync(bot))
