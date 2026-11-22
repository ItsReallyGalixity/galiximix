"""
Marriage Cog – unified relationship system with marriage, adoption, and dashboard UI.

Features:
- !relationships : Opens dashboard with buttons for marriage/adoption actions.
- !check_proposals : Check pending proposals with response buttons.
- Interactive buttons: View Spouse, Divorce, View Family, View All Couples.
- Propose, Accept, Decline marriage & adoption via modals.

Storage:
- Persists to modules/config/marriages.json (global scope).

Safety:
- Mentions are suppressed in bot messages.
- Blocks self marriage, bot marriage, double-marriage, and invalid adoptions.
"""

import json
import asyncio
import time
from datetime import datetime
from pathlib import Path
from typing import Dict, Optional, Tuple, List

import disnake
from disnake.ext import commands
from disnake.ui import Button, View
from utils.disnake_modal import DiscordStyleModal
from modules.emotes import set_embed_gif

CONFIG_PATH = Path(__file__).parent / "config" / "marriages.json"
CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)

# Polly/Polygamy Premium Codes Configuration
POLLY_CONFIG_PATH = Path(__file__).parent / "config" / "polly_config.json"
POLLY_CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)

# Default premium codes (in production, you'd generate these securely)
DEFAULT_POLLY_CONFIG = {
    "settings": {
        "free_poly_slots": 1,
        "premium_poly_slots": 0,
        "free_limit_reached_message": "Open a ticket to buy more polly slots from the dev."
    },
    "codes": {
        # Add your codes here in format: "CODE": {"max_uses": 5, "uses": 0, "type": "polly"}
    },
    "redeemed": {}  # user_id -> {"code": "CODE", "date": "timestamp"}
}


def _normalize_polly_config(config: Dict) -> Dict:
    normalized = DEFAULT_POLLY_CONFIG.copy()
    normalized["settings"] = dict(DEFAULT_POLLY_CONFIG.get("settings", {}))
    normalized["codes"] = {}
    normalized["redeemed"] = {}

    if not isinstance(config, dict):
        return normalized

    settings = config.get("settings") if isinstance(config.get("settings"), dict) else {}
    normalized["settings"].update(settings)

    codes = config.get("codes") if isinstance(config.get("codes"), dict) else {}
    normalized["codes"].update(codes)

    redeemed = config.get("redeemed") if isinstance(config.get("redeemed"), dict) else {}
    normalized["redeemed"].update(redeemed)

    return normalized

def _load_polly_config() -> Dict:
    """Load polygamy premium configuration."""
    if POLLY_CONFIG_PATH.exists():
        try:
            with POLLY_CONFIG_PATH.open("r", encoding="utf-8") as f:
                return _normalize_polly_config(json.load(f))
        except Exception:
            return _normalize_polly_config(DEFAULT_POLLY_CONFIG)
    return _normalize_polly_config(DEFAULT_POLLY_CONFIG)

def _save_polly_config(config: Dict):
    """Save polygamy premium configuration."""
    with POLLY_CONFIG_PATH.open("w", encoding="utf-8") as f:
        json.dump(config, f, indent=2)


def _load_data() -> Dict:
    """Load and normalize data into a global structure."""
    base = {
        "marriages": {},        # user_id -> spouse_id
        "polly_marriages": {},  # user_id -> [spouse_ids] for polygamy
        "adoptions": {
            "parents": {},      # parent_id -> [child_ids]
            "children": {}      # child_id -> parent_id
        }
    }
    if CONFIG_PATH.exists():
        try:
            with CONFIG_PATH.open("r", encoding="utf-8") as f:
                raw = json.load(f)
        except Exception:
            return base

        if "marriages" in raw:
            base["marriages"].update(raw.get("marriages", {}))
            base["adoptions"].update(raw.get("adoptions", {"parents": {}, "children": {}}))
            return base

        for _, guild_map in raw.items():
            marriages = guild_map.get("marriages", guild_map if isinstance(guild_map, dict) else {})
            for uid, sid in marriages.items():
                base["marriages"][uid] = sid
            adoptions = guild_map.get("adoptions", {}) if isinstance(guild_map, dict) else {}
            for pid, kids in adoptions.get("parents", {}).items():
                existing = base["adoptions"]["parents"].setdefault(pid, [])
                for kid in kids:
                    if kid not in existing:
                        existing.append(kid)
            for cid, pid in adoptions.get("children", {}).items():
                base["adoptions"]["children"][cid] = pid
        return base

    return base


