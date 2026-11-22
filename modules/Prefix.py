"""
Per-guild prefix management commands.

Commands:
- setprefix <prefix>  (Administrator only)
- showprefix          (Shows current prefix)
- resetprefix         (Administrator only, removes custom prefix)

Prefixes are stored in `Servers/prefixes.json` as a mapping guild_id -> prefix.
"""
import os
import json
from pathlib import Path
import disnake
from disnake.ext import commands

BASE_DIR = Path(__file__).resolve().parents[1]
PREFIXES_PATH = BASE_DIR / "Servers" / "prefixes.json"


def load_prefixes() -> dict:
    if not PREFIXES_PATH.exists():
        return {}
    try:
        with PREFIXES_PATH.open("r", encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return {}


def save_prefixes(data: dict) -> None:
    PREFIXES_PATH.parent.mkdir(parents=True, exist_ok=True)
    with PREFIXES_PATH.open("w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)


class PrefixCog(commands.Cog):
    """Commands to manage per-guild command prefixes."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @commands.slash_command(name="setprefix", description="Set this server's command prefix")
    @commands.has_guild_permissions(administrator=True)
    async def setprefix(self, ctx, *, new_prefix:
        str):
        """Set a custom prefix for the current guild. Administrator only."""
        if not ctx.guild:
            return await ctx.send("❌ This command can only be used in a server.", delete_after=10)

        new_prefix = new_prefix.strip()
        if not new_prefix:
            return await ctx.send("❌ Prefix cannot be empty.", delete_after=10)
        if len(new_prefix) > 10:
            return await ctx.send("❌ Prefix is too long (max 10 characters).", delete_after=10)

        data = load_prefixes()
        data[str(ctx.guild.id)] = new_prefix
        try:
            save_prefixes(data)
        except Exception as exc:
            return await ctx.send(f"❌ Failed to save prefix: {exc}", delete_after=10)

        # Verify file was written and report back absolute path (useful in Docker)
        try:
            abspath = str(PREFIXES_PATH.resolve())
            with PREFIXES_PATH.open("r", encoding="utf-8") as fh:
                saved = json.load(fh)
            saved_val = saved.get(str(ctx.guild.id))
        except Exception as exc:
            return await ctx.send(f"⚠️ Prefix saved but verification failed: {exc}", delete_after=10)

        if saved_val == new_prefix:
            await ctx.send(f"✅ Prefix for **{ctx.guild.name}** set to: `{new_prefix}`\nSaved to: `{abspath}`", delete_after=10)
        else:
            await ctx.send(f"⚠️ Prefix reported as set but verification mismatch. Intended: `{new_prefix}`, on disk: `{saved_val}`\nPath: `{abspath}`", delete_after=10)

    @commands.slash_command(name="showprefix", description="Show this server's current prefix")
    async def showprefix(self, ctx):
        """Display the effective prefix for this server (or global/default)."""
        env = os.getenv("PREFIX")
        if env:
            return await ctx.send(f"🔒 Global prefix is locked to the environment: `{env}`")

        guild_prefix = None
        if ctx.guild:
            data = load_prefixes()
            guild_prefix = data.get(str(ctx.guild.id))

        if guild_prefix:
            await ctx.send(f"🔧 This server's custom prefix is: `{guild_prefix}`\nYou can still mention the bot as a prefix.")
            return

        # Fallback to bot_config default
        try:
            from bot import load_bot_config

            cfg = load_bot_config()
            default = cfg.get("prefix", "!")
        except Exception:
            default = "!"

        await ctx.send(f"ℹ️ This server uses the default prefix: `{default}`\nYou can set a custom prefix with `/setprefix <prefix>` (Admin only).")

    @commands.slash_command(name="resetprefix", description="Reset this server's prefix to the default")
    @commands.has_guild_permissions(administrator=True)
    async def resetprefix(self, ctx):
        """Remove a custom prefix for the current guild (Administrator only)."""
        if not ctx.guild:
            return await ctx.send("❌ This command can only be used in a server.", delete_after=10)

        data = load_prefixes()
        gid = str(ctx.guild.id)
        if gid in data:
            data.pop(gid)
            save_prefixes(data)
            await ctx.send(f"✅ Custom prefix removed. This server now uses the default prefix.", delete_after=10)
        else:
            await ctx.send(f"ℹ️ This server does not have a custom prefix set.")


def setup(bot: commands.Bot) -> None:
    bot.add_cog(PrefixCog(bot))

