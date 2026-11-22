"""
Modern Help System - Interactive category-based help with search functionality
Features: Dropdown navigation, command search, detailed command info, pagination
"""

import os
import disnake
from disnake.ext import commands
from disnake import ui
from typing import List, Dict, Optional
from datetime import datetime
import json
from pathlib import Path
from utils.disnake_modal import DiscordStyleModal
from utils import age_verify


# Helper to determine effective prefix for a guild (prefers per-guild override)
BASE_DIR = Path(__file__).resolve().parents[1]
PREFIXES_PATH = BASE_DIR / "Servers" / "prefixes.json"

def get_effective_prefix(guild_id: Optional[int]):
    try:
        if guild_id is not None and PREFIXES_PATH.exists():
            with PREFIXES_PATH.open("r", encoding="utf-8") as fh:
                data = json.load(fh)
            val = data.get(str(guild_id))
            if val:
                return val
    except Exception:
        pass
    env = os.getenv("PREFIX")
    if env:
        return env
    try:
        from bot import load_bot_config
        cfg = load_bot_config()
        return cfg.get("prefix", "!")
    except Exception:
        return "!"


class CategoryCommandPaginatorView(ui.View):
    def __init__(self, commands_list, category, bot, page=0, per_page=25, prev_page=0, guild_id: int = None):
        super().__init__(timeout=180.0)
        self.commands_list = sorted(commands_list, key=lambda c: c.name)
        self.category = category
        self.bot = bot
        self.guild_id = guild_id
        self.page = page
        self.per_page = per_page
        self.prev_page = prev_page
        self.max_page = (len(self.commands_list) - 1) // self.per_page
        self.update_buttons()

    def update_buttons(self):
        self.clear_items()
        if self.page > 0:
            self.add_item(CategoryCommandPrevButton())
        if self.page < self.max_page:
            self.add_item(CategoryCommandNextButton())
        self.add_item(BackToCategoriesButton(self.prev_page))

    def get_embed(self):
        emoji = CATEGORY_EMOJIS.get(self.category, "📁")
        start = self.page * self.per_page
        end = start + self.per_page
        page_cmds = self.commands_list[start:end]
        cog_desc = "No description available."
        if self.category == NSFW_CATEGORY:
            cog_desc = NSFW_CATEGORY_DESC
        elif page_cmds and page_cmds[0].cog:
            cog_desc = page_cmds[0].cog.description or cog_desc
        embed = disnake.Embed(
            title=f"{emoji} {self.category} Commands (Page {self.page+1}/{self.max_page+1})",
            description=f"{cog_desc}\n\n**Available Commands:**",
            color=disnake.Color.green(),
            timestamp=datetime.utcnow()
        )
        # Determine effective prefix (prefer per-guild override)
        text_prefix = get_effective_prefix(self.guild_id)
        for cmd in page_cmds:
            qualified_name = getattr(cmd, "qualified_name", cmd.name)
            if getattr(cmd, "description", None):
                desc = cmd.description
            elif cmd.help:
                desc = cmd.help.split("\n")[0].strip()
            else:
                desc = "No description available."
            desc = " ".join(desc.split())
            if len(desc) > 150:
                desc = desc[:147] + "..."
            if text_prefix and text_prefix != '/':
                cmd_name = f"`/{qualified_name}` , `{text_prefix}{qualified_name}`"
            else:
                cmd_name = f"`/{qualified_name}`"
            if cmd.aliases:
                aliases = ", ".join(f"`{a}`" for a in cmd.aliases[:3])
                cmd_name += f"\n**Aliases:** {aliases}"
            embed.add_field(
                name=cmd_name,
                value=desc,
                inline=False
            )
        embed.set_footer(
            text=f"Total: {len(self.commands_list)} command(s) • Select 🏠 Home to return",
            icon_url=self.bot.user.display_avatar.url if self.bot.user and self.bot.user.display_avatar else None
        )
        return embed


