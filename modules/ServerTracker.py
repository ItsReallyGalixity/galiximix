

import disnake
from disnake.ext import commands, tasks
from disnake import ui
import json
import os
from utils.permissions import is_bot_owner

CONFIG_PATH = os.path.join(os.path.dirname(__file__), "ServerTrackerConfig.json")

def load_config():
    if not os.path.exists(CONFIG_PATH):
        return {"guilds": {}}
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        return json.load(f)

def save_config(config):
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(config, f, indent=2)

class ServerTracker(commands.Cog):

    @commands.slash_command(name="unsetuptrackers", description="Remove all stat channels created by ServerTracker for this server.")
    async def unsetuptrackers(self, ctx):
        # Only allow the server owner to use this command
        if ctx.author.id != ctx.guild.owner_id and not is_bot_owner(ctx.author):
            await ctx.send(embed=disnake.Embed(description="❌ Only the server owner can use this command.", color=disnake.Color.red()), ephemeral=True)
            return
        """Remove all stat channels created by ServerTracker for this server."""
        cfg = self.get_guild_config(ctx.guild.id)
        stats = cfg["stats"]
        removed = []
        failed = []
        for stat, stat_cfg in stats.items():
            channel_id = stat_cfg["channel_id"]
            if channel_id:
                channel = ctx.guild.get_channel(channel_id)
                if channel:
                    try:
                        await channel.delete(reason="ServerTracker unsetup")
                        removed.append(f"{stat.capitalize()}: {channel.name}")
                    except Exception as e:
                        failed.append(f"{stat.capitalize()}: {e}")
                stat_cfg["channel_id"] = None
        save_config(self.config)
        await self.update_channels()
        embed = disnake.Embed(title="ServerTracker Unsetup Complete", color=disnake.Color.red())
        if removed:
            embed.add_field(name="Removed Channels", value="\n".join(removed), inline=False)
        if failed:
            embed.add_field(name="Failed", value="\n".join(failed), inline=False)
        if not removed and not failed:
            embed.description = "No stat channels to remove."
        await ctx.send(embed=embed, ephemeral=True)

    @commands.slash_command(name="setuptrackers", description="Interactive setup: create all stat channels for your server. Optionally specify a category.")
    async def setuptrackers(self, ctx, category:
        disnake.CategoryChannel = None):
        # Only allow the server owner to use this command
        if ctx.author.id != ctx.guild.owner_id and not is_bot_owner(ctx.author):
            await ctx.send(embed=disnake.Embed(description="❌ Only the server owner can use this command.", color=disnake.Color.red()), ephemeral=True)
            return
        """Interactive setup: create all stat channels for your server. Optionally specify a category."""
        cfg = self.get_guild_config(ctx.guild.id)
        stats = cfg["stats"]
        created = []
        failed = []
        overwrites = {ctx.guild.default_role: disnake.PermissionOverwrite(connect=False)}
        for stat, stat_cfg in stats.items():
            if stat_cfg["channel_id"]:
                ch = ctx.guild.get_channel(stat_cfg["channel_id"])
                if ch:
                    continue  # Already exists
            fmt = stat_cfg["format"]
            try:
                channel = await ctx.guild.create_voice_channel(
                    fmt.format(**self._gather_stats(ctx.guild)),
                    overwrites=overwrites,
                    category=category,
                    reason="ServerTracker setup"
                )
                stat_cfg["channel_id"] = channel.id
                created.append(f"{stat.capitalize()}: {channel.mention}")
            except Exception as e:
                failed.append(f"{stat.capitalize()}: {e}")
        save_config(self.config)
        await self.update_channels()
        embed = disnake.Embed(title="ServerTracker Setup Complete", color=disnake.Color.green())
        if created:
            embed.add_field(name="Created Channels", value="\n".join(created), inline=False)
        if failed:
            embed.add_field(name="Failed", value="\n".join(failed), inline=False)
        if not created and not failed:
            embed.description = "All stat channels already exist."
        await ctx.send(embed=embed, ephemeral=True)

    def __init__(self, bot):
        self.bot = bot
        self.config = load_config()
        self.update_channels.start()

    def cog_unload(self):
        self.update_channels.cancel()

    def get_guild_config(self, guild_id):
        if str(guild_id) not in self.config["guilds"]:
            self.config["guilds"][str(guild_id)] = {
                "stats": {
                    "members": {"channel_id": None, "format": "Members: {members}"},
                    "boosters": {"channel_id": None, "format": "Boosters: {boosters}"},
                    "online": {"channel_id": None, "format": "Online: {online}"},
                    "bots": {"channel_id": None, "format": "Bots: {bots}"},
                    "text": {"channel_id": None, "format": "Text: {text_channels}"},
                    "voice": {"channel_id": None, "format": "Voice: {voice_channels}"}
                }
            }
            save_config(self.config)
        return self.config["guilds"][str(guild_id)]

    def set_stat_channel(self, guild_id, stat, channel_id, format_str=None):
        cfg = self.get_guild_config(guild_id)
        if stat in cfg["stats"]:
            cfg["stats"][stat]["channel_id"] = channel_id
            if format_str:
                cfg["stats"][stat]["format"] = format_str
            save_config(self.config)

    @tasks.loop(minutes=2)
    async def update_channels(self):
        for guild in self.bot.guilds:
            cfg = self.get_guild_config(guild.id)
            stats = self._gather_stats(guild)
            for stat, stat_cfg in cfg["stats"].items():
                channel_id = stat_cfg["channel_id"]
                fmt = stat_cfg["format"]
                if channel_id:
                    channel = guild.get_channel(channel_id)
                    if not channel:
                        # If the channel is missing (likely deleted), do NOT recreate it. Just clear the channel_id.
                        stat_cfg["channel_id"] = None
                        save_config(self.config)
                        continue
                    new_name = fmt.format(**stats)
                    if channel.name != new_name:
                        await channel.edit(name=new_name)

    def _gather_stats(self, guild):
        online = sum(1 for m in guild.members if m.status != disnake.Status.offline and not m.bot)
        bots = sum(1 for m in guild.members if m.bot)
        text_channels = len([c for c in guild.channels if isinstance(c, disnake.TextChannel)])
        voice_channels = len([c for c in guild.channels if isinstance(c, disnake.VoiceChannel)])
        return {
            "members": guild.member_count,
            "boosters": len(guild.premium_subscribers),
            "online": online,
            "bots": bots,
            "text_channels": text_channels,
            "voice_channels": voice_channels
        }

    @commands.Cog.listener()
    async def on_member_join(self, member):
        await self.update_channels()

    @commands.Cog.listener()
    async def on_member_remove(self, member):
        await self.update_channels()

    @commands.Cog.listener()
    async def on_guild_update(self, before, after):
        await self.update_channels()

    @commands.group(name="tracker", description="Server stats tracker commands.")
    @commands.has_permissions(administrator=True)
    async def tracker(self, ctx):
        """Server stats tracker commands."""
        if ctx.invoked_subcommand is None:
            await ctx.send("Use a subcommand to manage server stats tracking.")


    @tracker.command(name="set", description="Set a stat channel and format.")
    async def set_stat(self, ctx, channel:
        disnake.VoiceChannel, *, format_str: str = None):
        """Set a stat channel and optional format. Modern UI: choose stat type from select menu."""
        valid_stats = ["members", "boosters", "online", "bots", "text", "voice"]
        class StatSelect(ui.Select):
            def __init__(self):
                options = [disnake.SelectOption(label=stat.capitalize(), value=stat) for stat in valid_stats]
                super().__init__(placeholder="Choose a stat to track...", min_values=1, max_values=1, options=options)
            async def callback(self, interaction:
                disnake.Interaction):
                stat = self.values[0]
                self.view.selected_stat = stat
                await interaction.response.defer()
                self.view.stop()
        class StatSelectView(ui.View):
            def __init__(self):
                super().__init__(timeout=30)
                self.selected_stat = None
                self.add_item(StatSelect())
        view = StatSelectView()
        embed = disnake.Embed(
            title="Set Stat Tracker",
            description="Select the stat you want to track for this channel.",
            color=disnake.Color.blurple()
        )
        await ctx.send(embed=embed, view=view, ephemeral=True)
        await view.wait()
        stat = view.selected_stat
        if not stat:
            await ctx.send(embed=disnake.Embed(description="❌ No stat selected.", color=disnake.Color.red()), ephemeral=True)
            return
        self.set_stat_channel(ctx.guild.id, stat, channel.id, format_str)
        confirm = disnake.Embed(
            title="Tracker Set!",
            description=f"**Stat:** `{stat}`\n**Channel:** {channel.mention}\n**Format:** `{format_str or '[default]'}`",
            color=disnake.Color.green()
        )
        await ctx.send(embed=confirm, ephemeral=True)
        await self.update_channels()


    @tracker.command(name="remove", description="Remove a stat channel.")
    async def remove_stat(self, ctx):
        """Remove a stat channel from tracking. Modern UI: choose stat type from select menu."""
        cfg = self.get_guild_config(ctx.guild.id)
        valid_stats = [s for s in cfg["stats"] if cfg["stats"][s]["channel_id"]]
        if not valid_stats:
            await ctx.send(embed=disnake.Embed(description="No stats are currently tracked.", color=disnake.Color.orange()), ephemeral=True)
            return
        class StatSelect(ui.Select):
            def __init__(self):
                options = [disnake.SelectOption(label=stat.capitalize(), value=stat) for stat in valid_stats]
                super().__init__(placeholder="Choose a stat to remove...", min_values=1, max_values=1, options=options)
            async def callback(self, interaction:
                disnake.Interaction):
                stat = self.values[0]
                self.view.selected_stat = stat
                await interaction.response.defer()
                self.view.stop()
        class StatSelectView(ui.View):
            def __init__(self):
                super().__init__(timeout=30)
                self.selected_stat = None
                self.add_item(StatSelect())
        view = StatSelectView()
        embed = disnake.Embed(
            title="Remove Stat Tracker",
            description="Select the stat you want to remove.",
            color=disnake.Color.red()
        )
        await ctx.send(embed=embed, view=view, ephemeral=True)
        await view.wait()
        stat = view.selected_stat
        if not stat:
            await ctx.send(embed=disnake.Embed(description="❌ No stat selected.", color=disnake.Color.red()), ephemeral=True)
            return
        cfg["stats"][stat]["channel_id"] = None
        save_config(self.config)
        confirm = disnake.Embed(
            title="Tracker Removed!",
            description=f"**Stat:** `{stat}` has been removed from tracking.",
            color=disnake.Color.green()
        )
        await ctx.send(embed=confirm, ephemeral=True)

    @tracker.command(name="list", description="List all tracked stats and their channels.")
    async def list_stats(self, ctx):
        """List all tracked stats and their channels. Modern UI: rich embed."""
        cfg = self.get_guild_config(ctx.guild.id)
        stats = cfg["stats"]
        embed = disnake.Embed(
            title="📊 Server Stat Trackers",
            color=disnake.Color.blurple()
        )
        for stat, stat_cfg in stats.items():
            ch = self.bot.get_channel(stat_cfg["channel_id"]) if stat_cfg["channel_id"] else None
            embed.add_field(
                name=stat.capitalize(),
                value=f"Channel: {ch.mention if ch else 'Not set'}\nFormat: `{stat_cfg['format']}`",
                inline=False
            )
        await ctx.send(embed=embed, ephemeral=True)

def setup(bot):
    bot.add_cog(ServerTracker(bot))
