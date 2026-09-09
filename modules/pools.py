"""
Advanced Polls & Giveaways Cog

Features:
- Poll creation with multiple options
- Anonymous polls
- Poll editing and closing
- Advanced giveaways with multiple winners
- Giveaway role requirements
- Giveaway entries tracking

Commands:
- !poll - Create a poll
- !pollanon - Create anonymous poll
- !pollclose - Close a poll
- !pollstats - View poll results
- !giveaway - Start a giveaway
- !givemultiple - Start giveaway with multiple winners
- !reroll - Reroll giveaway winners
- !giveawaylist - List active giveaways

Time formats: 30s, 10m, 2h, 1d
"""

import asyncio
import json
import random
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional

import disnake
from disnake.ext import commands
from utils.permissions import is_bot_owner


# Number emojis for poll options
NUMBER_EMOJIS = [
    "1️⃣", "2️⃣", "3️⃣", "4️⃣", "5️⃣",
    "6️⃣", "7️⃣", "8️⃣", "9️⃣", "🔟",
]

# Config file path
CONFIG_DIR = Path("modules/config")
POOLS_CONFIG = CONFIG_DIR / "pools_config.json"


def parse_duration(spec: str) -> Optional[int]:
    """Parse duration strings like '45', '10m', '2h', '1d' into seconds."""
    s = spec.strip().lower()
    if not s:
        return None
    if s.isdigit():
        return int(s)
    match = re.match(r"^(\d+)([smhd])$", s)
    if not match:
        return None
    value, unit = match.groups()
    val = int(value)
    if unit == "s":
        return val
    if unit == "m":
        return val * 60
    if unit == "h":
        return val * 3600
    if unit == "d":
        return val * 86400
    return None


def load_config() -> dict:
    """Load pools configuration."""
    if POOLS_CONFIG.exists():
        try:
            with open(POOLS_CONFIG, "r") as f:
                return json.load(f)
        except Exception:
            pass
    return {
        "giveaways": {},
        "polls": {},
        "settings": {
            "default_winners": 1,
            "min_duration_seconds": 60,
            "max_duration_seconds": 2592000,  # 30 days
        }
    }


def save_config(config: dict):
    """Save pools configuration."""
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    with open(POOLS_CONFIG, "w") as f:
        json.dump(config, f, indent=2)


class Poll:
    """Poll data structure."""
    
    def __init__(
        self,
        message_id: int,
        channel_id: int,
        guild_id: int,
        question: str,
        options: List[str],
        creator_id: int,
        anonymous: bool = False,
        multiple_choice: bool = False,
    ):
        self.message_id = message_id
        self.channel_id = channel_id
        self.guild_id = guild_id
        self.question = question
        self.options = options
        self.creator_id = creator_id
        self.anonymous = anonymous
        self.multiple_choice = multiple_choice
        self.votes: Dict[int, List[int]] = {}  # user_id -> [option_indices]
        self.created_at = datetime.utcnow()
        self.closed = False
    
    def to_dict(self) -> dict:
        return {
            "message_id": self.message_id,
            "channel_id": self.channel_id,
            "guild_id": self.guild_id,
            "question": self.question,
            "options": self.options,
            "creator_id": self.creator_id,
            "anonymous": self.anonymous,
            "multiple_choice": self.multiple_choice,
            "votes": {str(k): v for k, v in self.votes.items()},
            "created_at": self.created_at.isoformat(),
            "closed": self.closed,
        }
    
    @classmethod
    def from_dict(cls, data: dict) -> "Poll":
        poll = cls(
            message_id=data["message_id"],
            channel_id=data["channel_id"],
            guild_id=data["guild_id"],
            question=data["question"],
            options=data["options"],
            creator_id=data["creator_id"],
            anonymous=data.get("anonymous", False),
            multiple_choice=data.get("multiple_choice", False),
        )
        poll.votes = {int(k): v for k, v in data.get("votes", {}).items()}
        poll.created_at = datetime.fromisoformat(data.get("created_at", datetime.utcnow().isoformat()))
        poll.closed = data.get("closed", False)
        return poll
    
    def get_results(self) -> List[int]:
        """Get vote counts for each option."""
        results = [0] * len(self.options)
        for user_votes in self.votes.values():
            for option_idx in user_votes:
                if 0 <= option_idx < len(results):
                    results[option_idx] += 1
        return results
    
    def get_winners(self) -> List[int]:
        """Get winning option indices (for single choice, returns highest)."""
        results = self.get_results()
        if not results:
            return []
        max_votes = max(results)
        if max_votes == 0:
            return []
        return [i for i, v in enumerate(results) if v == max_votes]