class CategoryCommandNextButton(ui.Button):
    def __init__(self):
        super().__init__(label="Next", style=disnake.ButtonStyle.secondary)

    async def callback(self, interaction:
        disnake.Interaction):
        view: CategoryCommandPaginatorView = self.view
        if view.page < view.max_page:
            view.page += 1
            view.update_buttons()
            await interaction.response.edit_message(embed=view.get_embed(), view=view)


class CategoryCommandPrevButton(ui.Button):
    def __init__(self):
        super().__init__(label="Previous", style=disnake.ButtonStyle.secondary)

    async def callback(self, interaction:
        disnake.Interaction):
        view: CategoryCommandPaginatorView = self.view
        if view.page > 0:
            view.page -= 1
            view.update_buttons()
            await interaction.response.edit_message(embed=view.get_embed(), view=view)
# --------------------------------------------------------------------------- #
#  Category Emoji Mapping                                                     #
# --------------------------------------------------------------------------- #
CATEGORY_EMOJIS = {
    "Music": "🎵",
    "Administration": "🛡️",
    "Moderation": "🔨",
    "VCManager": "🎤",
    "AIChat": "🤖",
    "Utility": "🔧",
    "Fun": "🎮",
    "Admin": "⚙️",
    "BotServerManager": "🖥️",
    "GreetingsAndGoodbyes": "👋",
    "SubBotManager": "🤖",
    "Leveling": "📊",
    "HelpCog": "❓",
    "ButtonRoles": "🔘",
    "RolePanels": "📋",
    "ReactionRoles": "🔁",
    "AntiNuke": "🚨",
    "Emotes": "💞",
    "NSFW Emotes": "🔞",
}

NSFW_CATEGORY = "NSFW Emotes"
NSFW_CATEGORY_DESC = (
    "Age-restricted (18+) emote commands. They only work in age-restricted "
    "channels or DMs."
)


def category_for(cmd) -> str:
    """Help category for a command. Age-restricted Emotes commands (tagged
    "[NSFW]" in their description) get their own category instead of sitting
    in the Emotes cog alongside the SFW ones; everything else is grouped by cog."""
    if cmd.cog_name == "Emotes" and (getattr(cmd, "description", "") or "").startswith("[NSFW]"):
        return NSFW_CATEGORY
    return cmd.cog_name if cmd.cog_name else "Uncategorized"


def nsfw_visible(channel, user=None) -> bool:
    """Whether NSFW help entries may be shown here: age-restricted guild
    channels, or a DM with a user who passed our age check. Mirrors
    Emotes._check_nsfw; an unknown channel counts as not allowed."""
    if channel is None:
        return False
    if isinstance(channel, disnake.DMChannel):
        return user is not None and age_verify.is_verified(user.id)
    is_nsfw = getattr(channel, "is_nsfw", None)
    return bool(is_nsfw and is_nsfw())


def build_cog_data(bot, channel, user=None) -> Dict[str, List[commands.Command]]:
    """All visible commands grouped by help category. The NSFW Emotes category
    is left out entirely unless `channel` is age-restricted, or a DM with a
    verified `user`."""
    show_nsfw = nsfw_visible(channel, user)
    cog_data: Dict[str, List[commands.Command]] = {}
    for cmd in bot.walk_commands():
        if cmd.hidden:
            continue
        category = category_for(cmd)
        if category == NSFW_CATEGORY and not show_nsfw:
            continue
        cog_data.setdefault(category, []).append(cmd)
    return cog_data


