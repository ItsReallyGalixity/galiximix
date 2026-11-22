"""
Advanced Quote Module

Creates beautiful quote images from disnake messages.
Supports multiple styles, custom backgrounds, and quote saving.

Commands:
- !quote - Create a quote image
- !quotestyle - Set default quote style
- !quotebg - Set custom background
- !savedquotes - View saved quotes
- !savequote - Save a quote
- !deletequote - Delete a saved quote

Features:
- Multiple style presets (1-4)
- Custom background images
- Emoji and mention rendering
- Quote saving/favorites
- Multiple export formats
"""

import asyncio
import io
import json
import os
import random
import re
from datetime import datetime
from pathlib import Path
from typing import Optional

import aiohttp
import disnake
from disnake.ext import commands
from utils.permissions import is_bot_owner
from PIL import Image, ImageDraw, ImageFont

# Configuration
CONFIG_DIR = Path("modules/config")
QUOTE_CONFIG = CONFIG_DIR / "quote_config.json"
FONTS_DIR = Path("fonts")

# Default themes
THEMES = {
    "dark": {
        "bg": (24, 25, 28),
        "text": (255, 255, 255),
        "author": (255, 255, 255),
        "accent": (185, 187, 190),
        "overlay": (24, 25, 28, 200)
    },
    "light": {
        "bg": (255, 255, 255),
        "text": (35, 39, 42),
        "author": (35, 39, 42),
        "accent": (116, 127, 131),
        "overlay": (255, 255, 255, 220)
    },
    "blue": {
        "bg": (30, 40, 80),
        "text": (255, 255, 255),
        "author": (180, 200, 255),
        "accent": (88, 101, 242),
        "overlay": (30, 40, 80, 200)
    },
    "sunset": {
        "bg": (45, 25, 60),
        "text": (255, 200, 150),
        "author": (255, 150, 100),
        "accent": (255, 100, 100),
        "overlay": (45, 25, 60, 200)
    },
    "forest": {
        "bg": (20, 50, 30),
        "text": (200, 255, 200),
        "author": (150, 255, 150),
        "accent": (100, 200, 100),
        "overlay": (20, 50, 30, 200)
    },
    "midnight": {
        "bg": (10, 10, 20),
        "text": (150, 200, 255),
        "author": (100, 150, 255),
        "accent": (50, 100, 200),
        "overlay": (10, 10, 20, 200)
    }
}

# Style presets
STYLE_PRESETS = {
    "1": {"theme": "dark", "font_size": 36, "avatar_size": 100, "layout": "classic"},
    "2": {"theme": "light", "font_size": 32, "avatar_size": 80, "layout": "modern"},
    "3": {"theme": "blue", "font_size": 38, "avatar_size": 110, "layout": "bold"},
    "4": {"theme": "sunset", "font_size": 34, "avatar_size": 90, "layout": "elegant"},
    "5": {"theme": "forest", "font_size": 36, "avatar_size": 100, "layout": "natural"},
    "6": {"theme": "midnight", "font_size": 35, "avatar_size": 95, "layout": "night"},
}


def load_config() -> dict:
    """Load quote configuration."""
    if QUOTE_CONFIG.exists():
        try:
            with open(QUOTE_CONFIG, "r") as f:
                return json.load(f)
        except Exception:
            pass
    return {
        "user_settings": {},  # user_id -> {"style": "1", "bg": "default"}
        "saved_quotes": {},  # quote_id -> quote_data
    }


def save_config(config: dict):
    """Save quote configuration."""
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    with open(QUOTE_CONFIG, "w") as f:
        json.dump(config, f, indent=2)