class GiveawayData:
    """Giveaway data structure."""
    
    def __init__(
        self,
        message_id: int,
        channel_id: int,
        guild_id: int,
        prize: str,
        winners_count: int,
        creator_id: int,
        duration_seconds: int,
        required_role_id: Optional[int] = None,
        required_roles: List[int] = None,
    ):
        self.message_id = message_id
        self.channel_id = channel_id
        self.guild_id = guild_id
        self.prize = prize
        self.winners_count = winners_count
        self.creator_id = creator_id
        self.duration_seconds = duration_seconds
        self.required_role_id = required_role_id
        self.required_roles = required_roles or []
        self.entries: List[int] = []  # user_ids
        self.created_at = datetime.utcnow()
        self.ended = False
    
    def to_dict(self) -> dict:
        return {
            "message_id": self.message_id,
            "channel_id": self.channel_id,
            "guild_id": self.guild_id,
            "prize": self.prize,
            "winners_count": self.winners_count,
            "creator_id": self.creator_id,
            "duration_seconds": self.duration_seconds,
            "required_role_id": self.required_role_id,
            "required_roles": self.required_roles,
            "entries": self.entries,
            "created_at": self.created_at.isoformat(),
            "ended": self.ended,
        }
    
    @classmethod
    def from_dict(cls, data: dict) -> "GiveawayData":
        giveaway = cls(
            message_id=data["message_id"],
            channel_id=data["channel_id"],
            guild_id=data["guild_id"],
            prize=data["prize"],
            winners_count=data["winners_count"],
            creator_id=data["creator_id"],
            duration_seconds=data["duration_seconds"],
            required_role_id=data.get("required_role_id"),
            required_roles=data.get("required_roles", []),
        )
        giveaway.entries = data.get("entries", [])
        giveaway.created_at = datetime.fromisoformat(data.get("created_at", datetime.utcnow().isoformat()))
        giveaway.ended = data.get("ended", False)
        return giveaway