# --------------------------------------------------------------------------- #
#  Command Search Modal                                                       #
# --------------------------------------------------------------------------- #
class CommandSearchModal(DiscordStyleModal):
    """Modal for searching commands."""
    
    def __init__(self, parent_view: "HelpView"):
        self.parent_view = parent_view

        self.search_input = ui.TextInput(
            label="Command Name",
            placeholder="Enter command name to search...",
            style=disnake.TextInputStyle.short,
            required=True,
        )
        super().__init__(title="Search Commands", components=[self.search_input])

    async def on_submit(self, interaction:
        disnake.Interaction):
        """Search for commands matching the query."""
        query = self.search_input.value.lower().strip()
        
        # Search through all commands
        matches = []
        for cog_name, cmds in self.parent_view.cog_data.items():
            for cmd in cmds:
                qualified_name = getattr(cmd, "qualified_name", cmd.name)
                alias_hit = any(query in str(alias).lower() for alias in getattr(cmd, "aliases", []))
                if query in qualified_name.lower() or alias_hit:
                    matches.append((cog_name, cmd))
        
        if not matches:
            return await interaction.response.send_message(
                f"❌ No commands found matching `{query}`",
                ephemeral=True
            )
        
        # Create search results embed
        embed = disnake.Embed(
            title=f"🔍 Search Results for '{query}'",
            description=f"Found {len(matches)} command(s)",
            color=disnake.Color.gold(),
            timestamp=datetime.utcnow()
        )
        
        for cog_name, cmd in matches[:10]:  # Limit to 10 results
            emoji = CATEGORY_EMOJIS.get(cog_name, "📁")
            qualified_name = getattr(cmd, "qualified_name", cmd.name)
            desc = cmd.description or cmd.help or "No description"
            desc = " ".join(desc.split())[:100]
            
            embed.add_field(
                name=f"{emoji} `/{qualified_name}`",
                value=f"**Category:** {cog_name}\n{desc}",
                inline=False
            )
        
        if len(matches) > 10:
            embed.set_footer(text=f"Showing 10 of {len(matches)} results")
        
        await interaction.response.send_message(embed=embed, ephemeral=True)


# --------------------------------------------------------------------------- #
#  Category Dropdown Selector                                                 #
# --------------------------------------------------------------------------- #

# --------------------------------------------------------------------------- #
#  Paginated Category View                                                    #
# --------------------------------------------------------------------------- #
class CategoryButton(ui.Button):
    def __init__(self, category: str, label: str):
        super().__init__(label=label, style=disnake.ButtonStyle.secondary)
        self.category = category

    async def callback(self, interaction:
        disnake.Interaction):
        # Show the commands for this category using the command paginator
        parent: CategoryPaginatorView = self.view
        commands_list = parent.cog_data.get(self.category, [])
        cat_view = CategoryCommandPaginatorView(commands_list, self.category, parent.bot, page=0, per_page=25, prev_page=parent.page, guild_id=getattr(parent, 'guild_id', None))
        await interaction.response.edit_message(embed=cat_view.get_embed(), view=cat_view)


class PrevPageButton(ui.Button):
    def __init__(self):
        super().__init__(label="Previous", style=disnake.ButtonStyle.secondary)

    async def callback(self, interaction:
        disnake.Interaction):
        view: CategoryPaginatorView = self.view
        if view.page > 0:
            view.page -= 1
            view.update_buttons()
            await interaction.response.edit_message(embed=view.get_page_embed(), view=view)


class NextPageButton(ui.Button):
    def __init__(self):
        super().__init__(label="Next", style=disnake.ButtonStyle.secondary)

    async def callback(self, interaction:
        disnake.Interaction):
        view: CategoryPaginatorView = self.view
        if view.page < view.max_page:
            view.page += 1
            view.update_buttons()
            await interaction.response.edit_message(embed=view.get_page_embed(), view=view)