class Quote(commands.Cog):
    """Advanced Quote Generator."""
    
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.config = load_config()
        self.fonts_loaded = False
    
    def _save_config(self):
        """Save configuration."""
        save_config(self.config)
    
    def _ensure_fonts(self):
        """Ensure fonts are available."""
        if self.fonts_loaded:
            return
        
        # Check for bundled fonts
        font_paths = [
            FONTS_DIR / "NotoSans-Regular.ttf",
            FONTS_DIR / "DejaVuSans.ttf",
            Path("NotoSans-Regular.ttf"),
            Path("DejaVuSans.ttf"),
        ]
        
        self.font_path = None
        for fp in font_paths:
            if fp.exists():
                self.font_path = str(fp)
                break
        
        if not self.font_path:
            self.font_path = None  # Will use default
        
        self.fonts_loaded = True
    
    def _get_font(self, size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
        """Get font at specified size."""
        self._ensure_fonts()
        try:
            if self.font_path:
                return ImageFont.truetype(self.font_path, size)
        except Exception:
            pass
        return ImageFont.load_default()
    
    def _parse_message_link(self, text: str, ctx) -> Optional[disnake.Message]:
        """Parse message link or ID and return the message."""
        # Try to extract message ID
        msg_id = None
        
        # Check for message link
        match = re.search(r"(\d{17,20})", text)
        if match:
            msg_id = int(match.group(1))
        
        if not msg_id:
            return None
        
        # Try to fetch from current channel
        try:
            return asyncio.run_coroutine_threadsafe(
                ctx.channel.fetch_message(msg_id),
                self.bot.loop
            ).result(timeout=5)
        except Exception:
            return None
    
    def _process_text(self, text: str, guild: Optional[disnake.Guild]) -> str:
        """Process text for display (mentions, emojis)."""
        if not text:
            return ""
        
        # Replace user mentions
        def replace_user(m):
            user_id = int(m.group(1))
            if guild:
                member = guild.get_member(user_id)
                if member:
                    return f"@{member.display_name}"
            return f"@User"
        
        text = re.sub(r'<@!?(\d+)>', replace_user, text)
        
        # Replace role mentions
        def replace_role(m):
            role_id = int(m.group(1))
            if guild:
                role = guild.get_role(role_id)
                if role:
                    return f"@{role.name}"
            return f"@Role"
        
        text = re.sub(r'<@&(\d+)>', replace_role, text)
        
        # Replace channel mentions
        def replace_channel(m):
            channel_id = int(m.group(1))
            if guild:
                channel = guild.get_channel(channel_id)
                if channel:
                    return f"#{channel.name}"
            return f"#Channel"
        
        text = re.sub(r'<#(\d+)>', replace_channel, text)
        
        # Clean up remaining mentions
        text = text.replace("<@", "@")
        text = text.replace("<!", "@")
        text = text.replace("&", "")
        text = text.replace(">", "")
        
        return text
    
    async def _download_avatar(self, url:
        str) -> Optional[Image.Image]:
        """Download and return avatar image."""
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(url) as resp:
                    if resp.status == 200:
                        data = await resp.read()
                        return Image.open(io.BytesIO(data)).convert("RGBA")
        except Exception as e:
            print(f"[Quote] Failed to download avatar: {e}")
        return None
    
    def _create_quote_image(
        self,
        text: str,
        author: str,
        avatar: Optional[Image.Image],
        theme_name: str,
        style: dict,
    ) -> io.BytesIO:
        """Create quote image using PIL."""
        
        # Get theme colors
        theme = THEMES.get(theme_name, THEMES["dark"])
        
        # Image dimensions
        width, height = 900, 400
        
        # Create base image
        img = Image.new("RGBA", (width, height), theme["bg"])
        draw = ImageDraw.Draw(img)
        
        # Add gradient overlay
        for y in range(height):
            alpha = int(180 * (y / height))
            color = (*theme["overlay"][:3], min(255, alpha + 55))
            draw.line([(0, y), (width, y)], fill=color)
        
        # Draw avatar circle
        avatar_size = style.get("avatar_size", 100)
        avatar_x, avatar_y = 50, height // 2 - avatar_size // 2
        
        if avatar:
            # Resize and make circular
            avatar = avatar.resize((avatar_size, avatar_size), Image.Resampling.LANCZOS)
            mask = Image.new("L", (avatar_size, avatar_size), 0)
            mask_draw = ImageDraw.Draw(mask)
            mask_draw.ellipse([(0, 0), (avatar_size, avatar_size)], fill=255)
            
            # Create circular avatar
            output = Image.new("RGBA", (avatar_size, avatar_size), (0, 0, 0, 0))
            output.paste(avatar, (0, 0))
            output.putalpha(mask)
            
            # Paste avatar
            img.paste(output, (avatar_x, avatar_y), output)
        else:
            # Draw placeholder circle
            draw.ellipse(
                [(avatar_x, avatar_y), (avatar_x + avatar_size, avatar_y + avatar_size)],
                outline=theme["accent"],
                width=3
            )
        
        # Draw text
        text_x = avatar_x + avatar_size + 40
        text_width = width - text_x - 40
        
        # Get fonts
        font_size = style.get("font_size", 36)
        title_font = self._get_font(font_size, bold=True)
        author_font = self._get_font(font_size - 6, bold=True)
        date_font = self._get_font(20)
        
        # Draw quote text with word wrap
        wrapped_text = self._wrap_text(text, title_font, text_width - 20)
        y_offset = height // 2 - (len(wrapped_text) * font_size) // 2
        
        for line in wrapped_text:
            draw.text((text_x, y_offset), line, font=title_font, fill=theme["text"])
            y_offset += font_size + 4
        
        # Draw author
        author_y = y_offset + 10
        draw.text((text_x, author_y), f"— {author}", font=author_font, fill=theme["author"])
        
        # Draw watermark
        watermark_font = self._get_font(14)
        draw.text(
            (width - 150, height - 30),
            "Galiximix",
            font=watermark_font,
            fill=theme["accent"]
        )
        
        # Save to bytes
        output = io.BytesIO()
        img.save(output, format="PNG")
        output.seek(0)
        
        return output
    
    def _wrap_text(self, text: str, font: ImageFont.FreeTypeFont, max_width: int) -> list:
        """Wrap text to fit within max width."""
        words = text.split()
        lines = []
        current_line = []
        
        for word in words:
            test_line = " ".join(current_line + [word])
            try:
                bbox = font.getbbox(test_line)
                width = bbox[2] - bbox[0]
            except Exception:
                width = len(test_line) * 10
            
            if width <= max_width:
                current_line.append(word)
            else:
                if current_line:
                    lines.append(" ".join(current_line))
                current_line = [word]
        
        if current_line:
            lines.append(" ".join(current_line))
        
        return lines if lines else [text[:50] + "..."]
    
    async def _fetch_message(self, ctx, message_arg:
        str) -> Optional[disnake.Message]:
        """Fetch message from link, ID, or reply."""
        quoted_message = None
        
        # Check for reply
        if hasattr(ctx.message, 'reference') and ctx.message.reference:
            ref = ctx.message.reference
            if ref.resolved:
                quoted_message = ref.resolved
            elif ref.message_id:
                try:
                    quoted_message = await ctx.channel.fetch_message(ref.message_id)
                except Exception:
                    pass
        
        # Check for message link/ID in argument
        if not quoted_message and message_arg:
            match = re.search(r"(\d{17,20})", message_arg)
            if match:
                msg_id = int(match.group(1))
                try:
                    quoted_message = await ctx.channel.fetch_message(msg_id)
                except Exception:
                    pass
        
        return quoted_message
    
    # -------------------- Commands --------------------
    
    @commands.command(
        name="quote",
        description="Create a quote image from a message"
    )
    async def quote(self, ctx, message:
        str = None, *, options: str = None):
        """Create a quote image.
        
        Usage:
        - !quote - Quote a replied message
        - !quote <message_id>
        - !quote <message_link>
        - !quote <message_id> style:2
        """
        # Fetch message
        quoted_message = await self._fetch_message(ctx, message)
        
        # Also check options for message ID
        if not quoted_message and options:
            quoted_message = await self._fetch_message(ctx, options)
        
        # Use command text as quote if no message found
        if not quoted_message:
            quote_text = message or options or "Hello, world!"
            author = ctx.author.display_name
            avatar = None
            try:
                avatar = await self._download_avatar(str(ctx.author.display_avatar.url))
            except Exception:
                pass
            timestamp = datetime.now().strftime("%b %d, %Y")
        else:
            quote_text = quoted_message.content or "(No text)"
            author = quoted_message.author.display_name
            timestamp = quoted_message.created_at.strftime("%b %d, %Y")
            try:
                avatar = await self._download_avatar(str(quoted_message.author.display_avatar.url))
            except Exception:
                avatar = None
        
        # Parse options for style
        theme_name = "dark"
        if options:
            options_lower = options.lower()
            
            # Check for style
            if "style:" in options_lower:
                style_num = options_lower.split("style:")[-1].strip().split()[0]
                if style_num in STYLE_PRESETS:
                    theme_name = STYLE_PRESETS[style_num]["theme"]
            
            # Check for theme name
            for theme in THEMES:
                if theme in options_lower:
                    theme_name = theme
                    break
        
        # Get style settings
        style = STYLE_PRESETS.get("1", STYLE_PRESETS["dark"])
        
        # Create image
        async with ctx.typing():
            image_bytes = await asyncio.to_thread(
                self._create_quote_image,
                quote_text[:500],  # Limit text length
                author,
                avatar,
                theme_name,
                style
            )

        # Send image
        file = disnake.File(fp=image_bytes, filename="quote.png")
        await ctx.send(file=file)

    @commands.slash_command(
        name="quote",
        description="Quote image tools (user-installable).",
        install_types=disnake.ApplicationInstallTypes.all(),
        contexts=disnake.InteractionContextTypes(guild=True, bot_dm=True, private_channel=True),
    )
    async def quote_user(self, inter: disnake.ApplicationCommandInteraction):
        pass

    @quote_user.sub_command(name="create", description="Create a quote image from a message")
    async def quote_create_user(self, inter: disnake.ApplicationCommandInteraction, message:
        str = None, options: str = None):
        """Create a quote image (slash / user-install version)."""
        await inter.response.defer()

        quoted_message = await self._fetch_message(inter, message)
        if not quoted_message and options:
            quoted_message = await self._fetch_message(inter, options)

        if not quoted_message:
            quote_text = message or options or "Hello, world!"
            author = inter.author.display_name
            avatar = None
            try:
                avatar = await self._download_avatar(str(inter.author.display_avatar.url))
            except Exception:
                pass
        else:
            quote_text = quoted_message.content or "(No text)"
            author = quoted_message.author.display_name
            try:
                avatar = await self._download_avatar(str(quoted_message.author.display_avatar.url))
            except Exception:
                avatar = None

        theme_name = "dark"
        if options:
            options_lower = options.lower()
            if "style:" in options_lower:
                style_num = options_lower.split("style:")[-1].strip().split()[0]
                if style_num in STYLE_PRESETS:
                    theme_name = STYLE_PRESETS[style_num]["theme"]
            for theme in THEMES:
                if theme in options_lower:
                    theme_name = theme
                    break

        style = STYLE_PRESETS.get("1", STYLE_PRESETS["dark"])

        image_bytes = await asyncio.to_thread(
            self._create_quote_image,
            quote_text[:500],
            author,
            avatar,
            theme_name,
            style
        )

        file = disnake.File(fp=image_bytes, filename="quote.png")
        await inter.send(file=file)

    @commands.command(
        name="quotestyle",
        aliases=["qstyle"],
        description="Set your default quote style"
    )
    async def quote_style(self, ctx, style_num:
        str = None):
        """Set your default quote style (1-6).
        
        Styles:
        1 - Dark (classic)
        2 - Light (modern)
        3 - Blue (bold)
        4 - Sunset (warm)
        5 - Forest (natural)
        6 - Midnight (night)
        """
        if not style_num:
            current = self.config.get("user_settings", {}).get(str(ctx.author.id), {}).get("style", "1")
            embed = disnake.Embed(
                title="🎨 Quote Styles",
                description=f"Your current style: **{current}**\n\n"
                           "Available styles:\n"
                           "1 - Dark (classic)\n"
                           "2 - Light (modern)\n"
                           "3 - Blue (bold)\n"
                           "4 - Sunset (warm)\n"
                           "5 - Forest (natural)\n"
                           "6 - Midnight (night)\n\n"
                           "Use `!quotestyle <number>` to set.",
                color=disnake.Color.blue()
            )
            await ctx.send(embed=embed)
            return
        
        if style_num not in STYLE_PRESETS:
            await ctx.send("❌ Invalid style. Use 1-6.", delete_after=10)
            return
        
        if "user_settings" not in self.config:
            self.config["user_settings"] = {}
        
        user_id = str(ctx.author.id)
        if user_id not in self.config["user_settings"]:
            self.config["user_settings"][user_id] = {}
        
        self.config["user_settings"][user_id]["style"] = style_num
        self._save_config()
        
        theme = THEMES[STYLE_PRESETS[style_num]["theme"]]
        embed = disnake.Embed(
            title="✅ Style Set!",
            description=f"Your quote style is now **{style_num}** ({STYLE_PRESETS[style_num]['theme']})",
            color=disnake.Color.green()
        )
        await ctx.send(embed=embed)

    @quote_user.sub_command(name="style", description="Set your default quote style")
    async def quote_style_user(self, inter: disnake.ApplicationCommandInteraction, style_num:
        str = None):
        """Set your default quote style (1-6)."""
        if not style_num:
            current = self.config.get("user_settings", {}).get(str(inter.author.id), {}).get("style", "1")
            embed = disnake.Embed(
                title="🎨 Quote Styles",
                description=f"Your current style: **{current}**\n\n"
                           "Available styles:\n"
                           "1 - Dark (classic)\n"
                           "2 - Light (modern)\n"
                           "3 - Blue (bold)\n"
                           "4 - Sunset (warm)\n"
                           "5 - Forest (natural)\n"
                           "6 - Midnight (night)\n\n"
                           "Use `/quote style <number>` to set.",
                color=disnake.Color.blue()
            )
            await inter.send(embed=embed)
            return

        if style_num not in STYLE_PRESETS:
            await inter.send("❌ Invalid style. Use 1-6.", ephemeral=True)
            return

        if "user_settings" not in self.config:
            self.config["user_settings"] = {}

        user_id = str(inter.author.id)
        if user_id not in self.config["user_settings"]:
            self.config["user_settings"][user_id] = {}

        self.config["user_settings"][user_id]["style"] = style_num
        self._save_config()

        embed = disnake.Embed(
            title="✅ Style Set!",
            description=f"Your quote style is now **{style_num}** ({STYLE_PRESETS[style_num]['theme']})",
            color=disnake.Color.green()
        )
        await inter.send(embed=embed)

    @commands.command(
        name="quotetheme",
        aliases=["qtheme"],
        description="View available quote themes"
    )
    async def quote_theme(self, ctx):
        """View all available quote themes."""
        embed = disnake.Embed(
            title="🎨 Available Themes",
            description="",
            color=disnake.Color.blue()
        )
        
        for name, theme in THEMES.items():
            # Create a small color preview
            r, g, b = theme["bg"]
            embed.add_field(
                name=name.capitalize(),
                value=f"Preview: RGB({r},{g},{b})",
                inline=True
            )
        
        await ctx.send(embed=embed)

    @quote_user.sub_command(name="theme", description="View available quote themes")
    async def quote_theme_user(self, inter: disnake.ApplicationCommandInteraction):
        """View all available quote themes (slash / user-install version)."""
        embed = disnake.Embed(
            title="🎨 Available Themes",
            description="",
            color=disnake.Color.blue()
        )

        for name, theme in THEMES.items():
            r, g, b = theme["bg"]
            embed.add_field(
                name=name.capitalize(),
                value=f"Preview: RGB({r},{g},{b})",
                inline=True
            )

        await inter.send(embed=embed)

    @commands.command(
        name="savequote",
        aliases=["sq"],
        description="Save a quote to your collection"
    )
    async def save_quote(
        self,
        ctx,
        message: str = None,
        *,
        name: str = None
    ):
        """Save a quote for later.
        
        Usage: !savequote <message_id> <name>
        """
        quoted_message = await self._fetch_message(ctx, message)
        
        if not quoted_message:
            await ctx.send("❌ Could not find message to save.", delete_after=10)
            return
        
        quote_id = f"q_{ctx.author.id}_{datetime.now().timestamp()}"
        
        if "saved_quotes" not in self.config:
            self.config["saved_quotes"] = {}
        
        quote_name = name or f"Quote {len(self.config['saved_quotes']) + 1}"

        self.config["saved_quotes"][quote_id] = {
            "id": quote_id,
            "text": quoted_message.content,
            "author": quoted_message.author.display_name,
            "author_id": quoted_message.author.id,
            "saved_by": ctx.author.id,
            "saved_at": datetime.now().isoformat(),
            "name": quote_name,
            "guild_id": ctx.guild.id if ctx.guild else None,
        }
        
        self._save_config()
        
        embed = disnake.Embed(
            title="✅ Quote Saved!",
            description=f'Saved as "{quote_name}"\n'
                       f'Use `!quote {quote_id}` to display it.',
            color=disnake.Color.green()
        )
        await ctx.send(embed=embed)

    @quote_user.sub_command(name="save", description="Save a quote to your collection")
    async def save_quote_user(
        self,
        inter: disnake.ApplicationCommandInteraction,
        message: str = None,
        name: str = None,
    ):
        """Save a quote for later (slash / user-install version)."""
        quoted_message = await self._fetch_message(inter, message)

        if not quoted_message:
            await inter.send("❌ Could not find message to save.", ephemeral=True)
            return

        quote_id = f"q_{inter.author.id}_{datetime.now().timestamp()}"

        if "saved_quotes" not in self.config:
            self.config["saved_quotes"] = {}

        quote_name = name or f"Quote {len(self.config['saved_quotes']) + 1}"

        self.config["saved_quotes"][quote_id] = {
            "id": quote_id,
            "text": quoted_message.content,
            "author": quoted_message.author.display_name,
            "author_id": quoted_message.author.id,
            "saved_by": inter.author.id,
            "saved_at": datetime.now().isoformat(),
            "name": quote_name,
            "guild_id": inter.guild.id if inter.guild else None,
        }

        self._save_config()

        embed = disnake.Embed(
            title="✅ Quote Saved!",
            description=f'Saved as "{quote_name}"\n'
                       f'Use `/quote create {quote_id}` to display it.',
            color=disnake.Color.green()
        )
        await inter.send(embed=embed)

    @commands.command(
        name="savedquotes",
        aliases=["mysquotes", "sqlist"],
        description="View your saved quotes"
    )
    async def saved_quotes(self, ctx):
        """View your saved quotes."""
        user_quotes = [
            q for q in self.config.get("saved_quotes", {}).values()
            if q.get("saved_by") == ctx.author.id
        ]
        
        if not user_quotes:
            await ctx.send("📭 You haven't saved any quotes yet!")
            return
        
        embed = disnake.Embed(
            title="💾 Your Saved Quotes",
            color=disnake.Color.blue()
        )
        
        for q in user_quotes[:10]:  # Show first 10
            text_preview = q.get("text", "")[:50]
            if len(q.get("text", "")) > 50:
                text_preview += "..."
            embed.add_field(
                name=f"#{q.get('name', 'Unnamed')}",
                value=f'"{text_preview}"\n- {q.get("author", "Unknown")}',
                inline=False
            )
        
        if len(user_quotes) > 10:
            embed.set_footer(text=f"Showing 10 of {len(user_quotes)} quotes")
        
        await ctx.send(embed=embed)

    @quote_user.sub_command(name="list", description="View your saved quotes")
    async def saved_quotes_user(self, inter: disnake.ApplicationCommandInteraction):
        """View your saved quotes (slash / user-install version)."""
        user_quotes = [
            q for q in self.config.get("saved_quotes", {}).values()
            if q.get("saved_by") == inter.author.id
        ]

        if not user_quotes:
            await inter.send("📭 You haven't saved any quotes yet!", ephemeral=True)
            return

        embed = disnake.Embed(
            title="💾 Your Saved Quotes",
            color=disnake.Color.blue()
        )

        for q in user_quotes[:10]:
            text_preview = q.get("text", "")[:50]
            if len(q.get("text", "")) > 50:
                text_preview += "..."
            embed.add_field(
                name=f"#{q.get('name', 'Unnamed')}",
                value=f'"{text_preview}"\n- {q.get("author", "Unknown")}',
                inline=False
            )

        if len(user_quotes) > 10:
            embed.set_footer(text=f"Showing 10 of {len(user_quotes)} quotes")

        await inter.send(embed=embed)

    @commands.command(
        name="deletequote",
        aliases=["dq"],
        description="Delete a saved quote"
    )
    async def delete_quote(self, ctx, quote_id:
        str):
        """Delete a saved quote by ID."""
        quotes = self.config.get("saved_quotes", {})
        
        if quote_id not in quotes:
            await ctx.send("❌ Quote not found.", delete_after=10)
            return
        
        quote = quotes[quote_id]

        is_admin = bool(getattr(ctx.author, "guild_permissions", None) and ctx.author.guild_permissions.administrator)
        if (
            quote.get("saved_by") != ctx.author.id
            and not is_admin
            and not is_bot_owner(ctx.author)
        ):
            await ctx.send("❌ You can only delete your own quotes.", delete_after=10)
            return

        del quotes[quote_id]
        self._save_config()

        await ctx.send(f"✅ Quote deleted!", delete_after=10)

    @quote_user.sub_command(name="delete", description="Delete a saved quote")
    async def delete_quote_user(self, inter: disnake.ApplicationCommandInteraction, quote_id:
        str):
        """Delete a saved quote by ID (slash / user-install version)."""
        quotes = self.config.get("saved_quotes", {})

        if quote_id not in quotes:
            await inter.send("❌ Quote not found.", ephemeral=True)
            return

        quote = quotes[quote_id]

        is_admin = bool(getattr(inter.author, "guild_permissions", None) and inter.author.guild_permissions.administrator)
        if (
            quote.get("saved_by") != inter.author.id
            and not is_admin
            and not is_bot_owner(inter.author)
        ):
            await inter.send("❌ You can only delete your own quotes.", ephemeral=True)
            return

        del quotes[quote_id]
        self._save_config()

        await inter.send("✅ Quote deleted!", ephemeral=True)


def setup(bot: commands.Bot):
    bot.add_cog(Quote(bot))