def _save_data(data: Dict):
    with CONFIG_PATH.open("w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


class Marriage(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.data: Dict[str, Dict] = _load_data()
        self.pending: Dict[Tuple[int, int], float] = {}
        self.pending_ttl = 60 * 5
        self.pending_adopt: Dict[Tuple[int, int], float] = {}
        self.polly_config = _load_polly_config()
        self.pending_polly: Dict[Tuple[int, int], float] = {}  # Polly marriage proposals

    # --------------- Helpers ---------------
    def _get_spouse(self, user_id: int) -> Optional[int]:
        spouse = self.data.get("marriages", {}).get(str(user_id))
        return int(spouse) if spouse else None

    def _set_marriage(self, a: int, b: int):
        marriages = self.data.setdefault("marriages", {})
        marriages[str(a)] = int(b)
        marriages[str(b)] = int(a)
        _save_data(self.data)

    def _clear_marriage(self, a: int, b: int):
        marriages = self.data.get("marriages", {})
        marriages.pop(str(a), None)
        marriages.pop(str(b), None)
        _save_data(self.data)

    def _get_parent(self, child_id: int) -> Optional[int]:
        parent = self.data.get("adoptions", {}).get("children", {}).get(str(child_id))
        return int(parent) if parent else None

    def _get_children(self, parent_id: int) -> list:
        return [int(c) for c in self.data.get("adoptions", {}).get("parents", {}).get(str(parent_id), [])]

    def _add_adoption(self, parent_id: int, child_id: int):
        adoptions = self.data.setdefault("adoptions", {})
        parents = adoptions.setdefault("parents", {})
        children = adoptions.setdefault("children", {})
        parents.setdefault(str(parent_id), [])
        if str(child_id) not in parents[str(parent_id)]:
            parents[str(parent_id)].append(str(child_id))
        children[str(child_id)] = str(parent_id)
        _save_data(self.data)

    def _remove_adoption(self, parent_id: int, child_id: int):
        adoptions = self.data.get("adoptions", {})
        parents = adoptions.get("parents", {})
        children = adoptions.get("children", {})
        if str(parent_id) in parents:
            parents[str(parent_id)] = [c for c in parents[str(parent_id)] if c != str(child_id)]
        children.pop(str(child_id), None)
        _save_data(self.data)

    def _cleanup_pending(self):
        now = time.time()
        to_del = [k for k, ts in self.pending.items() if now - ts > self.pending_ttl]
        for k in to_del:
            self.pending.pop(k, None)
        to_del = [k for k, ts in self.pending_adopt.items() if now - ts > self.pending_ttl]
        for k in to_del:
            self.pending_adopt.pop(k, None)
    
    # --------------- Polly/Polygamy Helpers ---------------
    
    def _has_polly_access(self, user_id: int) -> bool:
        """Check if user has redeemed a polly code."""
        return str(user_id) in self.polly_config.get("redeemed", {})

    def _get_polly_redeemed_info(self, user_id: int) -> Dict:
        return dict(self.polly_config.get("redeemed", {}).get(str(user_id), {}))

    def _get_polly_tier(self, user_id: int) -> Optional[str]:
        if not self._has_polly_access(user_id):
            return None

        redeemed_info = self._get_polly_redeemed_info(user_id)
        tier = str(redeemed_info.get("tier") or "").strip().lower()
        if tier:
            return tier

        code = str(redeemed_info.get("code") or "").strip().upper()
        code_data = self.polly_config.get("codes", {}).get(code, {})
        return str(code_data.get("tier") or ("free" if code == "FREEPOLLY" else "premium")).lower()

    def _get_polly_slot_limit(self, user_id: int) -> Optional[int]:
        if not self._has_polly_access(user_id):
            return 0

        redeemed_info = self._get_polly_redeemed_info(user_id)
        direct_limit = redeemed_info.get("slot_limit")
        if direct_limit is not None:
            try:
                limit_value = int(direct_limit)
                return None if limit_value <= 0 else limit_value
            except (TypeError, ValueError):
                pass

        code = str(redeemed_info.get("code") or "").strip().upper()
        code_data = self.polly_config.get("codes", {}).get(code, {})
        code_limit = code_data.get("slot_limit")
        if code_limit is not None:
            try:
                limit_value = int(code_limit)
                return None if limit_value <= 0 else limit_value
            except (TypeError, ValueError):
                pass

        settings = self.polly_config.get("settings", {})
        tier = self._get_polly_tier(user_id)
        if tier == "free":
            return max(0, int(settings.get("free_poly_slots", 1) or 0))

        premium_limit = int(settings.get("premium_poly_slots", 0) or 0)
        return None if premium_limit <= 0 else premium_limit

    def _get_polly_upgrade_message(self) -> str:
        settings = self.polly_config.get("settings", {})
        message = str(settings.get("free_limit_reached_message") or "").strip()
        return message or "Open a ticket to buy more polly slots from the dev."
    
    def _get_polly_spouses(self, user_id: int) -> List[int]:
        """Get all spouses in polygamy marriage."""
        return [int(s) for s in self.data.get("polly_marriages", {}).get(str(user_id), [])]
    
    def _add_polly_marriage(self, a: int, b: int):
        """Add a polygamy marriage."""
        polly = self.data.setdefault("polly_marriages", {})
        
        # Add b to a's spouses
        a_spouses = polly.setdefault(str(a), [])
        if str(b) not in a_spouses:
            a_spouses.append(str(b))
        
        # Add a to b's spouses
        b_spouses = polly.setdefault(str(b), [])
        if str(a) not in b_spouses:
            b_spouses.append(str(a))
        
        _save_data(self.data)
    
    def _remove_polly_marriage(self, a: int, b: int):
        """Remove a polygamy marriage."""
        polly = self.data.get("polly_marriages", {})
        
        if str(a) in polly:
            polly[str(a)] = [s for s in polly[str(a)] if s != str(b)]
        
        if str(b) in polly:
            polly[str(b)] = [s for s in polly[str(b)] if s != str(a)]
        
        _save_data(self.data)
    
    def _redeem_code(self, user_id: int, code: str) -> bool:
        """Redeem a premium code."""
        code = code.upper().strip()
        config = self.polly_config
        
        # Check if code exists
        if code not in config.get("codes", {}):
            return False
        
        code_data = config["codes"][code]
        
        # Check max uses
        max_uses = code_data.get("max_uses", 1)
        uses = code_data.get("uses", 0)
        
        if uses >= max_uses:
            return False
        
        # Check if already redeemed by this user
        if str(user_id) in config.get("redeemed", {}):
            return False
        
        # Redeem the code
        tier = str(code_data.get("tier") or ("free" if code == "FREEPOLLY" else "premium")).lower()
        config["codes"][code]["uses"] = uses + 1
        redeemed_entry = {
            "code": code,
            "date": datetime.utcnow().isoformat() + "Z",
            "tier": tier,
        }

        slot_limit = code_data.get("slot_limit")
        if slot_limit is not None:
            redeemed_entry["slot_limit"] = slot_limit

        config.setdefault("redeemed", {})[str(user_id)] = redeemed_entry
        
        _save_polly_config(config)
        self.polly_config = config  # Refresh cached config
        return True
    
    def is_polly_pending(self, user_id: int) -> bool:
        """Check if user has pending polly proposals."""
        for (a, b), ts in self.pending_polly.items():
            if a == user_id or b == user_id:
                if time.time() - ts <= self.pending_ttl:
                    return True
        return False

    # --------------- Marriage Kiss Helpers ---------------

    async def _maybe_defer(self, ctx):
        """Defer the interaction before slow work (GIF fetches) so Discord
        doesn't kill it for missing the 3-second initial-response deadline.
        Prefix commands (plain Context) have no such deadline."""
        if isinstance(ctx, disnake.Interaction) and not ctx.response.is_done():
            await ctx.response.defer()

    def _kiss_pair_key(self, a: int, b: int) -> str:
        lo, hi = sorted((a, b))
        return f"{lo}:{hi}"

    def _bump_kiss_count(self, a: int, b: int) -> int:
        counts = self.data.setdefault("kiss_counts", {})
        key = self._kiss_pair_key(a, b)
        counts[key] = counts.get(key, 0) + 1
        _save_data(self.data)
        return counts[key]

    async def _fetch_marriage_kiss_gif(self):
        """Anime kiss GIF for an intimate marriage kiss. Delegates to the
        Emotes cog's GIF fetcher - nekos.best's curated "kiss" category first
        (same SFW anime kiss pool /kiss uses, with the source anime's name),
        falling back to a more romantic Tenor search instead of a plain one.
        Returns (None, None) if the Emotes cog isn't loaded or nothing hits."""
        emotes_cog = self.bot.get_cog("Emotes")
        if not emotes_cog:
            return None, None
        return await emotes_cog._fetch_action_gif("anime passionate kiss", nekos_category="kiss")

    # --------------- UI Views ---------------
    class MainDashboardView(View):
        def __init__(self, cog: "Marriage", user_id: int):
            super().__init__(timeout=180)
            self.cog = cog
            self.user_id = user_id

        @disnake.ui.button(label="View Spouse", style=disnake.ButtonStyle.blurple, emoji="💍")
        async def view_spouse(self, button: disnake.ui.Button, interaction: disnake.Interaction):
            await interaction.response.defer(ephemeral=True)
            spouse = self.cog._get_spouse(self.user_id)
            if not spouse:
                embed = disnake.Embed(color=disnake.Color.red(), title="No Spouse", description="You are not married.")
                await interaction.followup.send(embed=embed, ephemeral=True)
            else:
                embed = disnake.Embed(color=disnake.Color.green(), title="Your Spouse", description=f"Married to <@{spouse}>")
                await interaction.followup.send(embed=embed, ephemeral=True, allowed_mentions=disnake.AllowedMentions.none())

        @disnake.ui.button(label="View Family", style=disnake.ButtonStyle.blurple, emoji="👪")
        async def view_family(self, button: disnake.ui.Button, interaction: disnake.Interaction):
            await interaction.response.defer(ephemeral=True)
            parent = self.cog._get_parent(self.user_id)
            children = self.cog._get_children(self.user_id)

            embed = disnake.Embed(color=disnake.Color.blurple(), title="Your Family")
            embed.add_field(name="Parent", value=f"<@{parent}>" if parent else "None", inline=False)
            if children:
                child_mentions = ", ".join(f"<@{c}>" for c in children[:20])
                embed.add_field(name="Children", value=child_mentions, inline=False)
            else:
                embed.add_field(name="Children", value="None", inline=False)
            await interaction.followup.send(embed=embed, ephemeral=True, allowed_mentions=disnake.AllowedMentions.none())

        @disnake.ui.button(label="Divorce", style=disnake.ButtonStyle.red, emoji="💔")
        async def divorce(self, button: disnake.ui.Button, interaction: disnake.Interaction):
            await interaction.response.defer(ephemeral=True)
            spouse = self.cog._get_spouse(self.user_id)
            if not spouse:
                embed = disnake.Embed(color=disnake.Color.red(), title="Not Married", description="You cannot divorce if not married.")
                await interaction.followup.send(embed=embed, ephemeral=True)
                return
            self.cog._clear_marriage(self.user_id, spouse)
            embed = disnake.Embed(color=disnake.Color.red(), title="Divorced", description=f"You are now divorced from <@{spouse}>.")
            await interaction.followup.send(embed=embed, ephemeral=True, allowed_mentions=disnake.AllowedMentions.none())

        @disnake.ui.button(label="View All Couples", style=disnake.ButtonStyle.blurple, emoji="💞")
        async def view_couples(self, button: disnake.ui.Button, interaction: disnake.Interaction):
            await interaction.response.defer(ephemeral=True)
            guild_map = self.cog.data.get("marriages", {})
            seen = set()
            pairs = []
            for uid, sid in guild_map.items():
                uid_i = int(uid)
                sid_i = int(sid)
                if uid_i in seen or sid_i in seen:
                    continue
                if guild_map.get(str(sid_i)) == uid_i:
                    pairs.append((uid_i, sid_i))
                    seen.add(uid_i)
                    seen.add(sid_i)

            if not pairs:
                embed = disnake.Embed(color=disnake.Color.yellow(), title="No Couples", description="No couples exist yet.")
                await interaction.followup.send(embed=embed, ephemeral=True)
                return

            embed = disnake.Embed(color=disnake.Color.green(), title=f"All Couples ({len(pairs)})")
            for a, b in pairs[:15]:
                embed.add_field(name=f"💞 Couple {pairs.index((a, b)) + 1}", value=f"<@{a}> ❤ <@{b}>", inline=False)
            if len(pairs) > 15:
                embed.set_footer(text=f"... and {len(pairs) - 15} more couples")
            await interaction.followup.send(embed=embed, ephemeral=True, allowed_mentions=disnake.AllowedMentions.none())

    class ProposeChoiceView(View):
        """View for choosing between User ID or User Selector for marriage proposal."""
        def __init__(self, cog: "Marriage"):
            super().__init__(timeout=60)
            self.cog = cog

        @disnake.ui.button(label="Enter User ID", style=disnake.ButtonStyle.blurple, emoji="🔢")
        async def use_id(self, button: disnake.ui.Button, interaction: disnake.Interaction):
            modal = Marriage.ProposeModal(self.cog)
            await interaction.response.send_modal(modal)
            self.stop()

        @disnake.ui.button(label="Select from Server", style=disnake.ButtonStyle.green, emoji="👥")
        async def use_selector(self, button: disnake.ui.Button, interaction: disnake.Interaction):
            view = Marriage.ProposeUserSelectorView(self.cog)
            embed = disnake.Embed(color=disnake.Color.blurple(), title="Select User", description="Choose a user to propose to:")
            await interaction.response.send_message(embed=embed, view=view, ephemeral=True)
            self.stop()

    class ProposeUserSelectorView(View):
        """View with user selector for marriage proposal."""
        def __init__(self, cog: "Marriage"):
            super().__init__(timeout=60)
            self.cog = cog
            self.add_item(Marriage.ProposeUserSelect(cog))

    class ProposeUserSelect(disnake.ui.UserSelect):
        """User select for marriage proposal."""
        def __init__(self, cog: "Marriage"):
            super().__init__(placeholder="Select a user to propose to", min_values=1, max_values=1)
            self.cog = cog

        async def callback(self, interaction:
            disnake.Interaction):
            await interaction.response.defer(ephemeral=True)
            member = self.values[0]

            if member.bot:
                embed = disnake.Embed(color=disnake.Color.red(), title="Invalid Target", description="You cannot marry a bot.")
                await interaction.followup.send(embed=embed, ephemeral=True)
                return
            if member.id == interaction.user.id:
                embed = disnake.Embed(color=disnake.Color.red(), title="Invalid Target", description="You cannot marry yourself.")
                await interaction.followup.send(embed=embed, ephemeral=True)
                return

            if self.cog._get_spouse(interaction.user.id):
                embed = disnake.Embed(color=disnake.Color.red(), title="Already Married", description="You are already married. Divorce first.")
                await interaction.followup.send(embed=embed, ephemeral=True)
                return
            if self.cog._get_spouse(member.id):
                embed = disnake.Embed(color=disnake.Color.red(), title="Target Married", description="That user is already married.")
                await interaction.followup.send(embed=embed, ephemeral=True)
                return

            self.cog._cleanup_pending()
            self.cog.pending[(interaction.user.id, member.id)] = time.time()

            embed = disnake.Embed(
                color=disnake.Color.green(),
                title="Proposal Sent",
                description=f"💍 {member.mention}, {interaction.user.mention} has proposed to you!\n\nUse !check_proposals to accept or decline."
            )
            await interaction.followup.send(embed=embed, ephemeral=True, allowed_mentions=disnake.AllowedMentions.none())

    class ProposeModal(DiscordStyleModal):
        """Modal for proposing to a user."""
        user_id = disnake.ui.TextInput(label="User ID or Mention", placeholder="Enter user ID or @mention", required=True)

        def __init__(self, cog: "Marriage"):
            super().__init__(title="Propose Marriage")
            self.cog = cog

        async def on_submit(self, interaction:
            disnake.Interaction):
            await interaction.response.defer(ephemeral=True)
            user_input = self.user_id.value.strip()
            target_id = None

            if user_input.startswith("<@") and user_input.endswith(">"):
                try:
                    target_id = int(user_input[2:-1].replace("!", ""))
                except ValueError:
                    pass
            else:
                try:
                    target_id = int(user_input)
                except ValueError:
                    pass

            if not target_id:
                embed = disnake.Embed(color=disnake.Color.red(), title="Invalid Input", description="Please provide a valid user ID or @mention.")
                await interaction.followup.send(embed=embed, ephemeral=True)
                return

            try:
                member = await interaction.guild.fetch_member(target_id)
            except disnake.NotFound:
                embed = disnake.Embed(color=disnake.Color.red(), title="User Not Found", description="That user is not in this server.")
                await interaction.followup.send(embed=embed, ephemeral=True)
                return

            if member.bot:
                embed = disnake.Embed(color=disnake.Color.red(), title="Invalid Target", description="You cannot marry a bot.")
                await interaction.followup.send(embed=embed, ephemeral=True)
                return
            if member.id == interaction.user.id:
                embed = disnake.Embed(color=disnake.Color.red(), title="Invalid Target", description="You cannot marry yourself.")
                await interaction.followup.send(embed=embed, ephemeral=True)
                return

            if self.cog._get_spouse(interaction.user.id):
                embed = disnake.Embed(color=disnake.Color.red(), title="Already Married", description="You are already married. Divorce first.")
                await interaction.followup.send(embed=embed, ephemeral=True)
                return
            if self.cog._get_spouse(member.id):
                embed = disnake.Embed(color=disnake.Color.red(), title="Target Married", description="That user is already married.")
                await interaction.followup.send(embed=embed, ephemeral=True)
                return

            self.cog._cleanup_pending()
            self.cog.pending[(interaction.user.id, member.id)] = time.time()

            embed = disnake.Embed(
                color=disnake.Color.green(),
                title="Proposal Sent",
                description=f"💍 {member.mention}, {interaction.user.mention} has proposed to you!\n\nUse !check_proposals to accept or decline."
            )
            await interaction.followup.send(embed=embed, ephemeral=True, allowed_mentions=disnake.AllowedMentions.none())

    class ProposalResponseView(View):
        def __init__(self, cog: "Marriage", proposer_id: int, target_id: int):
            super().__init__(timeout=300)
            self.cog = cog
            self.proposer_id = proposer_id
            self.target_id = target_id

        @disnake.ui.button(label="Accept", style=disnake.ButtonStyle.green, emoji="✅")
        async def accept(self, button: disnake.ui.Button, interaction: disnake.Interaction):
            if interaction.user.id != self.target_id:
                await interaction.response.defer(ephemeral=True)
                embed = disnake.Embed(color=disnake.Color.red(), title="Not For You", description="This proposal is not for you.")
                await interaction.followup.send(embed=embed, ephemeral=True)
                return

            await interaction.response.defer(ephemeral=True)

            if self.cog._get_spouse(self.proposer_id) or self.cog._get_spouse(self.target_id):
                embed = disnake.Embed(color=disnake.Color.red(), title="Already Married", description="One of you is already married.")
                await interaction.followup.send(embed=embed, ephemeral=True)
                self.cog.pending.pop((self.proposer_id, self.target_id), None)
                return

            self.cog._set_marriage(self.proposer_id, self.target_id)
            self.cog.pending.pop((self.proposer_id, self.target_id), None)

            embed = disnake.Embed(
                color=disnake.Color.green(),
                title="Married! 🎉",
                description=f"<@{self.target_id}> and <@{self.proposer_id}> are now married!"
            )
            await interaction.followup.send(embed=embed, ephemeral=True, allowed_mentions=disnake.AllowedMentions.none())
            self.stop()

        @disnake.ui.button(label="Decline", style=disnake.ButtonStyle.red, emoji="❌")
        async def decline(self, button: disnake.ui.Button, interaction: disnake.Interaction):
            if interaction.user.id != self.target_id:
                await interaction.response.defer(ephemeral=True)
                embed = disnake.Embed(color=disnake.Color.red(), title="Not For You", description="This proposal is not for you.")
                await interaction.followup.send(embed=embed, ephemeral=True)
                return

            await interaction.response.defer(ephemeral=True)
            self.cog.pending.pop((self.proposer_id, self.target_id), None)
            embed = disnake.Embed(
                color=disnake.Color.red(),
                title="Proposal Declined",
                description=f"<@{self.target_id}> declined <@{self.proposer_id}>'s proposal."
            )
            await interaction.followup.send(embed=embed, ephemeral=True, allowed_mentions=disnake.AllowedMentions.none())
            self.stop()

    class AdoptChoiceView(View):
        """View for choosing between User ID or User Selector for adoption proposal."""
        def __init__(self, cog: "Marriage"):
            super().__init__(timeout=60)
            self.cog = cog

        @disnake.ui.button(label="Enter User ID", style=disnake.ButtonStyle.blurple, emoji="🔢")
        async def use_id(self, button: disnake.ui.Button, interaction: disnake.Interaction):
            modal = Marriage.AdoptModal(self.cog)
            await interaction.response.send_modal(modal)
            self.stop()

        @disnake.ui.button(label="Select from Server", style=disnake.ButtonStyle.green, emoji="👥")
        async def use_selector(self, button: disnake.ui.Button, interaction: disnake.Interaction):
            view = Marriage.AdoptUserSelectorView(self.cog)
            embed = disnake.Embed(color=disnake.Color.blurple(), title="Select User", description="Choose a user to adopt:")
            await interaction.response.send_message(embed=embed, view=view, ephemeral=True)
            self.stop()

    class AdoptUserSelectorView(View):
        """View with user selector for adoption proposal."""
        def __init__(self, cog: "Marriage"):
            super().__init__(timeout=60)
            self.cog = cog
            self.add_item(Marriage.AdoptUserSelect(cog))

    class AdoptUserSelect(disnake.ui.UserSelect):
        """User select for adoption proposal."""
        def __init__(self, cog: "Marriage"):
            super().__init__(placeholder="Select a user to adopt", min_values=1, max_values=1)
            self.cog = cog

        async def callback(self, interaction:
            disnake.Interaction):
            await interaction.response.defer(ephemeral=True)
            member = self.values[0]

            if member.bot:
                embed = disnake.Embed(color=disnake.Color.red(), title="Invalid Target", description="You cannot adopt a bot.")
                await interaction.followup.send(embed=embed, ephemeral=True)
                return
            if member.id == interaction.user.id:
                embed = disnake.Embed(color=disnake.Color.red(), title="Invalid Target", description="You cannot adopt yourself.")
                await interaction.followup.send(embed=embed, ephemeral=True)
                return

            if self.cog._get_parent(member.id):
                embed = disnake.Embed(color=disnake.Color.red(), title="Already Adopted", description="That user is already adopted.")
                await interaction.followup.send(embed=embed, ephemeral=True)
                return
            if self.cog._get_spouse(member.id) == interaction.user.id:
                embed = disnake.Embed(color=disnake.Color.red(), title="Invalid Adoption", description="You cannot adopt your spouse.")
                await interaction.followup.send(embed=embed, ephemeral=True)
                return

            self.cog._cleanup_pending()
            self.cog.pending_adopt[(interaction.user.id, member.id)] = time.time()

            embed = disnake.Embed(
                color=disnake.Color.green(),
                title="Adoption Proposal Sent",
                description=f"🍼 {member.mention}, {interaction.user.mention} wants to adopt you!\n\nUse !check_proposals to accept or decline."
            )
            await interaction.followup.send(embed=embed, ephemeral=True, allowed_mentions=disnake.AllowedMentions.none())

    class AdoptModal(DiscordStyleModal):
        """Modal for proposing adoption."""
        user_id = disnake.ui.TextInput(label="User ID or Mention", placeholder="Enter user ID or @mention", required=True)

        def __init__(self, cog: "Marriage"):
            super().__init__(title="Propose Adoption")
            self.cog = cog

        async def on_submit(self, interaction:
            disnake.Interaction):
            await interaction.response.defer(ephemeral=True)
            user_input = self.user_id.value.strip()
            target_id = None

            if user_input.startswith("<@") and user_input.endswith(">"):
                try:
                    target_id = int(user_input[2:-1].replace("!", ""))
                except ValueError:
                    pass
            else:
                try:
                    target_id = int(user_input)
                except ValueError:
                    pass

            if not target_id:
                embed = disnake.Embed(color=disnake.Color.red(), title="Invalid Input", description="Please provide a valid user ID or @mention.")
                await interaction.followup.send(embed=embed, ephemeral=True)
                return

            try:
                member = await interaction.guild.fetch_member(target_id)
            except disnake.NotFound:
                embed = disnake.Embed(color=disnake.Color.red(), title="User Not Found", description="That user is not in this server.")
                await interaction.followup.send(embed=embed, ephemeral=True)
                return

            if member.bot:
                embed = disnake.Embed(color=disnake.Color.red(), title="Invalid Target", description="You cannot adopt a bot.")
                await interaction.followup.send(embed=embed, ephemeral=True)
                return
            if member.id == interaction.user.id:
                embed = disnake.Embed(color=disnake.Color.red(), title="Invalid Target", description="You cannot adopt yourself.")
                await interaction.followup.send(embed=embed, ephemeral=True)
                return

            if self.cog._get_parent(member.id):
                embed = disnake.Embed(color=disnake.Color.red(), title="Already Adopted", description="That user is already adopted.")
                await interaction.followup.send(embed=embed, ephemeral=True)
                return
            if self.cog._get_spouse(member.id) == interaction.user.id:
                embed = disnake.Embed(color=disnake.Color.red(), title="Invalid Adoption", description="You cannot adopt your spouse.")
                await interaction.followup.send(embed=embed, ephemeral=True)
                return

            self.cog._cleanup_pending()
            self.cog.pending_adopt[(interaction.user.id, member.id)] = time.time()

            embed = disnake.Embed(
                color=disnake.Color.green(),
                title="Adoption Proposal Sent",
                description=f"🍼 {member.mention}, {interaction.user.mention} wants to adopt you!\n\nUse !check_proposals to accept or decline."
            )
            await interaction.followup.send(embed=embed, ephemeral=True, allowed_mentions=disnake.AllowedMentions.none())

    class AdoptionResponseView(View):
        def __init__(self, cog: "Marriage", parent_id: int, child_id: int):
            super().__init__(timeout=300)
            self.cog = cog
            self.parent_id = parent_id
            self.child_id = child_id

        @disnake.ui.button(label="Accept", style=disnake.ButtonStyle.green, emoji="✅")
        async def accept(self, button: disnake.ui.Button, interaction: disnake.Interaction):
            if interaction.user.id != self.child_id:
                await interaction.response.defer(ephemeral=True)
                embed = disnake.Embed(color=disnake.Color.red(), title="Not For You", description="This adoption request is not for you.")
                await interaction.followup.send(embed=embed, ephemeral=True)
                return

            await interaction.response.defer(ephemeral=True)

            if self.cog._get_parent(self.child_id):
                embed = disnake.Embed(color=disnake.Color.red(), title="Already Adopted", description="You are already adopted.")
                await interaction.followup.send(embed=embed, ephemeral=True)
                self.cog.pending_adopt.pop((self.parent_id, self.child_id), None)
                return

            self.cog._add_adoption(self.parent_id, self.child_id)
            self.cog.pending_adopt.pop((self.parent_id, self.child_id), None)

            embed = disnake.Embed(
                color=disnake.Color.green(),
                title="Adopted! 🎉",
                description=f"<@{self.parent_id}> has adopted <@{self.child_id}>!"
            )
            await interaction.followup.send(embed=embed, ephemeral=True, allowed_mentions=disnake.AllowedMentions.none())
            self.stop()

        @disnake.ui.button(label="Decline", style=disnake.ButtonStyle.red, emoji="❌")
        async def decline(self, button: disnake.ui.Button, interaction: disnake.Interaction):
            if interaction.user.id != self.child_id:
                await interaction.response.defer(ephemeral=True)
                embed = disnake.Embed(color=disnake.Color.red(), title="Not For You", description="This adoption request is not for you.")
                await interaction.followup.send(embed=embed, ephemeral=True)
                return

            await interaction.response.defer(ephemeral=True)
            self.cog.pending_adopt.pop((self.parent_id, self.child_id), None)
            embed = disnake.Embed(
                color=disnake.Color.red(),
                title="Adoption Declined",
                description=f"<@{self.child_id}> declined <@{self.parent_id}>'s adoption proposal."
            )
            await interaction.followup.send(embed=embed, ephemeral=True, allowed_mentions=disnake.AllowedMentions.none())
            self.stop()

    @commands.command(name="marry", description="Propose marriage to a user.")
    async def marry(self, ctx, member:
        disnake.Member = None):
        """Quick marry command - propose to mentioned user or open choice view."""
        if member is None:
            # No member mentioned, show choice view
            view = self.ProposeChoiceView(self)
            embed = disnake.Embed(color=disnake.Color.blurple(), title="Propose Marriage", description="Choose how you want to select a user:")
            await ctx.send(embed=embed, view=view)
            return
        
        # Member was mentioned, proceed with proposal
        if member.bot:
            embed = disnake.Embed(color=disnake.Color.red(), title="Invalid Target", description="You cannot marry a bot.")
            await ctx.send(embed=embed)
            return
        if member.id == ctx.author.id:
            embed = disnake.Embed(color=disnake.Color.red(), title="Invalid Target", description="You cannot marry yourself.")
            await ctx.send(embed=embed)
            return

        if self._get_spouse(ctx.author.id):
            embed = disnake.Embed(color=disnake.Color.red(), title="Already Married", description="You are already married. Divorce first.")
            await ctx.send(embed=embed)
            return
        if self._get_spouse(member.id):
            embed = disnake.Embed(color=disnake.Color.red(), title="Target Married", description="That user is already married.")
            await ctx.send(embed=embed)
            return

        self._cleanup_pending()
        self.pending[(ctx.author.id, member.id)] = time.time()

        embed = disnake.Embed(
            color=disnake.Color.green(),
            title="Proposal Sent",
            description=f"💍 {member.mention}, {ctx.author.mention} has proposed to you!\n\nUse !check proposals to accept or decline."
        )
        await ctx.send(embed=embed, allowed_mentions=disnake.AllowedMentions.none())

    @commands.slash_command(
        name="marriage",
        description="Marriages, adoptions, and relationships (user-installable).",
        install_types=disnake.ApplicationInstallTypes.all(),
        contexts=disnake.InteractionContextTypes(guild=True, bot_dm=True, private_channel=True),
    )
    async def marriage_user(self, inter: disnake.ApplicationCommandInteraction):
        pass

    @marriage_user.sub_command(name="marry", description="Propose marriage to a user.")
    async def marry_user(self, inter, member:
        disnake.User = None):
        """Quick marry command - propose to mentioned user or open choice view."""
        if member is None:
            # No member mentioned, show choice view
            view = self.ProposeChoiceView(self)
            embed = disnake.Embed(color=disnake.Color.blurple(), title="Propose Marriage", description="Choose how you want to select a user:")
            await inter.send(embed=embed, view=view)
            return
        
        # Member was mentioned, proceed with proposal
        if member.bot:
            embed = disnake.Embed(color=disnake.Color.red(), title="Invalid Target", description="You cannot marry a bot.")
            await inter.send(embed=embed)
            return
        if member.id == inter.author.id:
            embed = disnake.Embed(color=disnake.Color.red(), title="Invalid Target", description="You cannot marry yourself.")
            await inter.send(embed=embed)
            return

        if self._get_spouse(inter.author.id):
            embed = disnake.Embed(color=disnake.Color.red(), title="Already Married", description="You are already married. Divorce first.")
            await inter.send(embed=embed)
            return
        if self._get_spouse(member.id):
            embed = disnake.Embed(color=disnake.Color.red(), title="Target Married", description="That user is already married.")
            await inter.send(embed=embed)
            return

        self._cleanup_pending()
        self.pending[(inter.author.id, member.id)] = time.time()

        embed = disnake.Embed(
            color=disnake.Color.green(),
            title="Proposal Sent",
            description=f"💍 {member.mention}, {inter.author.mention} has proposed to you!\n\nUse !check proposals to accept or decline."
        )
        await inter.send(embed=embed, allowed_mentions=disnake.AllowedMentions.none())

    @commands.command(name="adopt", description="Propose adoption to a user.")
    async def adopt(self, ctx, member:
        disnake.Member = None):
        """Quick adopt command - propose to mentioned user or open choice view."""
        if member is None:
            # No member mentioned, show choice view
            view = self.AdoptChoiceView(self)
            embed = disnake.Embed(color=disnake.Color.blurple(), title="Propose Adoption", description="Choose how you want to select a user:")
            await ctx.send(embed=embed, view=view)
            return
        
        # Member was mentioned, proceed with adoption proposal
        if member.bot:
            embed = disnake.Embed(color=disnake.Color.red(), title="Invalid Target", description="You cannot adopt a bot.")
            await ctx.send(embed=embed)
            return
        if member.id == ctx.author.id:
            embed = disnake.Embed(color=disnake.Color.red(), title="Invalid Target", description="You cannot adopt yourself.")
            await ctx.send(embed=embed)
            return

        if self._get_parent(member.id):
            embed = disnake.Embed(color=disnake.Color.red(), title="Already Adopted", description="That user is already adopted.")
            await ctx.send(embed=embed)
            return
        if self._get_spouse(member.id) == ctx.author.id:
            embed = disnake.Embed(color=disnake.Color.red(), title="Invalid Adoption", description="You cannot adopt your spouse.")
            await ctx.send(embed=embed)
            return

        self._cleanup_pending()
        self.pending_adopt[(ctx.author.id, member.id)] = time.time()

        embed = disnake.Embed(
            color=disnake.Color.green(),
            title="Adoption Proposal Sent",
            description=f"🍼 {member.mention}, {ctx.author.mention} wants to adopt you!\n\nUse !check proposals to accept or decline."
        )
        await ctx.send(embed=embed, allowed_mentions=disnake.AllowedMentions.none())

    @marriage_user.sub_command(name="adopt", description="Propose adoption to a user.")
    async def adopt_user(self, inter, member:
        disnake.User = None):
        """Quick adopt command - propose to mentioned user or open choice view."""
        if member is None:
            # No member mentioned, show choice view
            view = self.AdoptChoiceView(self)
            embed = disnake.Embed(color=disnake.Color.blurple(), title="Propose Adoption", description="Choose how you want to select a user:")
            await inter.send(embed=embed, view=view)
            return
        
        # Member was mentioned, proceed with adoption proposal
        if member.bot:
            embed = disnake.Embed(color=disnake.Color.red(), title="Invalid Target", description="You cannot adopt a bot.")
            await inter.send(embed=embed)
            return
        if member.id == inter.author.id:
            embed = disnake.Embed(color=disnake.Color.red(), title="Invalid Target", description="You cannot adopt yourself.")
            await inter.send(embed=embed)
            return

        if self._get_parent(member.id):
            embed = disnake.Embed(color=disnake.Color.red(), title="Already Adopted", description="That user is already adopted.")
            await inter.send(embed=embed)
            return
        if self._get_spouse(member.id) == inter.author.id:
            embed = disnake.Embed(color=disnake.Color.red(), title="Invalid Adoption", description="You cannot adopt your spouse.")
            await inter.send(embed=embed)
            return

        self._cleanup_pending()
        self.pending_adopt[(inter.author.id, member.id)] = time.time()

        embed = disnake.Embed(
            color=disnake.Color.green(),
            title="Adoption Proposal Sent",
            description=f"🍼 {member.mention}, {inter.author.mention} wants to adopt you!\n\nUse !check proposals to accept or decline."
        )
        await inter.send(embed=embed, allowed_mentions=disnake.AllowedMentions.none())

    @commands.command(name="relationships", description="Open the relationships dashboard.")
    async def relationships(self, ctx):
        """Main dashboard command."""
        embed = disnake.Embed(
            color=disnake.Color.purple(),
            title="💕 Relationships Dashboard",
            description="Manage your marriage and family relationships here!"
        )
        embed.add_field(name="💍 Marriage", value="View your spouse, divorce, or view all couples.", inline=False)
        embed.add_field(name="👪 Family", value="View your family tree (parents and children).", inline=False)
        embed.add_field(name="🍼 Adoption", value="Propose to adopt or manage your children.", inline=False)

        view = self.MainDashboardView(self, ctx.author.id)
        propose_button = disnake.ui.Button(label="Propose Marriage", style=disnake.ButtonStyle.green, emoji="💍")
        propose_button.callback = self._propose_callback
        propose_button.cog = self
        view.add_item(propose_button)

        adopt_button = disnake.ui.Button(label="Propose Adoption", style=disnake.ButtonStyle.green, emoji="🍼")
        adopt_button.callback = self._adopt_callback
        adopt_button.cog = self
        view.add_item(adopt_button)

        await ctx.send(embed=embed, view=view)

    async def _propose_callback(self, interaction:
        disnake.Interaction):
        """Callback for propose button."""
        view = self.ProposeChoiceView(self)
        embed = disnake.Embed(color=disnake.Color.blurple(), title="Propose Marriage", description="Choose how you want to select a user:")
        await interaction.response.send_message(embed=embed, view=view, ephemeral=True)

    async def _adopt_callback(self, interaction:
        disnake.Interaction):
        """Callback for adopt button."""
        view = self.AdoptChoiceView(self)
        embed = disnake.Embed(color=disnake.Color.blurple(), title="Propose Adoption", description="Choose how you want to select a user:")
        await interaction.response.send_message(embed=embed, view=view, ephemeral=True)

    @marriage_user.sub_command(name="relationships", description="Open the relationships dashboard.")
    async def relationships_user(self, inter):
        """Main dashboard command."""
        embed = disnake.Embed(
            color=disnake.Color.purple(),
            title="💕 Relationships Dashboard",
            description="Manage your marriage and family relationships here!"
        )
        embed.add_field(name="💍 Marriage", value="View your spouse, divorce, or view all couples.", inline=False)
        embed.add_field(name="👪 Family", value="View your family tree (parents and children).", inline=False)
        embed.add_field(name="🍼 Adoption", value="Propose to adopt or manage your children.", inline=False)

        view = self.MainDashboardView(self, inter.author.id)
        propose_button = disnake.ui.Button(label="Propose Marriage", style=disnake.ButtonStyle.green, emoji="💍")
        propose_button.callback = self._propose_callback
        propose_button.cog = self
        view.add_item(propose_button)

        adopt_button = disnake.ui.Button(label="Propose Adoption", style=disnake.ButtonStyle.green, emoji="🍼")
        adopt_button.callback = self._adopt_callback
        adopt_button.cog = self
        view.add_item(adopt_button)

        await inter.send(embed=embed, view=view)

    async def _propose_callback(self, interaction:
        disnake.Interaction):
        """Callback for propose button."""
        view = self.ProposeChoiceView(self)
        embed = disnake.Embed(color=disnake.Color.blurple(), title="Propose Marriage", description="Choose how you want to select a user:")
        await interaction.response.send_message(embed=embed, view=view, ephemeral=True)

    async def _adopt_callback(self, interaction:
        disnake.Interaction):
        """Callback for adopt button."""
        view = self.AdoptChoiceView(self)
        embed = disnake.Embed(color=disnake.Color.blurple(), title="Propose Adoption", description="Choose how you want to select a user:")
        await interaction.response.send_message(embed=embed, view=view, ephemeral=True)

    @commands.command(name="check", aliases=["check_proposals", "checkproposals"], description="Check your pending proposals (marriage & adoption).")
    async def check_proposals(self, ctx):
        """Display pending proposals as interactive messages."""
        self._cleanup_pending()

        marriage_proposals = []
        for (pid, tid), ts in list(self.pending.items()):
            if tid == ctx.author.id:
                marriage_proposals.append((pid, ts))

        adoption_proposals = []
        for (pid, cid), ts in list(self.pending_adopt.items()):
            if cid == ctx.author.id:
                adoption_proposals.append((pid, ts))

        if not marriage_proposals and not adoption_proposals:
            embed = disnake.Embed(color=disnake.Color.yellow(), title="No Pending Proposals", description="You have no pending proposals.")
            await ctx.send(embed=embed)
            return

        # Create a unified view with all proposals
        if marriage_proposals or adoption_proposals:
            embed = disnake.Embed(
                color=disnake.Color.purple(),
                title="💌 Your Pending Proposals",
                description="Review your pending proposals below and choose to accept or decline them."
            )
            
            if marriage_proposals:
                proposal_list = "\n".join([f"💍 **Marriage** from <@{pid}>" for pid, _ in marriage_proposals])
                embed.add_field(name="Marriage Proposals", value=proposal_list, inline=False)
            
            if adoption_proposals:
                adoption_list = "\n".join([f"🍼 **Adoption** from <@{pid}>" for pid, _ in adoption_proposals])
                embed.add_field(name="Adoption Proposals", value=adoption_list, inline=False)
            
            view = self.ProposalManagerView(self, ctx.author.id, marriage_proposals, adoption_proposals)
            await ctx.send(embed=embed, view=view, allowed_mentions=disnake.AllowedMentions.none())

    class ProposalManagerView(View):
        """Unified view for managing all proposals with dropdown selectors."""
        def __init__(self, cog: "Marriage", user_id: int, marriage_proposals: list, adoption_proposals: list):
            super().__init__(timeout=300)
            self.cog = cog
            self.user_id = user_id
            self.marriage_proposals = marriage_proposals
            self.adoption_proposals = adoption_proposals
            
            # Add marriage proposal selector if there are any
            if marriage_proposals:
                self.add_item(Marriage.MarriageProposalSelect(cog, user_id, marriage_proposals))
            
            # Add adoption proposal selector if there are any
            if adoption_proposals:
                self.add_item(Marriage.AdoptionProposalSelect(cog, user_id, adoption_proposals))

    class MarriageProposalSelect(disnake.ui.Select):
        """Dropdown to select and manage marriage proposals."""
        def __init__(self, cog: "Marriage", user_id: int, proposals: list):
            self.cog = cog
            self.user_id = user_id
            self.proposals = {pid: ts for pid, ts in proposals}
            
            options = []
            for i, (pid, ts) in enumerate(proposals[:25], 1):  # disnake limit of 25 options
                options.append(
                    disnake.SelectOption(
                        label=f"Marriage from User {pid}",
                        value=str(pid),
                        description=f"Proposal #{i}",
                        emoji="💍"
                    )
                )
            
            super().__init__(
                placeholder="Select a marriage proposal to respond to...",
                options=options,
                min_values=1,
                max_values=1
            )

        async def callback(self, interaction:
            disnake.Interaction):
            if interaction.user.id != self.user_id:
                await interaction.response.send_message("❌ These proposals are not for you.", ephemeral=True)
                return
            
            proposer_id = int(self.values[0])
            view = Marriage.ProposalResponseView(self.cog, proposer_id, self.user_id)
            
            embed = disnake.Embed(
                color=disnake.Color.green(),
                title="💍 Marriage Proposal",
                description=f"<@{proposer_id}> has proposed to you!\n\nWhat would you like to do?"
            )
            await interaction.response.send_message(embed=embed, view=view, ephemeral=True, allowed_mentions=disnake.AllowedMentions.none())

    class AdoptionProposalSelect(disnake.ui.Select):
        """Dropdown to select and manage adoption proposals."""
        def __init__(self, cog: "Marriage", user_id: int, proposals: list):
            self.cog = cog
            self.user_id = user_id
            self.proposals = {pid: ts for pid, ts in proposals}
            
            options = []
            for i, (pid, ts) in enumerate(proposals[:25], 1):  # disnake limit of 25 options
                options.append(
                    disnake.SelectOption(
                        label=f"Adoption from User {pid}",
                        value=str(pid),
                        description=f"Proposal #{i}",
                        emoji="🍼"
                    )
                )
            
            super().__init__(
                placeholder="Select an adoption proposal to respond to...",
                options=options,
                min_values=1,
                max_values=1
            )

        async def callback(self, interaction:
            disnake.Interaction):
            if interaction.user.id != self.user_id:
                await interaction.response.send_message("❌ These proposals are not for you.", ephemeral=True)
                return
            
            parent_id = int(self.values[0])
            view = Marriage.AdoptionResponseView(self.cog, parent_id, self.user_id)
            
            embed = disnake.Embed(
                color=disnake.Color.green(),
                title="🍼 Adoption Proposal",
                description=f"<@{parent_id}> wants to adopt you!\n\nWhat would you like to do?"
            )
            await interaction.response.send_message(embed=embed, view=view, ephemeral=True, allowed_mentions=disnake.AllowedMentions.none())


    # --------------- Wedding Commands ---------------
    
    @marriage_user.sub_command(name="check", description="Check your pending proposals (marriage & adoption).")
    async def check_proposals_user(self, inter):
        """Display pending proposals as interactive messages."""
        self._cleanup_pending()

        marriage_proposals = []
        for (pid, tid), ts in list(self.pending.items()):
            if tid == inter.author.id:
                marriage_proposals.append((pid, ts))

        adoption_proposals = []
        for (pid, cid), ts in list(self.pending_adopt.items()):
            if cid == inter.author.id:
                adoption_proposals.append((pid, ts))

        if not marriage_proposals and not adoption_proposals:
            embed = disnake.Embed(color=disnake.Color.yellow(), title="No Pending Proposals", description="You have no pending proposals.")
            await inter.send(embed=embed)
            return

        # Create a unified view with all proposals
        if marriage_proposals or adoption_proposals:
            embed = disnake.Embed(
                color=disnake.Color.purple(),
                title="💌 Your Pending Proposals",
                description="Review your pending proposals below and choose to accept or decline them."
            )
            
            if marriage_proposals:
                proposal_list = "\n".join([f"💍 **Marriage** from <@{pid}>" for pid, _ in marriage_proposals])
                embed.add_field(name="Marriage Proposals", value=proposal_list, inline=False)
            
            if adoption_proposals:
                adoption_list = "\n".join([f"🍼 **Adoption** from <@{pid}>" for pid, _ in adoption_proposals])
                embed.add_field(name="Adoption Proposals", value=adoption_list, inline=False)
            
            view = self.ProposalManagerView(self, inter.author.id, marriage_proposals, adoption_proposals)
            await inter.send(embed=embed, view=view, allowed_mentions=disnake.AllowedMentions.none())

    class ProposalManagerView(View):
        """Unified view for managing all proposals with dropdown selectors."""
        def __init__(self, cog: "Marriage", user_id: int, marriage_proposals: list, adoption_proposals: list):
            super().__init__(timeout=300)
            self.cog = cog
            self.user_id = user_id
            self.marriage_proposals = marriage_proposals
            self.adoption_proposals = adoption_proposals
            
            # Add marriage proposal selector if there are any
            if marriage_proposals:
                self.add_item(Marriage.MarriageProposalSelect(cog, user_id, marriage_proposals))
            
            # Add adoption proposal selector if there are any
            if adoption_proposals:
                self.add_item(Marriage.AdoptionProposalSelect(cog, user_id, adoption_proposals))

    class MarriageProposalSelect(disnake.ui.Select):
        """Dropdown to select and manage marriage proposals."""
        def __init__(self, cog: "Marriage", user_id: int, proposals: list):
            self.cog = cog
            self.user_id = user_id
            self.proposals = {pid: ts for pid, ts in proposals}
            
            options = []
            for i, (pid, ts) in enumerate(proposals[:25], 1):  # disnake limit of 25 options
                options.append(
                    disnake.SelectOption(
                        label=f"Marriage from User {pid}",
                        value=str(pid),
                        description=f"Proposal #{i}",
                        emoji="💍"
                    )
                )
            
            super().__init__(
                placeholder="Select a marriage proposal to respond to...",
                options=options,
                min_values=1,
                max_values=1
            )

        async def callback(self, interaction:
            disnake.Interaction):
            if interaction.user.id != self.user_id:
                await interaction.response.send_message("❌ These proposals are not for you.", ephemeral=True)
                return
            
            proposer_id = int(self.values[0])
            view = Marriage.ProposalResponseView(self.cog, proposer_id, self.user_id)
            
            embed = disnake.Embed(
                color=disnake.Color.green(),
                title="💍 Marriage Proposal",
                description=f"<@{proposer_id}> has proposed to you!\n\nWhat would you like to do?"
            )
            await interaction.response.send_message(embed=embed, view=view, ephemeral=True, allowed_mentions=disnake.AllowedMentions.none())

    class AdoptionProposalSelect(disnake.ui.Select):
        """Dropdown to select and manage adoption proposals."""
        def __init__(self, cog: "Marriage", user_id: int, proposals: list):
            self.cog = cog
            self.user_id = user_id
            self.proposals = {pid: ts for pid, ts in proposals}
            
            options = []
            for i, (pid, ts) in enumerate(proposals[:25], 1):  # disnake limit of 25 options
                options.append(
                    disnake.SelectOption(
                        label=f"Adoption from User {pid}",
                        value=str(pid),
                        description=f"Proposal #{i}",
                        emoji="🍼"
                    )
                )
            
            super().__init__(
                placeholder="Select an adoption proposal to respond to...",
                options=options,
                min_values=1,
                max_values=1
            )

        async def callback(self, interaction:
            disnake.Interaction):
            if interaction.user.id != self.user_id:
                await interaction.response.send_message("❌ These proposals are not for you.", ephemeral=True)
                return
            
            parent_id = int(self.values[0])
            view = Marriage.AdoptionResponseView(self.cog, parent_id, self.user_id)
            
            embed = disnake.Embed(
                color=disnake.Color.green(),
                title="🍼 Adoption Proposal",
                description=f"<@{parent_id}> wants to adopt you!\n\nWhat would you like to do?"
            )
            await interaction.response.send_message(embed=embed, view=view, ephemeral=True, allowed_mentions=disnake.AllowedMentions.none())


    # --------------- Wedding Commands ---------------
    
    @commands.command(name="wed", aliases=["wedding"], description="Have a wedding ceremony with your spouse.")
    async def wedding(self, ctx):
        """Have a wedding ceremony with your spouse."""
        spouse = self._get_spouse(ctx.author.id)
        if not spouse:
            embed = disnake.Embed(
                color=disnake.Color.red(),
                title="💍 No Spouse",
                description="You need to be married to have a wedding ceremony!"
            )
            await ctx.send(embed=embed)
            return
        
        spouse_user = self.bot.get_user(spouse)
        if not spouse_user:
            embed = disnake.Embed(
                color=disnake.Color.red(),
                title="❌ Error",
                description="Could not find your spouse."
            )
            await ctx.send(embed=embed)
            return
        
        embed = disnake.Embed(
            color=disnake.Color.gold(),
            title="💍 Wedding Ceremony",
            description=f"**{ctx.author.mention}** and **{spouse_user.mention}** are now officially married!",
            timestamp=datetime.utcnow()
        )
        embed.set_image(url="https://media.giphy.com/media/3o7btPCcdNniyf0ArS/giphy.gif")
        embed.add_field(name="💕", value="May you have a long and happy life together!", inline=False)
        
        await ctx.send(embed=embed)
    
    @marriage_user.sub_command(name="wed", description="Have a wedding ceremony with your spouse.")
    async def wedding_user(self, inter):
        """Have a wedding ceremony with your spouse."""
        spouse = self._get_spouse(inter.author.id)
        if not spouse:
            embed = disnake.Embed(
                color=disnake.Color.red(),
                title="💍 No Spouse",
                description="You need to be married to have a wedding ceremony!"
            )
            await inter.send(embed=embed)
            return
        
        spouse_user = self.bot.get_user(spouse)
        if not spouse_user:
            embed = disnake.Embed(
                color=disnake.Color.red(),
                title="❌ Error",
                description="Could not find your spouse."
            )
            await inter.send(embed=embed)
            return
        
        embed = disnake.Embed(
            color=disnake.Color.gold(),
            title="💍 Wedding Ceremony",
            description=f"**{inter.author.mention}** and **{spouse_user.mention}** are now officially married!",
            timestamp=datetime.utcnow()
        )
        embed.set_image(url="https://media.giphy.com/media/3o7btPCcdNniyf0ArS/giphy.gif")
        embed.add_field(name="💕", value="May you have a long and happy life together!", inline=False)
        
        await inter.send(embed=embed)
    
    @commands.command(name="ring", aliases=["marryring"], description="Exchange wedding rings with your spouse.")
    async def ring(self, ctx):
        """Exchange wedding rings with your spouse."""
        spouse = self._get_spouse(ctx.author.id)
        if not spouse:
            embed = disnake.Embed(
                color=disnake.Color.red(),
                title="💍 No Spouse",
                description="You need to be married to exchange rings!"
            )
            await ctx.send(embed=embed)
            return
        
        spouse_user = self.bot.get_user(spouse)
        
        embed = disnake.Embed(
            color=disnake.Color.gold(),
            title="💍 Wedding Rings",
            description=f"💍 **{ctx.author.name}** gives a wedding ring to **{spouse_user.name}** 💍",
            timestamp=datetime.utcnow()
        )
        embed.set_image(url="https://media.giphy.com/media/l0MYt5jPR6QX5pnqM/giphy.gif")
        
        await ctx.send(embed=embed)
    
    @marriage_user.sub_command(name="ring", description="Exchange wedding rings with your spouse.")
    async def ring_user(self, inter):
        """Exchange wedding rings with your spouse."""
        spouse = self._get_spouse(inter.author.id)
        if not spouse:
            embed = disnake.Embed(
                color=disnake.Color.red(),
                title="💍 No Spouse",
                description="You need to be married to exchange rings!"
            )
            await inter.send(embed=embed)
            return
        
        spouse_user = self.bot.get_user(spouse)
        
        embed = disnake.Embed(
            color=disnake.Color.gold(),
            title="💍 Wedding Rings",
            description=f"💍 **{inter.author.name}** gives a wedding ring to **{spouse_user.name}** 💍",
            timestamp=datetime.utcnow()
        )
        embed.set_image(url="https://media.giphy.com/media/l0MYt5jPR6QX5pnqM/giphy.gif")
        
        await inter.send(embed=embed)
    
    @commands.command(name="marriage", aliases=["spouse", "marriedto"], description="View your marriage profile.")
    async def marriage_profile(self, ctx, member:
        disnake.Member = None):
        """View your or someone else's marriage profile."""
        target = member or ctx.author
        spouse_id = self._get_spouse(target.id)
        
        embed = disnake.Embed(
            color=disnake.Color.purple(),
            title=f"💍 Marriage Profile - {target.name}",
            timestamp=datetime.utcnow()
        )
        embed.set_thumbnail(url=target.display_avatar.url)
        
        if spouse_id:
            spouse_user = self.bot.get_user(spouse_id)
            spouse_name = spouse_user.name if spouse_user else f"User {spouse_id}"
            embed.add_field(name="💕 Spouse", value=f"**{spouse_name}**\n(`{spouse_id}`)", inline=True)
            embed.add_field(name="💍 Status", value="Married ✅", inline=True)
        else:
            embed.add_field(name="💕 Spouse", value="None", inline=True)
            embed.add_field(name="💍 Status", value="Single ❌", inline=True)
        
        # Family info
        parent = self._get_parent(target.id)
        children = self._get_children(target.id)
        
        if parent:
            embed.add_field(name="👨‍👩‍👧 Parent", value=f"<@{parent}>", inline=True)
        
        if children:
            child_mentions = ", ".join([f"<@{c}>" for c in children[:5]])
            if len(children) > 5:
                child_mentions += f" ... +{len(children) - 5} more"
            embed.add_field(name="👶 Children", value=child_mentions, inline=True)
        
        await ctx.send(embed=embed, allowed_mentions=disnake.AllowedMentions.none())
    
    @marriage_user.sub_command(name="profile", description="View your marriage profile.")
    async def marriage_profile_user(self, inter, member:
        disnake.User = None):
        """View your or someone else's marriage profile."""
        target = member or inter.author
        spouse_id = self._get_spouse(target.id)
        
        embed = disnake.Embed(
            color=disnake.Color.purple(),
            title=f"💍 Marriage Profile - {target.name}",
            timestamp=datetime.utcnow()
        )
        embed.set_thumbnail(url=target.display_avatar.url)
        
        if spouse_id:
            spouse_user = self.bot.get_user(spouse_id)
            spouse_name = spouse_user.name if spouse_user else f"User {spouse_id}"
            embed.add_field(name="💕 Spouse", value=f"**{spouse_name}**\n(`{spouse_id}`)", inline=True)
            embed.add_field(name="💍 Status", value="Married ✅", inline=True)
        else:
            embed.add_field(name="💕 Spouse", value="None", inline=True)
            embed.add_field(name="💍 Status", value="Single ❌", inline=True)
        
        # Family info
        parent = self._get_parent(target.id)
        children = self._get_children(target.id)
        
        if parent:
            embed.add_field(name="👨‍👩‍👧 Parent", value=f"<@{parent}>", inline=True)
        
        if children:
            child_mentions = ", ".join([f"<@{c}>" for c in children[:5]])
            if len(children) > 5:
                child_mentions += f" ... +{len(children) - 5} more"
            embed.add_field(name="👶 Children", value=child_mentions, inline=True)
        
        await inter.send(embed=embed, allowed_mentions=disnake.AllowedMentions.none())
    
    @commands.command(name="love", aliases=["lovetest"], description="Calculate love compatibility with someone.")
    async def love_calculator(self, ctx, member:
        disnake.Member):
        """Calculate love compatibility with someone."""
        if member.id == ctx.author.id:
            embed = disnake.Embed(
                color=disnake.Color.red(),
                title="❌ Error",
                description="You can't calculate love for yourself!"
            )
            await ctx.send(embed=embed)
            return
        
        # Generate pseudo-random but consistent result based on user IDs
        combined = str(ctx.author.id) + str(member.id)
        hash_val = sum(ord(c) for c in combined)
        love_percent = (hash_val % 100) + 1
        
        # Determine message based on percentage
        if love_percent >= 90:
            message = "💕 Perfect Match! 💕"
            emoji = "💕"
            color = disnake.Color.red()
        elif love_percent >= 70:
            message = "❤️ Great Match! ❤️"
            emoji = "❤️"
            color = disnake.Color.red()
        elif love_percent >= 50:
            message = "💛 Good Potential! 💛"
            emoji = "💛"
            color = disnake.Color.yellow()
        elif love_percent >= 30:
            message = "🧡 Might Need Work 🧡"
            emoji = "🧡"
            color = disnake.Color.orange()
        else:
            message = "💔 Just Friends? 💔"
            emoji = "💔"
            color = disnake.Color.greyple()
        
        embed = disnake.Embed(
            color=color,
            title=f"💘 Love Calculator {emoji}",
            description=f"**{ctx.author.name}** and **{member.name}**\n\n"
                       f"❤️ Love Compatibility: **{love_percent}%**\n\n{message}"
        )
        embed.set_thumbnail(url="https://media.giphy.com/media/l3q2XhfQ8oCkm1Ts4/giphy.gif")
        
        await ctx.send(embed=embed)
    
    @marriage_user.sub_command(name="love", description="Calculate love compatibility with someone.")
    async def love_calculator_user(self, inter, member:
        disnake.User):
        """Calculate love compatibility with someone."""
        if member.id == inter.author.id:
            embed = disnake.Embed(
                color=disnake.Color.red(),
                title="❌ Error",
                description="You can't calculate love for yourself!"
            )
            await inter.send(embed=embed)
            return
        
        # Generate pseudo-random but consistent result based on user IDs
        combined = str(inter.author.id) + str(member.id)
        hash_val = sum(ord(c) for c in combined)
        love_percent = (hash_val % 100) + 1
        
        # Determine message based on percentage
        if love_percent >= 90:
            message = "💕 Perfect Match! 💕"
            emoji = "💕"
            color = disnake.Color.red()
        elif love_percent >= 70:
            message = "❤️ Great Match! ❤️"
            emoji = "❤️"
            color = disnake.Color.red()
        elif love_percent >= 50:
            message = "💛 Good Potential! 💛"
            emoji = "💛"
            color = disnake.Color.yellow()
        elif love_percent >= 30:
            message = "🧡 Might Need Work 🧡"
            emoji = "🧡"
            color = disnake.Color.orange()
        else:
            message = "💔 Just Friends? 💔"
            emoji = "💔"
            color = disnake.Color.greyple()
        
        embed = disnake.Embed(
            color=color,
            title=f"💘 Love Calculator {emoji}",
            description=f"**{inter.author.name}** and **{member.name}**\n\n"
                       f"❤️ Love Compatibility: **{love_percent}%**\n\n{message}"
        )
        embed.set_thumbnail(url="https://media.giphy.com/media/l3q2XhfQ8oCkm1Ts4/giphy.gif")
        
        await inter.send(embed=embed)
    
    @commands.command(name="divorce", aliases=["unmarry"], description="Divorce your spouse.")
    async def divorce(self, ctx):
        """Divorce your spouse with confirmation."""
        spouse = self._get_spouse(ctx.author.id)
        if not spouse:
            embed = disnake.Embed(
                color=disnake.Color.red(),
                title="💔 Not Married",
                description="You are not married!"
            )
            await ctx.send(embed=embed)
            return
        
        spouse_user = self.bot.get_user(spouse)
        
        # Send confirmation
        embed = disnake.Embed(
            color=disnake.Color.red(),
            title="💔 Divorce Confirmation",
            description=f"Are you sure you want to divorce **{spouse_user.name if spouse_user else spouse}**?\n\n"
                       f"Type `CONFIRM DIVORCE` to proceed within 30 seconds."
        )
        await ctx.send(embed=embed)
        
        def check(m: disnake.Message):
            return m.author.id == ctx.author.id and m.channel.id == ctx.channel.id and m.content.strip().upper() == 'CONFIRM DIVORCE'
        
        try:
            await self.bot.wait_for('message', timeout=30.0, check=check)
        except asyncio.TimeoutError:
            await ctx.send("⏱️ Divorce cancelled (timeout).")
            return
        
        # Perform divorce
        self._clear_marriage(ctx.author.id, spouse)
        
        embed = disnake.Embed(
            color=disnake.Color.red(),
            title="💔 Divorced",
            description=f"You have divorced **{spouse_user.name if spouse_user else spouse}**."
        )
        await ctx.send(embed=embed)
    
    @marriage_user.sub_command(name="divorce", description="Divorce your spouse.")
    async def divorce_user(self, inter):
        """Divorce your spouse with confirmation."""
        spouse = self._get_spouse(inter.author.id)
        if not spouse:
            embed = disnake.Embed(
                color=disnake.Color.red(),
                title="💔 Not Married",
                description="You are not married!"
            )
            await inter.send(embed=embed)
            return
        
        spouse_user = self.bot.get_user(spouse)
        
        # Send confirmation
        embed = disnake.Embed(
            color=disnake.Color.red(),
            title="💔 Divorce Confirmation",
            description=f"Are you sure you want to divorce **{spouse_user.name if spouse_user else spouse}**?\n\n"
                       f"Type `CONFIRM DIVORCE` to proceed within 30 seconds."
        )
        await inter.send(embed=embed)
        
        def check(m: disnake.Message):
            return m.author.id == inter.author.id and m.channel.id == inter.channel.id and m.content.strip().upper() == 'CONFIRM DIVORCE'
        
        try:
            await self.bot.wait_for('message', timeout=30.0, check=check)
        except asyncio.TimeoutError:
            await inter.send("⏱️ Divorce cancelled (timeout).")
            return
        
        # Perform divorce
        self._clear_marriage(inter.author.id, spouse)
        
        embed = disnake.Embed(
            color=disnake.Color.red(),
            title="💔 Divorced",
            description=f"You have divorced **{spouse_user.name if spouse_user else spouse}**."
        )
        await inter.send(embed=embed)
    
    @commands.command(name="family", aliases=["tree"], description="View your family tree.")
    async def family_tree(self, ctx, member:
        disnake.Member = None):
        """View your family tree."""
        target = member or ctx.author
        
        parent = self._get_parent(target.id)
        children = self._get_children(target.id)
        spouse = self._get_spouse(target.id)
        
        embed = disnake.Embed(
            color=disnake.Color.blurple(),
            title=f"👪 Family Tree - {target.name}",
            timestamp=datetime.utcnow()
        )
        embed.set_thumbnail(url=target.display_avatar.url)
        
        # Parent
        if parent:
            parent_user = self.bot.get_user(parent)
            parent_name = parent_user.name if parent_user else f"User {parent}"
            embed.add_field(name="👨‍👩‍👧 Parent", value=f"**{parent_name}**", inline=False)
        
        # Spouse
        if spouse:
            spouse_user = self.bot.get_user(spouse)
            spouse_name = spouse_user.name if spouse_user else f"User {spouse}"
            embed.add_field(name="💍 Spouse", value=f"**{spouse_name}**", inline=False)
        
        # Children
        if children:
            child_mentions = []
            for child_id in children[:10]:
                child_user = self.bot.get_user(child_id)
                if child_user:
                    child_mentions.append(f"**{child_user.name}**")
                else:
                    child_mentions.append(f"User `{child_id}`")
            
            children_str = ", ".join(child_mentions)
            if len(children) > 10:
                children_str += f" ... +{len(children) - 10} more"
            embed.add_field(name="👶 Children", value=children_str, inline=False)
        
        if not parent and not spouse and not children:
            embed.description = "No family connections found."
        
        await ctx.send(embed=embed, allowed_mentions=disnake.AllowedMentions.none())
    
    @marriage_user.sub_command(name="family", description="View your family tree.")
    async def family_tree_user(self, inter, member:
        disnake.User = None):
        """View your family tree."""
        target = member or inter.author
        
        parent = self._get_parent(target.id)
        children = self._get_children(target.id)
        spouse = self._get_spouse(target.id)
        
        embed = disnake.Embed(
            color=disnake.Color.blurple(),
            title=f"👪 Family Tree - {target.name}",
            timestamp=datetime.utcnow()
        )
        embed.set_thumbnail(url=target.display_avatar.url)
        
        # Parent
        if parent:
            parent_user = self.bot.get_user(parent)
            parent_name = parent_user.name if parent_user else f"User {parent}"
            embed.add_field(name="👨‍👩‍👧 Parent", value=f"**{parent_name}**", inline=False)
        
        # Spouse
        if spouse:
            spouse_user = self.bot.get_user(spouse)
            spouse_name = spouse_user.name if spouse_user else f"User {spouse}"
            embed.add_field(name="💍 Spouse", value=f"**{spouse_name}**", inline=False)
        
        # Children
        if children:
            child_mentions = []
            for child_id in children[:10]:
                child_user = self.bot.get_user(child_id)
                if child_user:
                    child_mentions.append(f"**{child_user.name}**")
                else:
                    child_mentions.append(f"User `{child_id}`")
            
            children_str = ", ".join(child_mentions)
            if len(children) > 10:
                children_str += f" ... +{len(children) - 10} more"
            embed.add_field(name="👶 Children", value=children_str, inline=False)
        
        if not parent and not spouse and not children:
            embed.description = "No family connections found."
        
        await inter.send(embed=embed, allowed_mentions=disnake.AllowedMentions.none())
    
    @commands.command(name="marryhug", aliases=["spousehug"], description="Hug your spouse or someone.")
    async def hug(self, ctx, member:
        disnake.Member = None):
        """Hug your spouse or someone."""
        if not member:
            embed = disnake.Embed(
                color=disnake.Color.orange(),
                title="🤗 Hug",
                description=f"**{ctx.author.name}** wants a hug but needs someone to hug!"
            )
            await ctx.send(embed=embed)
            return
        
        embed = disnake.Embed(
            color=disnake.Color.orange(),
            title="🤗 Hug",
            description=f"**{ctx.author.name}** hugs **{member.name}** 💕"
        )
        embed.set_image(url="https://media.giphy.com/media/ODAyzR6R6gIuSYArXn/giphy.gif")
        await ctx.send(embed=embed)
    
    @marriage_user.sub_command(name="hug", description="Hug your spouse or someone.")
    async def hug_user(self, inter, member:
        disnake.User = None):
        """Hug your spouse or someone."""
        if not member:
            embed = disnake.Embed(
                color=disnake.Color.orange(),
                title="🤗 Hug",
                description=f"**{inter.author.name}** wants a hug but needs someone to hug!"
            )
            await inter.send(embed=embed)
            return
        
        embed = disnake.Embed(
            color=disnake.Color.orange(),
            title="🤗 Hug",
            description=f"**{inter.author.name}** hugs **{member.name}** 💕"
        )
        embed.set_image(url="https://media.giphy.com/media/ODAyzR6R6gIuSYArXn/giphy.gif")
        await inter.send(embed=embed)
    
    @commands.command(name="marrykiss", aliases=["spousekiss", "smooch"], description="Share an intimate kiss with your spouse (or someone).")
    @commands.cooldown(1, 4, commands.BucketType.user)
    async def kiss(self, ctx, member:
        Optional[disnake.Member] = None):
        """Share an intimate kiss with your spouse, or someone else if given."""
        await self._maybe_defer(ctx)
        spouse = self._get_spouse(ctx.author.id)
        target = member or (ctx.guild.get_member(spouse) if spouse and ctx.guild else None)

        if target is None:
            embed = disnake.Embed(
                color=disnake.Color.red(),
                title="💋 No One to Kiss",
                description="You're not married - mention someone, or get married first with `!marry`."
            )
            await ctx.send(embed=embed)
            return
        if target.id == ctx.author.id:
            embed = disnake.Embed(color=disnake.Color.red(), title="💋 Invalid Target", description="You can't kiss yourself!")
            await ctx.send(embed=embed)
            return

        if spouse == target.id:
            count = self._bump_kiss_count(ctx.author.id, target.id)
            description = (
                f"**{ctx.author.name}** shares a deep, intimate kiss with their spouse **{target.name}** 💞\n"
                f"*They've shared this moment {count} time{'s' if count != 1 else ''}.*"
            )
        else:
            description = f"**{ctx.author.name}** shares an intimate kiss with **{target.name}** 💕"

        embed = disnake.Embed(color=disnake.Color.red(), title="💋 Intimate Kiss", description=description)
        gif_url, anime_name = await self._fetch_marriage_kiss_gif()
        if gif_url:
            await set_embed_gif(embed, gif_url)
            if anime_name:
                embed.set_footer(text=f"Anime: {anime_name}")
        await ctx.send(embed=embed, allowed_mentions=disnake.AllowedMentions.none())

    @marriage_user.sub_command(name="kiss", description="Share an intimate kiss with your spouse (or someone).")
    @commands.cooldown(1, 4, commands.BucketType.user)
    async def kiss_user(self, inter, member:
        Optional[disnake.User] = None):
        """Share an intimate kiss with your spouse, or someone else if given."""
        await self._maybe_defer(inter)
        spouse = self._get_spouse(inter.author.id)
        target = member or (self.bot.get_user(spouse) if spouse else None)

        if target is None:
            embed = disnake.Embed(
                color=disnake.Color.red(),
                title="💋 No One to Kiss",
                description="You're not married - mention someone, or get married first with `/marriage marry`."
            )
            await inter.send(embed=embed)
            return
        if target.id == inter.author.id:
            embed = disnake.Embed(color=disnake.Color.red(), title="💋 Invalid Target", description="You can't kiss yourself!")
            await inter.send(embed=embed)
            return

        if spouse == target.id:
            count = self._bump_kiss_count(inter.author.id, target.id)
            description = (
                f"**{inter.author.name}** shares a deep, intimate kiss with their spouse **{target.name}** 💞\n"
                f"*They've shared this moment {count} time{'s' if count != 1 else ''}.*"
            )
        else:
            description = f"**{inter.author.name}** shares an intimate kiss with **{target.name}** 💕"

        embed = disnake.Embed(color=disnake.Color.red(), title="💋 Intimate Kiss", description=description)
        gif_url, anime_name = await self._fetch_marriage_kiss_gif()
        if gif_url:
            await set_embed_gif(embed, gif_url)
            if anime_name:
                embed.set_footer(text=f"Anime: {anime_name}")
        await inter.send(embed=embed, allowed_mentions=disnake.AllowedMentions.none())
    
    @commands.command(name="marrycuddle", aliases=["spousecuddle", "snuggle"], description="Cuddle with your spouse.")
    async def cuddle(self, ctx, member:
        disnake.Member = None):
        """Cuddle with your spouse."""
        if not member:
            embed = disnake.Embed(
                color=disnake.Color.purple(),
                title="🫂 Cuddle",
                description=f"**{ctx.author.name}** wants to cuddle but needs someone!"
            )
            await ctx.send(embed=embed)
            return
        
        embed = disnake.Embed(
            color=disnake.Color.purple(),
            title="🫂 Cuddle",
            description=f"**{ctx.author.name}** cuddles with **{member.name}** 💕"
        )
        embed.set_image(url="https://media.giphy.com/media/umCj6GZ2L3L3y/giphy.gif")
        await ctx.send(embed=embed)
    
    @marriage_user.sub_command(name="cuddle", description="Cuddle with your spouse.")
    async def cuddle_user(self, inter, member:
        disnake.User = None):
        """Cuddle with your spouse."""
        if not member:
            embed = disnake.Embed(
                color=disnake.Color.purple(),
                title="🫂 Cuddle",
                description=f"**{inter.author.name}** wants to cuddle but needs someone!"
            )
            await inter.send(embed=embed)
            return
        
        embed = disnake.Embed(
            color=disnake.Color.purple(),
            title="🫂 Cuddle",
            description=f"**{inter.author.name}** cuddles with **{member.name}** 💕"
        )
        embed.set_image(url="https://media.giphy.com/media/umCj6GZ2L3L3y/giphy.gif")
        await inter.send(embed=embed)
    
    @commands.command(name="couple", aliases=["couples"], description="View all couples in the server.")
    async def couples(self, ctx):
        """View all couples in the server."""
        guild_map = self.data.get("marriages", {})
        seen = set()
        pairs = []
        
        for uid, sid in guild_map.items():
            uid_i = int(uid)
            sid_i = int(sid)
            if uid_i in seen or sid_i in seen:
                continue
            if guild_map.get(str(sid_i)) == uid_i:
                pairs.append((uid_i, sid_i))
                seen.add(uid_i)
                seen.add(sid_i)
        
        if not pairs:
            embed = disnake.Embed(
                color=disnake.Color.yellow(),
                title="💔 No Couples",
                description="No couples found in the system."
            )
            await ctx.send(embed=embed)
            return
        
        embed = disnake.Embed(
            color=disnake.Color.purple(),
            title=f"💕 Couples on {ctx.guild.name} ({len(pairs)})",
            description="All married couples in this server:"
        )
        
        for i, (uid, sid) in enumerate(pairs[:15], 1):
            user1 = self.bot.get_user(uid)
            user2 = self.bot.get_user(sid)
            name1 = user1.name if user1 else f"User {uid}"
            name2 = user2.name if user2 else f"User {sid}"
            embed.add_field(
                name=f"💍 Couple #{i}",
                value=f"**{name1}** 💕 **{name2}**",
                inline=False
            )
        
        if len(pairs) > 15:
            embed.set_footer(text=f"... and {len(pairs) - 15} more couples")
        
        await ctx.send(embed=embed)
    
    @commands.command(name="marriageleaderboard", aliases=["topcouples", "couplestop"], description="View top couples by marriage duration.")
    async def leaderboard(self, ctx):
        """View top couples by marriage duration (longest marriages)."""
        # This is a simplified version - in a real system you'd track marriage dates
        guild_map = self.data.get("marriages", {})
        seen = set()
        pairs = []
        
        for uid, sid in guild_map.items():
            uid_i = int(uid)
            sid_i = int(sid)
            if uid_i in seen or sid_i in seen:
                continue
            if guild_map.get(str(sid_i)) == uid_i:
                pairs.append((uid_i, sid_i))
                seen.add(uid_i)
                seen.add(sid_i)
        
        if not pairs:
            embed = disnake.Embed(
                color=disnake.Color.yellow(),
                title="🏆 Marriage Leaderboard",
                description="No couples found!"
            )
            await ctx.send(embed=embed)
            return
        
        # For now, just show all couples - in future you could track marriage timestamps
        embed = disnake.Embed(
            color=disnake.Color.gold(),
            title="🏆 Marriage Leaderboard",
            description="Top couples in the server:"
        )
        
        for i, (uid, sid) in enumerate(pairs[:10], 1):
            user1 = self.bot.get_user(uid)
            user2 = self.bot.get_user(sid)
            name1 = user1.name if user1 else f"User {uid}"
            name2 = user2.name if user2 else f"User {sid}"
            
            medal = "🥇" if i == 1 else "🥈" if i == 2 else "🥉" if i == 3 else "💍"
            embed.add_field(
                name=f"{medal} #{i}",
                value=f"**{name1}** & **{name2}**",
                inline=False
            )
        
        await ctx.send(embed=embed)
    
    @marriage_user.sub_command(name="leaderboard", description="View top couples by marriage duration.")
    async def leaderboard_user(self, inter):
        """View top couples by marriage duration (longest marriages)."""
        # This is a simplified version - in a real system you'd track marriage dates
        guild_map = self.data.get("marriages", {})
        seen = set()
        pairs = []
        
        for uid, sid in guild_map.items():
            uid_i = int(uid)
            sid_i = int(sid)
            if uid_i in seen or sid_i in seen:
                continue
            if guild_map.get(str(sid_i)) == uid_i:
                pairs.append((uid_i, sid_i))
                seen.add(uid_i)
                seen.add(sid_i)
        
        if not pairs:
            embed = disnake.Embed(
                color=disnake.Color.yellow(),
                title="🏆 Marriage Leaderboard",
                description="No couples found!"
            )
            await inter.send(embed=embed)
            return
        
        # For now, just show all couples - in future you could track marriage timestamps
        embed = disnake.Embed(
            color=disnake.Color.gold(),
            title="🏆 Marriage Leaderboard",
            description="Top couples in the server:"
        )
        
        for i, (uid, sid) in enumerate(pairs[:10], 1):
            user1 = self.bot.get_user(uid)
            user2 = self.bot.get_user(sid)
            name1 = user1.name if user1 else f"User {uid}"
            name2 = user2.name if user2 else f"User {sid}"
            
            medal = "🥇" if i == 1 else "🥈" if i == 2 else "🥉" if i == 3 else "💍"
            embed.add_field(
                name=f"{medal} #{i}",
                value=f"**{name1}** & **{name2}**",
                inline=False
            )
        
        await inter.send(embed=embed)
    
    @commands.command(name="anniversary", aliases=["married"], description="Check how long you've been married.")
    async def anniversary(self, ctx):
        """Check your marriage anniversary."""
        spouse = self._get_spouse(ctx.author.id)
        
        if not spouse:
            embed = disnake.Embed(
                color=disnake.Color.red(),
                title="💔 Not Married",
                description="You need to be married to see your anniversary!"
            )
            await ctx.send(embed=embed)
            return
        
        spouse_user = self.bot.get_user(spouse)
        
        embed = disnake.Embed(
            color=disnake.Color.pink(),
            title="💕 Happy Married Life!",
            description=f"**{ctx.author.name}** and **{spouse_user.name if spouse_user else spouse}** are married! 💍",
            timestamp=datetime.utcnow()
        )
        embed.set_image(url="https://media.giphy.com/media/l3q2K5jinAlChoCLS/giphy.gif")
        embed.add_field(
            name="💕",
            value="May your love continue to grow stronger every day!",
            inline=False
        )
        
        await ctx.send(embed=embed)
    
    @marriage_user.sub_command(name="anniversary", description="Check how long you've been married.")
    async def anniversary_user(self, inter):
        """Check your marriage anniversary."""
        spouse = self._get_spouse(inter.author.id)
        
        if not spouse:
            embed = disnake.Embed(
                color=disnake.Color.red(),
                title="💔 Not Married",
                description="You need to be married to see your anniversary!"
            )
            await inter.send(embed=embed)
            return
        
        spouse_user = self.bot.get_user(spouse)
        
        embed = disnake.Embed(
            color=disnake.Color.pink(),
            title="💕 Happy Married Life!",
            description=f"**{inter.author.name}** and **{spouse_user.name if spouse_user else spouse}** are married! 💍",
            timestamp=datetime.utcnow()
        )
        embed.set_image(url="https://media.giphy.com/media/l3q2K5jinAlChoCLS/giphy.gif")
        embed.add_field(
            name="💕",
            value="May your love continue to grow stronger every day!",
            inline=False
        )
        
        await inter.send(embed=embed)
    
    @commands.command(name="propose", aliases=["proposal"], description="Propose to someone (alias for marry).")
    async def propose(self, ctx, member:
        disnake.Member = None):
        """Propose to someone."""
        if member is None:
            embed = disnake.Embed(
                color=disnake.Color.red(),
                title="❌ Missing User",
                description="Please mention a user to propose to!"
            )
            await ctx.send(embed=embed)
            return
        
        # Redirect to marry command
        ctx.message.content = f"!marry {member.mention}"
        await self.marry(ctx, member)
    
    # --------------- Polly/Polygamy Commands ---------------
    
    # Bot owner ID - only this user can generate codes
    OWNER_ID = 982903360946577428
    
    @marriage_user.sub_command(name="propose", description="Propose to someone (alias for marry).")
    async def propose_user(self, inter, member:
        disnake.User = None):
        """Propose to someone."""
        if member is None:
            embed = disnake.Embed(
                color=disnake.Color.red(),
                title="❌ Missing User",
                description="Please mention a user to propose to!"
            )
            await inter.send(embed=embed)
            return
        
        # Redirect to marry command
        await self.marry(inter, member)
    
    # --------------- Polly/Polygamy Commands ---------------
    
    # Bot owner ID - only this user can generate codes
    OWNER_ID = 982903360946577428
    
    @commands.command(name="gencode", aliases=["generatecode", "createcode"], description="Generate a premium polly code (OWNER ONLY).")
    async def generate_code(self, ctx, max_uses:
        int = 1, *, description: str = "Polly Marriage Code"):
        """Generate a premium polly marriage code. Owner only!"""
        # Check if user is the owner
        if ctx.author.id != self.OWNER_ID:
            embed = disnake.Embed(
                color=disnake.Color.red(),
                title="❌ Access Denied",
                description="Only the bot owner can generate premium codes!"
            )
            await ctx.send(embed=embed)
            return
        
        import random
        import string
        
        # Generate random code
        chars = string.ascii_uppercase + string.digits
        code = ''.join(random.choice(chars) for _ in range(12))
        
        # Add to config
        config = self.polly_config
        config.setdefault("codes", {})[code] = {
            "max_uses": max_uses,
            "uses": 0,
            "type": "polly",
            "tier": "premium",
            "description": description,
            "generated_by": str(ctx.author.id),
            "generated_at": datetime.utcnow().isoformat() + "Z"
        }
        
        _save_polly_config(config)
        self.polly_config = config
        
        embed = disnake.Embed(
            color=disnake.Color.green(),
            title="🎉 Code Generated!",
            description=f"**New Premium Code Created!**\n\n"
                       f"📝 **Code:** `{code}`\n"
                       f"🔢 **Max Uses:** {max_uses}\n"
                       f"📋 **Description:** {description}\n\n"
                       f"Share this code with your customers!"
        )
        await ctx.send(embed=embed)
    
    @marriage_user.sub_command(name="gencode", description="Generate a premium polly code (OWNER ONLY).")
    async def generate_code_user(self, inter, max_uses:
        int = 1, *, description: str = "Polly Marriage Code"):
        """Generate a premium polly marriage code. Owner only!"""
        # Check if user is the owner
        if inter.author.id != self.OWNER_ID:
            embed = disnake.Embed(
                color=disnake.Color.red(),
                title="❌ Access Denied",
                description="Only the bot owner can generate premium codes!"
            )
            await inter.send(embed=embed)
            return
        
        import random
        import string
        
        # Generate random code
        chars = string.ascii_uppercase + string.digits
        code = ''.join(random.choice(chars) for _ in range(12))
        
        # Add to config
        config = self.polly_config
        config.setdefault("codes", {})[code] = {
            "max_uses": max_uses,
            "uses": 0,
            "type": "polly",
            "tier": "premium",
            "description": description,
            "generated_by": str(inter.author.id),
            "generated_at": datetime.utcnow().isoformat() + "Z"
        }
        
        _save_polly_config(config)
        self.polly_config = config
        
        embed = disnake.Embed(
            color=disnake.Color.green(),
            title="🎉 Code Generated!",
            description=f"**New Premium Code Created!**\n\n"
                       f"📝 **Code:** `{code}`\n"
                       f"🔢 **Max Uses:** {max_uses}\n"
                       f"📋 **Description:** {description}\n\n"
                       f"Share this code with your customers!"
        )
        await inter.send(embed=embed)
    
    @commands.command(name="listcodes", aliases=["showcodes"], description="List all premium codes (OWNER ONLY).")
    async def list_codes(self, ctx):
        """List all premium codes. Owner only!"""
        if ctx.author.id != self.OWNER_ID:
            embed = disnake.Embed(
                color=disnake.Color.red(),
                title="❌ Access Denied",
                description="Only the bot owner can view codes!"
            )
            await ctx.send(embed=embed)
            return
        
        config = self.polly_config
        codes = config.get("codes", {})
        
        if not codes:
            embed = disnake.Embed(
                color=disnake.Color.yellow(),
                title="📝 Premium Codes",
                description="No codes have been generated yet."
            )
            await ctx.send(embed=embed)
            return
        
        embed = disnake.Embed(
            color=disnake.Color.blurple(),
            title="📝 Premium Codes",
            description=f"Total codes: {len(codes)}"
        )
        
        for code, data in codes.items():
            uses = data.get("uses", 0)
            max_uses = data.get("max_uses", 1)
            desc = data.get("description", "No description")
            tier = str(data.get("tier") or ("free" if code == "FREEPOLLY" else "premium")).title()
            status = "✅ Available" if uses < max_uses else "❌ Exhausted"
            
            embed.add_field(
                name=f"`{code}`",
                value=f"**Uses:** {uses}/{max_uses} | {status}\n**Tier:** {tier}\n**Desc:** {desc}",
                inline=False
            )
        
        await ctx.send(embed=embed)
    
    @marriage_user.sub_command(name="listcodes", description="List all premium codes (OWNER ONLY).")
    async def list_codes_user(self, inter):
        """List all premium codes. Owner only!"""
        if inter.author.id != self.OWNER_ID:
            embed = disnake.Embed(
                color=disnake.Color.red(),
                title="❌ Access Denied",
                description="Only the bot owner can view codes!"
            )
            await inter.send(embed=embed)
            return
        
        config = self.polly_config
        codes = config.get("codes", {})
        
        if not codes:
            embed = disnake.Embed(
                color=disnake.Color.yellow(),
                title="📝 Premium Codes",
                description="No codes have been generated yet."
            )
            await inter.send(embed=embed)
            return
        
        embed = disnake.Embed(
            color=disnake.Color.blurple(),
            title="📝 Premium Codes",
            description=f"Total codes: {len(codes)}"
        )
        
        for code, data in codes.items():
            uses = data.get("uses", 0)
            max_uses = data.get("max_uses", 1)
            desc = data.get("description", "No description")
            tier = str(data.get("tier") or ("free" if code == "FREEPOLLY" else "premium")).title()
            status = "✅ Available" if uses < max_uses else "❌ Exhausted"
            
            embed.add_field(
                name=f"`{code}`",
                value=f"**Uses:** {uses}/{max_uses} | {status}\n**Tier:** {tier}\n**Desc:** {desc}",
                inline=False
            )
        
        await inter.send(embed=embed)
    
    @commands.command(name="deletecode", aliases=["removecode"], description="Delete a premium code (OWNER ONLY).")
    async def delete_code(self, ctx, code:
        str):
        """Delete a premium code. Owner only!"""
        if ctx.author.id != self.OWNER_ID:
            embed = disnake.Embed(
                color=disnake.Color.red(),
                title="❌ Access Denied",
                description="Only the bot owner can delete codes!"
            )
            await ctx.send(embed=embed)
            return
        
        config = self.polly_config
        code = code.upper()
        
        if code not in config.get("codes", {}):
            embed = disnake.Embed(
                color=disnake.Color.red(),
                title="❌ Code Not Found",
                description=f"The code `{code}` does not exist."
            )
            await ctx.send(embed=embed)
            return
        
        del config["codes"][code]
        _save_polly_config(config)
        self.polly_config = config
        
        embed = disnake.Embed(
            color=disnake.Color.green(),
            title="✅ Code Deleted",
            description=f"The code `{code}` has been deleted."
        )
        await ctx.send(embed=embed)
    
    @marriage_user.sub_command(name="deletecode", description="Delete a premium code (OWNER ONLY).")
    async def delete_code_user(self, inter, code:
        str):
        """Delete a premium code. Owner only!"""
        if inter.author.id != self.OWNER_ID:
            embed = disnake.Embed(
                color=disnake.Color.red(),
                title="❌ Access Denied",
                description="Only the bot owner can delete codes!"
            )
            await inter.send(embed=embed)
            return
        
        config = self.polly_config
        code = code.upper()
        
        if code not in config.get("codes", {}):
            embed = disnake.Embed(
                color=disnake.Color.red(),
                title="❌ Code Not Found",
                description=f"The code `{code}` does not exist."
            )
            await inter.send(embed=embed)
            return
        
        del config["codes"][code]
        _save_polly_config(config)
        self.polly_config = config
        
        embed = disnake.Embed(
            color=disnake.Color.green(),
            title="✅ Code Deleted",
            description=f"The code `{code}` has been deleted."
        )
        await inter.send(embed=embed)
    
    @commands.command(name="redeem", aliases=["redeempolly"], description="Redeem a premium polly marriage code.")
    async def redeem_code(self, ctx, code:
        str = None):
        """Redeem a premium polly marriage code."""
        if not code:
            embed = disnake.Embed(
                color=disnake.Color.red(),
                title="❌ Missing Code",
                description="Please provide a code to redeem!\n"
                           "Usage: `!redeem YOUR_CODE`"
            )
            await ctx.send(embed=embed)
            return
        
        # Check if already redeemed
        if self._has_polly_access(ctx.author.id):
            embed = disnake.Embed(
                color=disnake.Color.green(),
                title="✅ Already Premium",
                description="You already have polly marriage access!"
            )
            await ctx.send(embed=embed)
            return
        
        # Try to redeem
        if self._redeem_code(ctx.author.id, code):
            embed = disnake.Embed(
                color=disnake.Color.gold(),
                title="🎉 Code Redeemed!",
                description=f"**Congratulations!** You've unlocked **Polly Marriage**! 💕\n\n"
                           f"You can now marry multiple people!\n\n"
                           f"Use `!polymarry @user` to propose to additional partners."
            )
            await ctx.send(embed=embed)
        else:
            embed = disnake.Embed(
                color=disnake.Color.red(),
                title="❌ Invalid Code",
                description="The code you entered is invalid, expired, or has reached its maximum uses."
            )
            await ctx.send(embed=embed)
    
    @marriage_user.sub_command(name="redeem", description="Redeem a premium polly marriage code.")
    async def redeem_code_user(self, inter, code:
        str = None):
        """Redeem a premium polly marriage code."""
        if not code:
            embed = disnake.Embed(
                color=disnake.Color.red(),
                title="❌ Missing Code",
                description="Please provide a code to redeem!\n"
                           "Usage: `!redeem YOUR_CODE`"
            )
            await inter.send(embed=embed)
            return
        
        # Check if already redeemed
        if self._has_polly_access(inter.author.id):
            embed = disnake.Embed(
                color=disnake.Color.green(),
                title="✅ Already Premium",
                description="You already have polly marriage access!"
            )
            await inter.send(embed=embed)
            return
        
        # Try to redeem
        if self._redeem_code(inter.author.id, code):
            embed = disnake.Embed(
                color=disnake.Color.gold(),
                title="🎉 Code Redeemed!",
                description=f"**Congratulations!** You've unlocked **Polly Marriage**! 💕\n\n"
                           f"You can now marry multiple people!\n\n"
                           f"Use `!polymarry @user` to propose to additional partners."
            )
            await inter.send(embed=embed)
        else:
            embed = disnake.Embed(
                color=disnake.Color.red(),
                title="❌ Invalid Code",
                description="The code you entered is invalid, expired, or has reached its maximum uses."
            )
            await inter.send(embed=embed)
    
    @commands.command(name="polymarry", aliases=["polly", "polygamy"], description="Propose polygamy marriage to someone.")
    async def polymarry(self, ctx, member:
        disnake.Member = None):
        """Propose polygamy marriage to someone (requires premium)."""
        # Check if user has polly access
        if not self._has_polly_access(ctx.author.id):
            embed = disnake.Embed(
                color=disnake.Color.red(),
                title="🔒 Premium Required",
                description="**Polly Marriage** is a premium feature!\n\n"
                           "To unlock it, you need a premium code.\n\n"
                           "Contact the server admins to get a code, then use:\n"
                           "`!redeem YOUR_CODE`"
            )
            await ctx.send(embed=embed)
            return
        
        if member is None:
            embed = disnake.Embed(
                color=disnake.Color.red(),
                title="❌ Missing User",
                description="Please mention a user to propose to!"
            )
            await ctx.send(embed=embed)
            return
        
        # Validation
        if member.bot:
            embed = disnake.Embed(color=disnake.Color.red(), title="Invalid Target", description="You cannot marry a bot.")
            await ctx.send(embed=embed)
            return
        
        if member.id == ctx.author.id:
            embed = disnake.Embed(color=disnake.Color.red(), title="Invalid Target", description="You cannot marry yourself.")
            await ctx.send(embed=embed)
            return
        
        # Check if already married in polygamy
        polly_spouses = self._get_polly_spouses(ctx.author.id)
        if member.id in polly_spouses:
            embed = disnake.Embed(
                color=disnake.Color.red(),
                title="Already Married",
                description=f"You are already married to {member.mention}!"
            )
            await ctx.send(embed=embed)
            return

        slot_limit = self._get_polly_slot_limit(ctx.author.id)
        if slot_limit is not None and len(polly_spouses) >= slot_limit:
            tier = self._get_polly_tier(ctx.author.id)
            if tier == "free":
                description = (
                    f"You have reached the free polly limit of **{slot_limit}** spouse(s).\n"
                    f"{self._get_polly_upgrade_message()}"
                )
            else:
                description = f"You have reached your polly spouse limit of **{slot_limit}**."

            embed = disnake.Embed(
                color=disnake.Color.red(),
                title="Polly Limit Reached",
                description=description,
            )
            await ctx.send(embed=embed)
            return
        
        # Check if they already have a traditional marriage
        existing_spouse = self._get_spouse(ctx.author.id)
        if existing_spouse and member.id != existing_spouse:
            embed = disnake.Embed(
                color=disnake.Color.red(),
                title="Cannot Polly Marry",
                description="You already have a traditional marriage! You can only have one traditional spouse.\n"
                           "You can still have polly marriages alongside your traditional marriage."
            )
            await ctx.send(embed=embed)
            return
        
        # Check if member has polly access (optional - they don't need it to be proposed to)
        # Create proposal
        key = (ctx.author.id, member.id)
        self.pending_polly[key] = time.time()
        
        embed = disnake.Embed(
            color=disnake.Color.purple(),
            title="💜 Polly Marriage Proposal",
            description=f"**{ctx.author.mention}** wants to marry you in a polygamy relationship! 💕\n\n"
                       f"**Note:** This is a **polly marriage** - they can have multiple partners.\n\n"
                       f"Use the button below to Accept or Decline."
        )
        
        view = self.PollyProposalResponseView(self, ctx.author.id, member.id)
        await ctx.send(embed=embed, view=view, allowed_mentions=disnake.AllowedMentions.none())
    
    class PollyProposalResponseView(View):
        """View for responding to polly marriage proposals."""
        def __init__(self, cog: "Marriage", proposer_id: int, receiver_id: int):
            super().__init__(timeout=300)
            self.cog = cog
            self.proposer_id = proposer_id
            self.receiver_id = receiver_id
        
        @disnake.ui.button(label="Accept", style=disnake.ButtonStyle.green, emoji="✅")
        async def accept(self, button: disnake.ui.Button, interaction: disnake.Interaction):
            if interaction.user.id != self.receiver_id:
                await interaction.response.send_message("❌ This proposal is not for you.", ephemeral=True)
                return

            proposer_spouses = self.cog._get_polly_spouses(self.proposer_id)
            slot_limit = self.cog._get_polly_slot_limit(self.proposer_id)
            if self.receiver_id in proposer_spouses:
                await interaction.response.send_message("❌ You are already married in this polly relationship.", ephemeral=True)
                return
            if slot_limit is not None and len(proposer_spouses) >= slot_limit:
                await interaction.response.send_message("❌ The proposer has reached their polly spouse limit.", ephemeral=True)
                return
            
            # Add polly marriage
            self.cog._add_polly_marriage(self.proposer_id, self.receiver_id)
            
            proposer = self.cog.bot.get_user(self.proposer_id)
            proposer_name = proposer.name if proposer else f"User {self.proposer_id}"
            
            embed = disnake.Embed(
                color=disnake.Color.purple(),
                title="💜 Polly Marriage Accepted!",
                description=f"**{interaction.user.mention}** accepted the polly marriage proposal from **{proposer_name}**!\n\n"
                           f"💕 They are now married in a polygamy relationship!"
            )
            await interaction.response.send_message(embed=embed, allowed_mentions=disnake.AllowedMentions.none())
            self.stop()
        
        @disnake.ui.button(label="Decline", style=disnake.ButtonStyle.red, emoji="❌")
        async def decline(self, button: disnake.ui.Button, interaction: disnake.Interaction):
            if interaction.user.id != self.receiver_id:
                await interaction.response.send_message("❌ This proposal is not for you.", ephemeral=True)
                return
            
            proposer = self.cog.bot.get_user(self.proposer_id)
            proposer_name = proposer.name if proposer else f"User {self.proposer_id}"
            
            embed = disnake.Embed(
                color=disnake.Color.red(),
                title="💔 Proposal Declined",
                description=f"**{interaction.user.mention}** declined the polly marriage proposal from **{proposer_name}**."
            )
            await interaction.response.send_message(embed=embed, allowed_mentions=disnake.AllowedMentions.none())
            self.stop()
    
    @marriage_user.sub_command(name="polymarry", description="Propose polygamy marriage to someone.")
    async def polymarry_user(self, inter, member:
        disnake.User = None):
        """Propose polygamy marriage to someone (requires premium)."""
        # Check if user has polly access
        if not self._has_polly_access(inter.author.id):
            embed = disnake.Embed(
                color=disnake.Color.red(),
                title="🔒 Premium Required",
                description="**Polly Marriage** is a premium feature!\n\n"
                           "To unlock it, you need a premium code.\n\n"
                           "Contact the server admins to get a code, then use:\n"
                           "`!redeem YOUR_CODE`"
            )
            await inter.send(embed=embed)
            return
        
        if member is None:
            embed = disnake.Embed(
                color=disnake.Color.red(),
                title="❌ Missing User",
                description="Please mention a user to propose to!"
            )
            await inter.send(embed=embed)
            return
        
        # Validation
        if member.bot:
            embed = disnake.Embed(color=disnake.Color.red(), title="Invalid Target", description="You cannot marry a bot.")
            await inter.send(embed=embed)
            return
        
        if member.id == inter.author.id:
            embed = disnake.Embed(color=disnake.Color.red(), title="Invalid Target", description="You cannot marry yourself.")
            await inter.send(embed=embed)
            return
        
        # Check if already married in polygamy
        polly_spouses = self._get_polly_spouses(inter.author.id)
        if member.id in polly_spouses:
            embed = disnake.Embed(
                color=disnake.Color.red(),
                title="Already Married",
                description=f"You are already married to {member.mention}!"
            )
            await inter.send(embed=embed)
            return

        slot_limit = self._get_polly_slot_limit(inter.author.id)
        if slot_limit is not None and len(polly_spouses) >= slot_limit:
            tier = self._get_polly_tier(inter.author.id)
            if tier == "free":
                description = (
                    f"You have reached the free polly limit of **{slot_limit}** spouse(s).\n"
                    f"{self._get_polly_upgrade_message()}"
                )
            else:
                description = f"You have reached your polly spouse limit of **{slot_limit}**."

            embed = disnake.Embed(
                color=disnake.Color.red(),
                title="Polly Limit Reached",
                description=description,
            )
            await inter.send(embed=embed)
            return
        
        # Check if they already have a traditional marriage
        existing_spouse = self._get_spouse(inter.author.id)
        if existing_spouse and member.id != existing_spouse:
            embed = disnake.Embed(
                color=disnake.Color.red(),
                title="Cannot Polly Marry",
                description="You already have a traditional marriage! You can only have one traditional spouse.\n"
                           "You can still have polly marriages alongside your traditional marriage."
            )
            await inter.send(embed=embed)
            return
        
        # Check if member has polly access (optional - they don't need it to be proposed to)
        # Create proposal
        key = (inter.author.id, member.id)
        self.pending_polly[key] = time.time()
        
        embed = disnake.Embed(
            color=disnake.Color.purple(),
            title="💜 Polly Marriage Proposal",
            description=f"**{inter.author.mention}** wants to marry you in a polygamy relationship! 💕\n\n"
                       f"**Note:** This is a **polly marriage** - they can have multiple partners.\n\n"
                       f"Use the button below to Accept or Decline."
        )
        
        view = self.PollyProposalResponseView(self, inter.author.id, member.id)
        await inter.send(embed=embed, view=view, allowed_mentions=disnake.AllowedMentions.none())
    
    class PollyProposalResponseView(View):
        """View for responding to polly marriage proposals."""
        def __init__(self, cog: "Marriage", proposer_id: int, receiver_id: int):
            super().__init__(timeout=300)
            self.cog = cog
            self.proposer_id = proposer_id
            self.receiver_id = receiver_id
        
        @disnake.ui.button(label="Accept", style=disnake.ButtonStyle.green, emoji="✅")
        async def accept(self, button: disnake.ui.Button, interaction: disnake.Interaction):
            if interaction.user.id != self.receiver_id:
                await interaction.response.send_message("❌ This proposal is not for you.", ephemeral=True)
                return

            proposer_spouses = self.cog._get_polly_spouses(self.proposer_id)
            slot_limit = self.cog._get_polly_slot_limit(self.proposer_id)
            if self.receiver_id in proposer_spouses:
                await interaction.response.send_message("❌ You are already married in this polly relationship.", ephemeral=True)
                return
            if slot_limit is not None and len(proposer_spouses) >= slot_limit:
                await interaction.response.send_message("❌ The proposer has reached their polly spouse limit.", ephemeral=True)
                return
            
            # Add polly marriage
            self.cog._add_polly_marriage(self.proposer_id, self.receiver_id)
            
            proposer = self.cog.bot.get_user(self.proposer_id)
            proposer_name = proposer.name if proposer else f"User {self.proposer_id}"
            
            embed = disnake.Embed(
                color=disnake.Color.purple(),
                title="💜 Polly Marriage Accepted!",
                description=f"**{interaction.user.mention}** accepted the polly marriage proposal from **{proposer_name}**!\n\n"
                           f"💕 They are now married in a polygamy relationship!"
            )
            await interaction.response.send_message(embed=embed, allowed_mentions=disnake.AllowedMentions.none())
            self.stop()
        
        @disnake.ui.button(label="Decline", style=disnake.ButtonStyle.red, emoji="❌")
        async def decline(self, button: disnake.ui.Button, interaction: disnake.Interaction):
            if interaction.user.id != self.receiver_id:
                await interaction.response.send_message("❌ This proposal is not for you.", ephemeral=True)
                return
            
            proposer = self.cog.bot.get_user(self.proposer_id)
            proposer_name = proposer.name if proposer else f"User {self.proposer_id}"
            
            embed = disnake.Embed(
                color=disnake.Color.red(),
                title="💔 Proposal Declined",
                description=f"**{interaction.user.mention}** declined the polly marriage proposal from **{proposer_name}**."
            )
            await interaction.response.send_message(embed=embed, allowed_mentions=disnake.AllowedMentions.none())
            self.stop()
    
    @commands.command(name="polyspouses", aliases=["polys", "polymarrylist"], description="View your polly spouses.")
    async def polyspouses(self, ctx):
        """View your polygamy spouses."""
        spouses = self._get_polly_spouses(ctx.author.id)
        
        embed = disnake.Embed(
            color=disnake.Color.purple(),
            title="💜 Your Polly Spouses",
            timestamp=datetime.utcnow()
        )
        
        if not spouses:
            embed.description = "You have no polly spouses. Use `!polymarry @user` to propose!"
        else:
            spouse_list = []
            for spouse_id in spouses:
                spouse_user = self.bot.get_user(spouse_id)
                if spouse_user:
                    spouse_list.append(f"**{spouse_user.name}** ({spouse_user.mention})")
                else:
                    spouse_list.append(f"User `{spouse_id}`")
            
            embed.add_field(
                name=f"💕 Spouses ({len(spouses)})",
                value="\n".join(spouse_list),
                inline=False
            )
            
            # Also show traditional spouse if any
            traditional = self._get_spouse(ctx.author.id)
            if traditional:
                trad_user = self.bot.get_user(traditional)
                trad_name = trad_user.name if trad_user else f"User {traditional}"
                embed.add_field(
                    name="💍 Traditional Spouse",
                    value=f"**{trad_name}** ({trad_user.mention if trad_user else traditional})",
                    inline=False
                )
        
        await ctx.send(embed=embed, allowed_mentions=disnake.AllowedMentions.none())
    
    @marriage_user.sub_command(name="polyspouses", description="View your polly spouses.")
    async def polyspouses_user(self, inter):
        """View your polygamy spouses."""
        spouses = self._get_polly_spouses(inter.author.id)
        
        embed = disnake.Embed(
            color=disnake.Color.purple(),
            title="💜 Your Polly Spouses",
            timestamp=datetime.utcnow()
        )
        
        if not spouses:
            embed.description = "You have no polly spouses. Use `!polymarry @user` to propose!"
        else:
            spouse_list = []
            for spouse_id in spouses:
                spouse_user = self.bot.get_user(spouse_id)
                if spouse_user:
                    spouse_list.append(f"**{spouse_user.name}** ({spouse_user.mention})")
                else:
                    spouse_list.append(f"User `{spouse_id}`")
            
            embed.add_field(
                name=f"💕 Spouses ({len(spouses)})",
                value="\n".join(spouse_list),
                inline=False
            )
            
            # Also show traditional spouse if any
            traditional = self._get_spouse(inter.author.id)
            if traditional:
                trad_user = self.bot.get_user(traditional)
                trad_name = trad_user.name if trad_user else f"User {traditional}"
                embed.add_field(
                    name="💍 Traditional Spouse",
                    value=f"**{trad_name}** ({trad_user.mention if trad_user else traditional})",
                    inline=False
                )
        
        await inter.send(embed=embed, allowed_mentions=disnake.AllowedMentions.none())
    
    @commands.command(name="polydivorce", aliases=["poly divorce"], description="Divorce a polly spouse.")
    async def polydivorce(self, ctx, member:
        disnake.Member = None):
        """Divorce a specific polly spouse."""
        if not member:
            embed = disnake.Embed(
                color=disnake.Color.red(),
                title="❌ Missing User",
                description="Please mention a user to divorce!"
            )
            await ctx.send(embed=embed)
            return
        
        spouses = self._get_polly_spouses(ctx.author.id)
        
        if member.id not in spouses:
            embed = disnake.Embed(
                color=disnake.Color.red(),
                title="💔 Not Married",
                description=f"You are not married to {member.mention} in a polly marriage!"
            )
            await ctx.send(embed=embed)
            return
        
        # Remove polly marriage
        self._remove_polly_marriage(ctx.author.id, member.id)
        
        embed = disnake.Embed(
            color=disnake.Color.red(),
            title="💔 Polly Divorced",
            description=f"You have divorced **{member.name}** from your polly marriage."
        )
        await ctx.send(embed=embed)
    
    @marriage_user.sub_command(name="polydivorce", description="Divorce a polly spouse.")
    async def polydivorce_user(self, inter, member:
        disnake.User = None):
        """Divorce a specific polly spouse."""
        if not member:
            embed = disnake.Embed(
                color=disnake.Color.red(),
                title="❌ Missing User",
                description="Please mention a user to divorce!"
            )
            await inter.send(embed=embed)
            return
        
        spouses = self._get_polly_spouses(inter.author.id)
        
        if member.id not in spouses:
            embed = disnake.Embed(
                color=disnake.Color.red(),
                title="💔 Not Married",
                description=f"You are not married to {member.mention} in a polly marriage!"
            )
            await inter.send(embed=embed)
            return
        
        # Remove polly marriage
        self._remove_polly_marriage(inter.author.id, member.id)
        
        embed = disnake.Embed(
            color=disnake.Color.red(),
            title="💔 Polly Divorced",
            description=f"You have divorced **{member.name}** from your polly marriage."
        )
        await inter.send(embed=embed)
    
    @commands.command(name="polystatus", aliases=["premiumstatus"], description="Check your premium/polly status.")
    async def polystatus(self, ctx):
        """Check your premium/polly marriage status."""
        has_polly = self._has_polly_access(ctx.author.id)
        spouses = self._get_polly_spouses(ctx.author.id)
        traditional = self._get_spouse(ctx.author.id)
        
        embed = disnake.Embed(
            color=disnake.Color.gold() if has_polly else disnake.Color.greyple(),
            title="💜 Premium Status",
            timestamp=datetime.utcnow()
        )
        
        # Premium status
        if has_polly:
            redeemed_info = self._get_polly_redeemed_info(ctx.author.id)
            code = redeemed_info.get("code", "Unknown")
            date = redeemed_info.get("date", "Unknown")
            tier = str(self._get_polly_tier(ctx.author.id) or "premium").title()
            slot_limit = self._get_polly_slot_limit(ctx.author.id)
            slot_text = "Unlimited" if slot_limit is None else str(slot_limit)
            embed.add_field(
                name="🎉 Premium Access",
                value="✅ **Active** - You have polly marriage access!",
                inline=False
            )
            embed.add_field(
                name="📝 Code Used",
                value=code,
                inline=True
            )
            embed.add_field(
                name="🏷️ Access Tier",
                value=tier,
                inline=True
            )
            embed.add_field(
                name="💜 Polly Slots",
                value=f"{len(spouses)}/{slot_text}",
                inline=True
            )
        else:
            embed.add_field(
                name="🔒 Premium Access",
                value="❌ Not active - Use `!redeem CODE` to unlock!",
                inline=False
            )
        
        # Marriage counts
        embed.add_field(
            name="💍 Traditional Marriage",
            value="✅ Married" if traditional else "❌ Single",
            inline=True
        )
        
        embed.add_field(
            name="💜 Polly Spouses",
            value=f"{len(spouses)} spouse(s)",
            inline=True
        )
        
        await ctx.send(embed=embed)


def setup(bot: commands.Bot):
    bot.add_cog(Marriage(bot))
    @marriage_user.sub_command(name="polystatus", description="Check your premium/polly status.")
    async def polystatus_user(self, inter):
        """Check your premium/polly marriage status."""
        has_polly = self._has_polly_access(inter.author.id)
        spouses = self._get_polly_spouses(inter.author.id)
        traditional = self._get_spouse(inter.author.id)
        
        embed = disnake.Embed(
            color=disnake.Color.gold() if has_polly else disnake.Color.greyple(),
            title="💜 Premium Status",
            timestamp=datetime.utcnow()
        )
        
        # Premium status
        if has_polly:
            redeemed_info = self._get_polly_redeemed_info(inter.author.id)
            code = redeemed_info.get("code", "Unknown")
            date = redeemed_info.get("date", "Unknown")
            tier = str(self._get_polly_tier(inter.author.id) or "premium").title()
            slot_limit = self._get_polly_slot_limit(inter.author.id)
            slot_text = "Unlimited" if slot_limit is None else str(slot_limit)
            embed.add_field(
                name="🎉 Premium Access",
                value="✅ **Active** - You have polly marriage access!",
                inline=False
            )
            embed.add_field(
                name="📝 Code Used",
                value=code,
                inline=True
            )
            embed.add_field(
                name="🏷️ Access Tier",
                value=tier,
                inline=True
            )
            embed.add_field(
                name="💜 Polly Slots",
                value=f"{len(spouses)}/{slot_text}",
                inline=True
            )
        else:
            embed.add_field(
                name="🔒 Premium Access",
                value="❌ Not active - Use `!redeem CODE` to unlock!",
                inline=False
            )
        
        # Marriage counts
        embed.add_field(
            name="💍 Traditional Marriage",
            value="✅ Married" if traditional else "❌ Single",
            inline=True
        )
        
        embed.add_field(
            name="💜 Polly Spouses",
            value=f"{len(spouses)} spouse(s)",
            inline=True
        )
        
        await inter.send(embed=embed)


def setup(bot: commands.Bot):
    bot.add_cog(Marriage(bot))