class CategoryPaginatorView(ui.View):
    def __init__(self, cog_data: Dict[str, List[commands.Command]], bot: commands.Bot, per_page: int = 10, guild_id: int = None):
        super().__init__(timeout=180.0)
        # Do not filter out empty cogs so all categories always show
        self.cog_data = dict(cog_data)
        self.bot = bot
        self.per_page = per_page
        self.guild_id = guild_id
        self.categories = list(self.cog_data.keys())
        self.page = 0
        self.max_page = (len(self.categories) - 1) // self.per_page
        self.update_buttons()

    def update_buttons(self):
        self.clear_items()
        # Add category buttons for current page
        start = self.page * self.per_page
        end = start + self.per_page
        for cat in self.categories[start:end]:
            emoji = CATEGORY_EMOJIS.get(cat, "📁")
            label = f"{emoji} {cat}"
            self.add_item(CategoryButton(cat, label))
        # Navigation buttons
        if self.page > 0:
            self.add_item(PrevPageButton())
        if self.page < self.max_page:
            self.add_item(NextPageButton())
        self.add_item(HomeButton())

    def get_page_embed(self):
        embed = disnake.Embed(
            title="📚 Galiximix Help Center",
            description=(
                "**Welcome to the Galiximix help menu!**\n"
                "Browse all categories below. Click a category to see its commands.\n"
                "Use the navigation buttons to see more."
            ),
            color=disnake.Color.blurple(),
            timestamp=datetime.utcnow()
        )
        text_prefix = get_effective_prefix(self.guild_id)
        if text_prefix and text_prefix != '/':
            prefix_display = f"/ , {text_prefix}"
        else:
            prefix_display = '/'
        embed.add_field(
            name="📊 Bot Information",
            value=(
                f"**Command Prefix:** `{prefix_display}`\n"
                f"**Total Commands:** {sum(len(v) for v in self.cog_data.values())}\n"
                f"**Categories:** {len(self.cog_data)}"
            ),
            inline=False
        )
        # List categories for this page
        start = self.page * self.per_page
        end = start + self.per_page
        cat_lines = []
        for cat in self.categories[start:end]:
            emoji = CATEGORY_EMOJIS.get(cat, "📁")
            cat_lines.append(f"{emoji} **{cat}** – {len(self.cog_data[cat])} command(s)")
        embed.add_field(
            name="📂 Categories (Page {}/{}):".format(self.page+1, self.max_page+1),
            value="\n".join(cat_lines) if cat_lines else "No categories.",
            inline=False
        )
        embed.set_footer(
            text="Click a category button below to view its commands."
        )
        return embed

    def _get_prefix(self):
        return get_effective_prefix(self.guild_id)

    async def interaction_check(self, interaction:
        disnake.Interaction) -> bool:
        # Allow all users
        return True

class HomeButton(ui.Button):
    def __init__(self):
        super().__init__(label="🏠 Home", style=disnake.ButtonStyle.success)
    async def callback(self, interaction:
        disnake.Interaction):
        view: CategoryPaginatorView = self.view
        view.page = 0
        view.update_buttons()
        await interaction.response.edit_message(embed=view.get_page_embed(), view=view)

class CategoryDetailView(ui.View):
    def __init__(self, cog_data, bot, category, prev_page):
        super().__init__(timeout=180.0)
        self.cog_data = cog_data
        self.bot = bot
        self.category = category
        self.prev_page = prev_page
        self.add_item(BackToCategoriesButton(prev_page))

class BackToCategoriesButton(ui.Button):
    def __init__(self, prev_page):
        super().__init__(label="⬅️ Back to Categories", style=disnake.ButtonStyle.secondary)
        self.prev_page = prev_page
    async def callback(self, interaction:
        disnake.Interaction):
        source_view = self.view
        bot = getattr(source_view, "bot", None)
        guild_id = getattr(source_view, "guild_id", None)

        if bot is None:
            await interaction.response.send_message("❌ Could not return to categories.", ephemeral=True)
            return

        cog_data = getattr(source_view, "cog_data", None)
        if not isinstance(cog_data, dict):
            cog_data = build_cog_data(bot, interaction.channel, interaction.user)

        view = CategoryPaginatorView(cog_data, bot, guild_id=guild_id)
        if view.max_page >= 0:
            view.page = max(0, min(self.prev_page, view.max_page))
        else:
            view.page = 0

        view.update_buttons()
        await interaction.response.edit_message(embed=view.get_page_embed(), view=view)