class Pools(commands.Cog):
    """Advanced Polls and Giveaways."""
    
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.config = load_config()
        
        # Load existing giveaways
        self.giveaways: Dict[int, GiveawayData] = {}
        for msg_id, data in self.config.get("giveaways", {}).items():
            try:
                giveaway = GiveawayData.from_dict(data)
                if not giveaway.ended:
                    self.giveaways[int(msg_id)] = giveaway
            except Exception:
                pass
        
        # Load existing polls
        self.polls: Dict[int, Poll] = {}
        for msg_id, data in self.config.get("polls", {}).items():
            try:
                poll = Poll.from_dict(data)
                if not poll.closed:
                    self.polls[int(msg_id)] = poll
            except Exception:
                pass
    
    def _save_config(self):
        """Save configuration to file."""
        config = {
            "giveaways": {str(k): v.to_dict() for k, v in self.giveaways.items()},
            "polls": {str(k): v.to_dict() for k, v in self.polls.items()},
            "settings": self.config.get("settings", {}),
        }
        save_config(config)
    
    # -------------------- Poll Commands --------------------
    
    @commands.command(
        name="poll",
        aliases=["createpoll"],
        description="Create a poll with multiple options"
    )
    async def poll(
        self,
        ctx,
        question: str,
        *,
        options: str,
    ):
        """Create a poll.
        
        Usage: !poll "Question?" "Option 1, Option 2, Option 3"
        Or: !poll Question? Option1, Option2, Option3
        """
        # Parse options
        opts = [o.strip().strip('"').strip("'") for o in options.split(",")]
        opts = [o for o in opts if o]
        
        if len(opts) < 2:
            await ctx.send("❌ Provide at least 2 options (comma-separated).", ephemeral=True)
            return
        
        if len(opts) > 10:
            await ctx.send(f"❌ Maximum 10 options allowed.", ephemeral=True)
            return
        
        # Create poll embed
        lines = [f"**📊 {question.strip()}**", ""]
        for idx, opt in enumerate(opts):
            lines.append(f"{NUMBER_EMOJIS[idx]} {opt[:150]}")
        lines.append("")
        lines.append("💡 React to vote!")
        
        embed = disnake.Embed(
            title="New Poll",
            description="\n".join(lines),
            color=disnake.Color.blurple(),
            timestamp=datetime.utcnow()
        )
        embed.set_footer(text=f"Poll by {ctx.author.display_name}")
        
        msg = await ctx.send(embed=embed, allowed_mentions=disnake.AllowedMentions.none())
        
        # Add reactions
        for idx in range(len(opts)):
            try:
                await msg.add_reaction(NUMBER_EMOJIS[idx])
            except disnake.HTTPException:
                break
        
        # Save poll
        poll = Poll(
            message_id=msg.id,
            channel_id=msg.channel.id,
            guild_id=ctx.guild.id,
            question=question.strip(),
            options=opts,
            creator_id=ctx.author.id,
            anonymous=False,
            multiple_choice=False,
        )
        self.polls[msg.id] = poll
        self._save_config()
        
        await ctx.send("✅ Poll created!", ephemeral=True)
    
    @commands.command(
        name="pollanon",
        aliases=["anonpoll", "secretpoll"],
        description="Create an anonymous poll"
    )
    async def poll_anon(
        self,
        ctx,
        question: str,
        *,
        options: str,
    ):
        """Create an anonymous poll (votes hidden until closed).
        
        Usage: !pollanon "Question?" "Option 1, Option 2"
        """
        opts = [o.strip().strip('"').strip("'") for o in options.split(",")]
        opts = [o for o in opts if o]
        
        if len(opts) < 2:
            await ctx.send("❌ Provide at least 2 options (comma-separated).", ephemeral=True)
            return
        
        if len(opts) > 10:
            await ctx.send(f"❌ Maximum 10 options allowed.", ephemeral=True)
            return
        
        lines = [f"**📊 Anonymous Poll: {question.strip()}**", ""]
        for idx, opt in enumerate(opts):
            lines.append(f"{NUMBER_EMOJIS[idx]} {opt[:150]}")
        lines.append("")
        lines.append("🔒 Anonymous - Results hidden until poll closes")
        
        embed = disnake.Embed(
            title="Anonymous Poll",
            description="\n".join(lines),
            color=disnake.Color.dark_purple(),
            timestamp=datetime.utcnow()
        )
        embed.set_footer(text=f"Poll by {ctx.author.display_name}")
        
        msg = await ctx.send(embed=embed, allowed_mentions=disnake.AllowedMentions.none())
        
        for idx in range(len(opts)):
            try:
                await msg.add_reaction(NUMBER_EMOJIS[idx])
            except disnake.HTTPException:
                break
        
        poll = Poll(
            message_id=msg.id,
            channel_id=msg.channel.id,
            guild_id=ctx.guild.id,
            question=question.strip(),
            options=opts,
            creator_id=ctx.author.id,
            anonymous=True,
            multiple_choice=False,
        )
        self.polls[msg.id] = poll
        self._save_config()
        
        await ctx.send("✅ Anonymous poll created! (Results hidden until closed)", ephemeral=True)
    
    @commands.command(
        name="pollclose",
        aliases=["closepoll", "endpoll"],
        description="Close a poll and show results"
    )
    async def poll_close(self, ctx, message_id:
        int):
        """Close a poll and show final results.
        
        Usage: !pollclose <message_id>
        """
        poll = self.polls.get(message_id)
        
        if not poll:
            await ctx.send("❌ Poll not found or already closed.", ephemeral=True)
            return
        
        # Check permissions
        is_creator = poll.creator_id == ctx.author.id
        is_admin = ctx.author.guild_permissions.administrator or is_bot_owner(ctx.author)
        
        if not (is_creator or is_admin):
            await ctx.send("❌ Only poll creator or admins can close this poll.", ephemeral=True)
            return
        
        # Get the message
        channel = ctx.guild.get_channel(poll.channel_id)
        if not channel:
            await ctx.send("❌ Could not find poll channel.", ephemeral=True)
            return
        
        try:
            msg = await channel.fetch_message(message_id)
        except Exception:
            await ctx.send("❌ Could not find poll message.", ephemeral=True)
            return
        
        # Close poll
        poll.closed = True
        results = poll.get_results()
        
        # Create results embed
        lines = [f"**📊 Poll Closed: {poll.question}**", ""]
        
        if poll.anonymous:
            lines.append("🔒 Anonymous Poll Results:", "")
        
        total_votes = sum(results)
        for idx, (opt, votes) in enumerate(zip(poll.options, results)):
            percentage = (votes / total_votes * 100) if total_votes > 0 else 0
            bar = "█" * int(percentage / 5) + "░" * (20 - int(percentage / 5))
            lines.append(f"{NUMBER_EMOJIS[idx]} {opt[:100]}")
            lines.append(f"   📊 {bar} {votes} votes ({percentage:.1f}%)")
        
        lines.append("")
        lines.append(f"**Total Votes: {total_votes}**")
        
        embed = disnake.Embed(
            title="📊 Poll Results",
            description="\n".join(lines),
            color=disnake.Color.green() if total_votes > 0 else disnake.Color.grey(),
            timestamp=datetime.utcnow()
        )
        
        winners = poll.get_winners()
        if winners and total_votes > 0:
            winning_options = ", ".join(poll.options[i] for i in winners)
            embed.add_field(
                name="🏆 Winning Option(s)",
                value=winning_options,
                inline=False
            )
        
        embed.set_footer(text=f"Poll by {ctx.author.display_name} • Closed")
        
        try:
            await msg.edit(embed=embed)
            await msg.clear_reactions()
        except Exception:
            pass
        
        self._save_config()
        await ctx.send("✅ Poll closed and results posted!", ephemeral=True)
    
    @commands.command(
        name="pollstats",
        aliases=["pollresults", "pollinfo"],
        description="View live poll results"
    )
    async def poll_stats(self, ctx, message_id:
        int):
        """View current poll results (for open polls).
        
        Usage: !pollstats <message_id>
        """
        poll = self.polls.get(message_id)
        
        if not poll:
            await ctx.send("❌ Poll not found.", ephemeral=True)
            return
        
        if poll.anonymous and not poll.closed:
            await ctx.send("❌ This is an anonymous poll. Results hidden until closed.", ephemeral=True)
            return
        
        results = poll.get_results()
        total_votes = sum(results)
        
        lines = [f"**📊 {poll.question}**", ""]
        
        for idx, (opt, votes) in enumerate(zip(poll.options, results)):
            percentage = (votes / total_votes * 100) if total_votes > 0 else 0
            bar = "█" * int(percentage / 5) + "░" * (20 - int(percentage / 5))
            lines.append(f"{NUMBER_EMOJIS[idx]} {opt[:80]}")
            lines.append(f"   {bar} {votes} votes ({percentage:.1f}%)")
        
        lines.append("")
        lines.append(f"Total: {total_votes} vote(s)")
        
        embed = disnake.Embed(
            title="📊 Poll Stats",
            description="\n".join(lines),
            color=disnake.Color.blurple(),
            timestamp=datetime.utcnow()
        )
        
        await ctx.send(embed=embed, ephemeral=True)
    
    # -------------------- Giveaway Commands --------------------
    
    @commands.command(
        name="giveaway",
        aliases=["gw", "gstart"],
        description="Start a giveaway"
    )
    @commands.has_guild_permissions(manage_guild=True)
    async def giveaway(
        self,
        ctx,
        duration: str,
        winners: int = 1,
        *,
        prize: str,
    ):
        """Start a giveaway.
        
        Usage: !giveaway <duration> <winners> <prize>
        Example: !giveaway 1d 2 Nitro Subscription
        Duration: 30s, 10m, 2h, 1d, 7d
        """
        seconds = parse_duration(duration)
        
        if not seconds or seconds < 60:
            await ctx.send("❌ Minimum duration is 1 minute.", ephemeral=True)
            return
        
        if seconds > 2592000:  # 30 days
            await ctx.send("❌ Maximum duration is 30 days.", ephemeral=True)
            return
        
        if winners < 1:
            winners = 1
        if winners > 50:
            winners = 50
        
        # Create embed
        ends_at = datetime.utcnow() + timedelta(seconds=seconds)
        
        embed = disnake.Embed(
            title="🎉 Giveaway!",
            description=f"**Prize:** {prize.strip()}\n\n"
                       f"🏆 **Winners:** {winners}\n"
                       f"⏰ **Ends:** <t:{int(ends_at.timestamp())}:R>\n"
                       f"🎫 **React with 🎉 to enter!**",
            color=disnake.Color.gold(),
            timestamp=ends_at
        )
        embed.set_footer(text=f"Hosted by {ctx.author.display_name}")
        
        msg = await ctx.send(embed=embed, allowed_mentions=disnake.AllowedMentions.none())
        await msg.add_reaction("🎉")
        
        # Save giveaway
        giveaway = GiveawayData(
            message_id=msg.id,
            channel_id=msg.channel.id,
            guild_id=ctx.guild.id,
            prize=prize.strip(),
            winners_count=winners,
            creator_id=ctx.author.id,
            duration_seconds=seconds,
        )
        self.giveaways[msg.id] = giveaway
        self._save_config()
        
        await ctx.send(f"✅ Giveaway started! Ends in {duration}.", ephemeral=True)
        
        # Schedule end
        asyncio.create_task(self._end_giveaway(msg.id, seconds))
    
    @commands.command(
        name="giveawayrole",
        aliases=["gwrole", "gwr"],
        description="Start a giveaway with role requirement"
    )
    @commands.has_guild_permissions(manage_guild=True)
    async def giveaway_role(
        self,
        ctx,
        duration: str,
        winners: int,
        role: disnake.Role,
        *,
        prize: str,
    ):
        """Start a giveaway with role requirement.
        
        Usage: !giveawayrole <duration> <winners> <role> <prize>
        Example: !giveawayrole 1d 2 @VIP Special Prize
        """
        seconds = parse_duration(duration)
        
        if not seconds or seconds < 60:
            await ctx.send("❌ Minimum duration is 1 minute.", ephemeral=True)
            return
        
        ends_at = datetime.utcnow() + timedelta(seconds=seconds)
        
        embed = disnake.Embed(
            title="🎉 Giveaway!",
            description=f"**Prize:** {prize.strip()}\n\n"
                       f"🏆 **Winners:** {winners}\n"
                       f"⏰ **Ends:** <t:{int(ends_at.timestamp())}:R>\n"
                       f"🎭 **Required Role:** {role.mention}\n"
                       f"🎫 **React with 🎉 to enter!**",
            color=disnake.Color.gold(),
            timestamp=ends_at
        )
        embed.set_footer(text=f"Hosted by {ctx.author.display_name}")
        
        msg = await ctx.send(embed=embed, allowed_mentions=disnake.AllowedMentions.none())
        await msg.add_reaction("🎉")
        
        giveaway = GiveawayData(
            message_id=msg.id,
            channel_id=msg.channel.id,
            guild_id=ctx.guild.id,
            prize=prize.strip(),
            winners_count=winners,
            creator_id=ctx.author.id,
            duration_seconds=seconds,
            required_role_id=role.id,
        )
        self.giveaways[msg.id] = giveaway
        self._save_config()
        
        await ctx.send(f"✅ Giveaway started! Requires {role.name} role.", ephemeral=True)
        asyncio.create_task(self._end_giveaway(msg.id, seconds))
    
    @commands.command(
        name="reroll",
        aliases=["greroll"],
        description="Reroll giveaway winners"
    )
    @commands.has_guild_permissions(manage_guild=True)
    async def reroll(self, ctx, message_id:
        int):
        """Reroll winners for a giveaway.
        
        Usage: !reroll <message_id>
        """
        giveaway = self.giveaways.get(message_id)
        
        if not giveaway:
            await ctx.send("❌ Giveaway not found.", ephemeral=True)
            return
        
        channel = ctx.guild.get_channel(giveaway.channel_id)
        if not channel:
            await ctx.send("❌ Could not find giveaway channel.", ephemeral=True)
            return
        
        try:
            msg = await channel.fetch_message(message_id)
        except Exception:
            await ctx.send("❌ Could not find giveaway message.", ephemeral=True)
            return
        
        # Pick new winners
        winners = await self._pick_winners(giveaway, msg.guild)
        
        if winners:
            mentions = " ".join(m.mention for m in winners)
            await channel.send(
                f"🔁 **Reroll!** Congratulations {mentions}! You won **{giveaway.prize}**!",
                allowed_mentions=disnake.AllowedMentions(users=True)
            )
            await ctx.send("✅ Winners rerolled!", ephemeral=True)
        else:
            await channel.send("❌ Could not find valid winners for reroll.")
            await ctx.send("❌ No valid winners found.", ephemeral=True)
    
    @commands.command(
        name="giveawaylist",
        aliases=["gwlist", "activegiveaways"],
        description="List active giveaways"
    )
    async def giveaway_list(self, ctx):
        """List all active giveaways in the server."""
        active = [g for g in self.giveaways.values() if g.guild_id == ctx.guild.id and not g.ended]
        
        if not active:
            await ctx.send("📭 No active giveaways!", ephemeral=True)
            return
        
        lines = ["**🎉 Active Giveaways:**", ""]
        
        for g in active:
            channel = ctx.guild.get_channel(g.channel_id)
            channel_mention = channel.mention if channel else "#unknown"
            ends_at = g.created_at + timedelta(seconds=g.duration_seconds)
            lines.append(f"• [{g.prize[:50]}]({g.message_id}) in {channel_mention}")
            lines.append(f"  Ends: <t:{int(ends_at.timestamp())}:R> | {g.winners_count} winner(s)")
        
        embed = disnake.Embed(
            title="🎉 Active Giveaways",
            description="\n".join(lines),
            color=disnake.Color.gold()
        )
        
        await ctx.send(embed=embed, ephemeral=True)
    
    @commands.command(
        name="gentry",
        aliases=["gentries", "giveawayentries"],
        description="View giveaway entries"
    )
    async def giveaway_entries(self, ctx, message_id:
        int):
        """View giveaway entry count."""
        giveaway = self.giveaways.get(message_id)
        
        if not giveaway:
            await ctx.send("❌ Giveaway not found.", ephemeral=True)
            return
        
        embed = disnake.Embed(
            title="🎫 Giveaway Entries",
            description=f"**Prize:** {giveaway.prize}\n"
                       f"**Entries:** {len(giveaway.entries)}",
            color=disnake.Color.blue()
        )
        
        await ctx.send(embed=embed, ephemeral=True)
    
    # -------------------- Giveaway Helpers --------------------
    
    async def _end_giveaway(self, message_id:
        int, delay: int):
        """End a giveaway after the specified delay."""
        await asyncio.sleep(delay)
        
        giveaway = self.giveaways.get(message_id)
        if not giveaway or giveaway.ended:
            return
        
        channel = self.bot.get_channel(giveaway.channel_id)
        if not channel:
            self.giveaways.pop(message_id, None)
            self._save_config()
            return
        
        try:
            msg = await channel.fetch_message(message_id)
        except Exception:
            self.giveaways.pop(message_id, None)
            self._save_config()
            return
        
        # Pick winners
        winners = await self._pick_winners(giveaway, msg.guild)
        
        giveaway.ended = True
        
        if winners:
            mentions = " ".join(m.mention for m in winners)
            embed = disnake.Embed(
                title="🎉 Giveaway Ended!",
                description=f"**Prize:** {giveaway.prize}\n"
                           f"**Winners:** {mentions}",
                color=disnake.Color.gold()
            )
            await msg.edit(embed=embed)
            await channel.send(
                f"🎉 Congratulations {mentions}! You won **{giveaway.prize}**!",
                allowed_mentions=disnake.AllowedMentions(users=True)
            )
        else:
            embed = disnake.Embed(
                title="🎉 Giveaway Ended",
                description=f"**Prize:** {giveaway.prize}\n"
                           f"**Winners:** No valid entries",
                color=disnake.Color.red()
            )
            await msg.edit(embed=embed)
            await channel.send("❌ No valid entries for this giveaway.")
        
        self.giveaways.pop(message_id, None)
        self._save_config()
    
    async def _pick_winners(
        self,
        giveaway: GiveawayData,
        guild: disnake.Guild,
    ) -> List[disnake.Member]:
        """Pick winners from giveaway entries."""
        try:
            channel = guild.get_channel(giveaway.channel_id)
            if not channel:
                return []
            
            msg = await channel.fetch_message(giveaway.message_id)
            reaction = disnake.utils.get(msg.reactions, emoji="🎉")
            
            if not reaction:
                return []
            
            # Get users who reacted
            users = []
            async for user in reaction.users():
                if not user.bot:
                    users.append(user)
            
            if not users:
                return []
            
            # Check role requirements
            if giveaway.required_role_id:
                valid_users = []
                for user in users:
                    member = guild.get_member(user.id)
                    if member and giveaway.required_role_id in [r.id for r in member.roles]:
                        valid_users.append(member)
                users = valid_users
            
            if not users:
                return []
            
            # Randomly select winners
            winners_count = min(giveaway.winners_count, len(users))
            winners = random.sample(users, winners_count)
            
            return winners
            
        except Exception as e:
            print(f"[Giveaway] Error picking winners: {e}")
            return []
    
    # -------------------- Reaction Handler --------------------
    
    @commands.Cog.listener()
    async def on_raw_reaction_add(self, payload:
        disnake.RawReactionActionEvent):
        """Handle reaction additions for poll voting."""
        if payload.user_id == self.bot.user.id:
            return
        
        # Check if it's a poll message
        poll = self.polls.get(payload.message_id)
        if poll and not poll.closed:
            # Handle poll voting
            try:
                channel = self.bot.get_channel(poll.channel_id)
                if not channel:
                    return
                
                msg = await channel.fetch_message(payload.message_id)
                user = msg.guild.get_member(payload.user_id)
                
                if not user or user.bot:
                    return
                
                # Find which option was reacted
                emoji_str = str(payload.emoji)
                if emoji_str in NUMBER_EMOJIS:
                    option_idx = NUMBER_EMOJIS.index(emoji_str)
                    
                    # Record vote
                    if user.id not in poll.votes:
                        poll.votes[user.id] = []
                    
                    if poll.multiple_choice:
                        # Multiple choice - allow multiple votes
                        if option_idx not in poll.votes[user.id]:
                            poll.votes[user.id].append(option_idx)
                    else:
                        # Single choice - replace previous vote
                        poll.votes[user.id] = [option_idx]
                    
                    self._save_config()
                    
            except Exception as e:
                print(f"[Poll] Error handling vote: {e}")


def setup(bot: commands.Bot):
    bot.add_cog(Pools(bot))