def create_category_embed(cog_data, category, bot):
    commands_list = cog_data.get(category, [])
    emoji = CATEGORY_EMOJIS.get(category, "📁")
    cog_desc = "No description available."
    if commands_list and commands_list[0].cog:
        cog_desc = commands_list[0].cog.description or cog_desc
    embed = disnake.Embed(
        title=f"{emoji} {category} Commands",
        description=f"{cog_desc}\n\n**Available Commands:**",
        color=disnake.Color.green(),
        timestamp=datetime.utcnow()
    )
    # No guild context here — use global effective prefix
    text_prefix = get_effective_prefix(None)
    max_fields = 25
    for cmd in sorted(commands_list, key=lambda c: c.name)[:max_fields]:
        qualified_name = getattr(cmd, "qualified_name", cmd.name)
        if getattr(cmd, "description", None):
            desc = cmd.description
        elif cmd.help:
            desc = cmd.help.split("\n")[0].strip()
        else:
            desc = "No description available."
        desc = " ".join(desc.split())
        if len(desc) > 150:
            desc = desc[:147] + "..."
        if text_prefix and text_prefix != '/':
            cmd_name = f"`/{qualified_name}` , `{text_prefix}{qualified_name}`"
        else:
            cmd_name = f"`/{qualified_name}`"
        if cmd.aliases:
            aliases = ", ".join(f"`{a}`" for a in cmd.aliases[:3])
            cmd_name += f"\n**Aliases:** {aliases}"
        embed.add_field(
            name=cmd_name,
            value=desc,
            inline=False
        )
    if len(commands_list) > max_fields:
        embed.add_field(
            name="⚠️ Too Many Commands",
            value=f"Only the first {max_fields} commands are shown. Use the search function for more.",
            inline=False
        )
    embed.set_footer(
        text=f"Total: {len(commands_list)} command(s) • Use the button below to return to categories."
    )
    return embed


# --------------------------------------------------------------------------- #
#  Main Help View                                                             #
# --------------------------------------------------------------------------- #
class HelpView(ui.View):
    """Modern help view with category navigation and search functionality."""

    def __init__(self, cog_data: Dict[str, List[commands.Command]], bot: commands.Bot, guild_id: int = None):
        super().__init__(timeout=180.0)
        self.cog_data = cog_data
        self.bot = bot
        # Add the paginated category view as a child view
        self.paginator = CategoryPaginatorView(cog_data, bot, guild_id=guild_id)
        self.add_item(SearchButton(self.paginator))
        self.add_item(RefreshButton(self.paginator))

class SearchButton(ui.Button):
    def __init__(self, paginator):
        super().__init__(label="Search Commands", emoji="🔍", style=disnake.ButtonStyle.primary, row=1)
        self.paginator = paginator
    async def callback(self, interaction:
        disnake.Interaction):
        await interaction.response.send_modal(CommandSearchModal(self.paginator))

class RefreshButton(ui.Button):
    def __init__(self, paginator):
        super().__init__(label="Refresh", emoji="🔄", style=disnake.ButtonStyle.secondary, row=1)
        self.paginator = paginator
    async def callback(self, interaction:
        disnake.Interaction):
        self.paginator.update_buttons()
        await interaction.response.edit_message(embed=self.paginator.get_page_embed(), view=self.paginator)

    # -----------------------------------------------------------------
    # Helper to collect all commands, grouped by cog name
    # -----------------------------------------------------------------
    def _organise_commands(self) -> Dict[str, List[commands.Command]]:
        # No channel context here, so NSFW Emotes is left out.
        return build_cog_data(self.bot, None)

    # -----------------------------------------------------------------
    # Home Embed - Overview with statistics
    # -----------------------------------------------------------------
    def _get_prefix(self):
        # Use per-guild-aware helper if possible
        guild_id = None
        try:
            guild_id = getattr(self, 'paginator', None) and getattr(self.paginator, 'guild_id', None)
        except Exception:
            guild_id = None
        return get_effective_prefix(guild_id)

    def create_home_embed(self) -> disnake.Embed:
        """Create the main help menu embed with overview."""
        total_commands = sum(len(v) for v in self.cog_data.values())

        embed = disnake.Embed(
            title="📚 Galiximix Help Center",
            description=(
                "**Welcome to the Galiximix help menu!**\n"
                "Select a category from the dropdown below to explore available commands, "
                "or use the **Search** button to find specific commands.\n"
            ),
            color=disnake.Color.blurple(),
            timestamp=datetime.utcnow()
        )

        # Add statistics
        guild_id = getattr(self, 'paginator', None) and getattr(self.paginator, 'guild_id', None)
        text_prefix = get_effective_prefix(guild_id)
        # Show both / and text prefix if available
        if text_prefix and text_prefix != '/':
            prefix_display = f"/ , {text_prefix}"
        else:
            prefix_display = '/'
        embed.add_field(
            name="📊 Bot Information",
            value=(
                f"**Command Prefix:** `{prefix_display}`\n"
                f"**Total Commands:** {total_commands}\n"
                f"**Categories:** {len(self.cog_data)}"
            ),
            inline=False
        )
        
        # Build category list

        cat_lines = []
        max_categories = 24
        category_items = [(cog_name, cmds) for cog_name, cmds in sorted(self.cog_data.items()) if cmds]
        truncated = False
        if len(category_items) > max_categories:
            category_items = category_items[:max_categories]
            truncated = True
        for cog_name, cmds in category_items:
            emoji = CATEGORY_EMOJIS.get(cog_name, "📁")
            cat_lines.append(f"{emoji} **{cog_name}** – {len(cmds)} command(s)")
        if cat_lines:
            embed.add_field(
                name="📂 Available Categories",
                value="\n".join(cat_lines),
                inline=False
            )
        if truncated:
            embed.add_field(
                name="⚠️ Notice",
                value=f"Only the first {max_categories} categories are shown due to disnake's dropdown limit.",
                inline=False
            )
        
        embed.set_footer(
            text="Select a category from the dropdown or use the search button",
            icon_url=self.bot.user.display_avatar.url if self.bot.user and self.bot.user.display_avatar else None
        )
        return embed

    # -----------------------------------------------------------------
    # Category‑specific embed
    # -----------------------------------------------------------------
    def create_category_embed(self, category: str) -> disnake.Embed:
        """Create an embed showing all commands in a specific category."""
        commands_list = self.cog_data.get(category, [])
        emoji = CATEGORY_EMOJIS.get(category, "❔")
        
        # Get category description if available
        cog_desc = "No description available."
        if commands_list and commands_list[0].cog:
            cog_desc = commands_list[0].cog.description or cog_desc
        
        embed = disnake.Embed(
            title=f"{emoji} {category} Commands",
            description=f"{cog_desc}\n\n**Available Commands:**",
            color=disnake.Color.green(),
            timestamp=datetime.utcnow()
        )
        
        # Get command prefix (prefer per-guild)
        guild_id = getattr(self, 'paginator', None) and getattr(self.paginator, 'guild_id', None)
        text_prefix = get_effective_prefix(guild_id)
        # Add commands
        for cmd in sorted(commands_list, key=lambda c: c.name):
            qualified_name = getattr(cmd, "qualified_name", cmd.name)
            # Get command description
            if getattr(cmd, "description", None):
                desc = cmd.description
            elif cmd.help:
                desc = cmd.help.split("\n")[0].strip()
            else:
                desc = "No description available."

            # Clean and truncate description
            desc = " ".join(desc.split())
            if len(desc) > 150:
                desc = desc[:147] + "..."

            # Format command name with both prefixes if available
            if text_prefix and text_prefix != '/':
                cmd_name = f"`/{qualified_name}` , `{text_prefix}{qualified_name}`"
            else:
                cmd_name = f"`/{qualified_name}`"

            # Add aliases if any
            if cmd.aliases:
                aliases = ", ".join(f"`{a}`" for a in cmd.aliases[:3])  # Limit to 3 aliases
                cmd_name += f"\n**Aliases:** {aliases}"

            embed.add_field(
                name=cmd_name,
                value=desc,
                inline=False
            )
        
        embed.set_footer(
            text=f"Total: {len(commands_list)} command(s) • Select 🏠 Home to return",
            icon_url=self.bot.user.display_avatar.url if self.bot.user and self.bot.user.display_avatar else None
        )
        return embed


# --------------------------------------------------------------------------- #
#  Help Cog - Main Command Interface                                         #
# --------------------------------------------------------------------------- #
class HelpCog(commands.Cog):
    """Modern help system with interactive category navigation and search."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        # Remove the default help command
        self.bot.remove_command("help")

    @commands.slash_command(
        name="help",
        description="Show the interactive help menu with search and categories"
    )
    async def help_command(self, ctx):
        """
        Display the interactive help menu.
        
        Features:
        - Browse commands by category
        - Search for specific commands
        - View detailed command information
        """
        try:
            # Organize all commands by category (NSFW Emotes only shown in
            # age-restricted channels and DMs)
            cog_data = build_cog_data(
                self.bot, getattr(ctx, "channel", None),
                getattr(ctx, "author", None) or getattr(ctx, "user", None))

            # Build paginated view and embed (pass guild id for per-guild prefix display)
            guild_id = getattr(ctx, "guild", None) and getattr(ctx.guild, "id", None)
            paginator = CategoryPaginatorView(cog_data, self.bot, guild_id=guild_id)
            embed = paginator.get_page_embed()

            # Support both text Context and Interaction (hybrid command may be invoked as slash)
            if isinstance(ctx, disnake.Interaction):
                try:
                    await ctx.response.send_message(embed=embed, view=paginator)
                except Exception as e:
                    # If response already done or failed, try followup
                    try:
                        await ctx.followup.send(embed=embed, view=paginator)
                    except Exception as e2:
                        print(f"[HelpCog] Failed to send help embed via Interaction: {e} / {e2}")
                        try:
                            await ctx.followup.send(f"❌ An error occurred displaying the help menu. Please contact the bot owner.\nError: `{e}`", ephemeral=True)
                        except Exception:
                            pass
            else:
                try:
                    await ctx.send(embed=embed, view=paginator)
                except Exception as e:
                    print(f"[HelpCog] Failed to send help embed via prefix: {e}")
                    try:
                        await ctx.send(f"❌ An error occurred displaying the help menu. Please contact the bot owner.\nError: `{e}`", delete_after=10)
                    except Exception:
                        pass
        except Exception as e:
            print(f"[HelpCog] Unexpected error in help_command: {e}")
            if hasattr(ctx, 'send'):
                try:
                    await ctx.send(f"❌ An unexpected error occurred in the help command. Please contact the bot owner.\nError: `{e}`", delete_after=10)
                except Exception:
                    pass
            elif hasattr(ctx, 'response'):
                try:
                    await ctx.response.send_message(f"❌ An unexpected error occurred in the help command. Please contact the bot owner.\nError: `{e}`", ephemeral=True)
                except Exception:
                    pass

    @commands.command(name="help", aliases=["commands"], description="Show the interactive help menu.")
    async def help_prefix(self, ctx: commands.Context):
        await self.help_command(ctx)


# --------------------------------------------------------------------------- #
#  Cog Setup                                                                  #
# --------------------------------------------------------------------------- #
def setup(bot: commands.Bot) -> None:
    """Load the Help cog."""
    bot.add_cog(HelpCog(bot))
    print("[OK] [HelpCog] loaded - Modern help system with search")

    # Optional: Add a manual reload command for debugging
    @bot.command(name="reloadhelp", hidden=True)
    @commands.is_owner()
    async def reload_help_cog(ctx):
        try:
            bot.reload_extension("modules.help")
            await ctx.send("✅ Help cog reloaded.", delete_after=10)
        except Exception as e:
            await ctx.send(f"❌ Failed to reload help cog: {e}", delete_after=10)
