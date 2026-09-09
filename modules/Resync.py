# Resync.py
"""
Resync/Reload cog - Allows reloading modules without restarting the bot
Developer-only commands for bot maintenance
"""

import disnake
from disnake.ext import commands
from disnake import app_commands
import os
import sys
from typing import Literal, Optional

# Developer user ID - only this user can use resync commands
DEVELOPER_IDS = {1482252830407528502, 1511833091717464176}


def is_developer():
    """Check if the user is the developer."""
    async def predicate(ctx):
        if ctx.author.id not in DEVELOPER_IDS:
            await ctx.send("❌ This command is restricted to the bot developer only.", ephemeral=True)
            return False
        return True
    return commands.check(predicate)


class Resync(commands.Cog):
    """Commands to reload modules and sync commands without restarting."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @commands.slash_command(
        name="reload",
        description="Reload a specific module/cog"
    )
    @is_developer()
    async def reload_module(self, ctx, module:
        str):
        """Reload a specific module by name (without .py extension)."""
        try:
            # Convert module name to proper format
            if not module.startswith("modules."):
                module_name = f"modules.{module}"
            else:
                module_name = module
            
            # Remove .py if included
            module_name = module_name.replace(".py", "")
            
            self.bot.reload_extension(module_name)
            await ctx.send(f"✅ Successfully reloaded `{module_name}`", ephemeral=True)
        except commands.ExtensionNotLoaded:
            await ctx.send(f"❌ Module `{module_name}` is not loaded!", ephemeral=True)
        except commands.ExtensionNotFound:
            await ctx.send(f"❌ Module `{module_name}` not found!", ephemeral=True)
        except Exception as e:
            await ctx.send(f"❌ Error reloading `{module_name}`: {str(e)}", ephemeral=True)

    @commands.slash_command(
        name="reload_all",
        description="Reload all modules/cogs"
    )
    @is_developer()
    async def reload_all_modules(self, ctx):
        """Reload all loaded modules."""
        await ctx.response.defer(ephemeral=True)
        
        # Get list of all loaded extensions
        loaded_extensions = list(self.bot.extensions.keys())
        
        success = []
        failed = []
        
        for ext in loaded_extensions:
            try:
                self.bot.reload_extension(ext)
                success.append(ext)
            except Exception as e:
                failed.append(f"{ext}: {str(e)}")
        
        # Build response
        response = "**🔄 Reload All Results:**\n\n"
        
        if success:
            response += f"✅ **Successfully reloaded ({len(success)}):**\n"
            response += "\n".join(f"• `{ext}`" for ext in success[:10])
            if len(success) > 10:
                response += f"\n• ... and {len(success) - 10} more"
            response += "\n\n"
        
        if failed:
            response += f"❌ **Failed to reload ({len(failed)}):**\n"
            response += "\n".join(f"• `{fail}`" for fail in failed[:5])
            if len(failed) > 5:
                response += f"\n• ... and {len(failed) - 5} more"
        
        if not failed:
            response += "✅ All modules reloaded successfully!"
        
        await ctx.send(response, ephemeral=True)

    @commands.slash_command(
        name="sync",
        description="Resync slash commands globally or for current guild"
    )
    @is_developer()
    async def resync_commands(
        self, 
        ctx,
        scope: Optional[Literal["global", "guild"]] = "guild"
    ):
        """Resync application commands."""
        await ctx.response.defer(ephemeral=True)
        
        try:
            if scope == "global":
                await self.bot._sync_application_commands()
                await ctx.send(
                    "✅ Synced application commands globally.\n"
                    f"⚠️ Global syncs can take up to 1 hour to propagate.",
                    ephemeral=True
                )
            else:
                guild = ctx.guild
                if not guild:
                    return await ctx.send("❌ This command must be used in a server for guild sync.", ephemeral=True)
                
                await self.bot._sync_application_commands()
                await ctx.send(
                    "✅ Synced application commands for this server.\n"
                    f"Commands should be available immediately.",
                    ephemeral=True
                )
        except Exception as e:
            await ctx.send(f"❌ Error syncing commands: {str(e)}", ephemeral=True)

    @commands.slash_command(
        name="list_modules",
        description="List all loaded modules"
    )
    @is_developer()
    async def list_modules(self, ctx):
        """List all currently loaded modules."""
        loaded_extensions = list(self.bot.extensions.keys())
        
        if not loaded_extensions:
            return await ctx.send("❌ No modules loaded!", ephemeral=True)
        
        # Sort and format
        loaded_extensions.sort()
        
        embed = disnake.Embed(
            title="📦 Loaded Modules",
            description=f"Currently loaded: **{len(loaded_extensions)}** modules",
            color=disnake.Color.blurple()
        )
        
        # Split into chunks if too many
        module_list = "\n".join(f"• `{ext}`" for ext in loaded_extensions[:25])
        if len(loaded_extensions) > 25:
            module_list += f"\n\n... and {len(loaded_extensions) - 25} more modules"
        
        embed.add_field(name="Modules", value=module_list, inline=False)
        embed.set_footer(text="Use /reload <module> to reload a specific module")
        
        await ctx.send(embed=embed, ephemeral=True)

    @commands.slash_command(
        name="load",
        description="Load a module that isn't currently loaded"
    )
    @is_developer()
    async def load_module(self, ctx, module:
        str):
        """Load a module that isn't currently loaded."""
        try:
            # Convert module name to proper format
            if not module.startswith("modules."):
                module_name = f"modules.{module}"
            else:
                module_name = module
            
            # Remove .py if included
            module_name = module_name.replace(".py", "")
            
            self.bot.load_extension(module_name)
            await ctx.send(f"✅ Successfully loaded `{module_name}`", ephemeral=True)
        except commands.ExtensionAlreadyLoaded:
            await ctx.send(f"❌ Module `{module_name}` is already loaded! Use `/reload {module}` instead.", ephemeral=True)
        except commands.ExtensionNotFound:
            await ctx.send(f"❌ Module `{module_name}` not found!", ephemeral=True)
        except Exception as e:
            await ctx.send(f"❌ Error loading `{module_name}`: {str(e)}", ephemeral=True)

    @commands.slash_command(
        name="unload",
        description="Unload a currently loaded module"
    )
    @is_developer()
    async def unload_module(self, ctx, module:
        str):
        """Unload a currently loaded module."""
        try:
            # Convert module name to proper format
            if not module.startswith("modules."):
                module_name = f"modules.{module}"
            else:
                module_name = module
            
            # Remove .py if included
            module_name = module_name.replace(".py", "")
            
            # Don't allow unloading this cog
            if module_name == "modules.Resync":
                return await ctx.send("❌ Cannot unload the Resync module!", ephemeral=True)
            
            self.bot.unload_extension(module_name)
            await ctx.send(f"✅ Successfully unloaded `{module_name}`", ephemeral=True)
        except commands.ExtensionNotLoaded:
            await ctx.send(f"❌ Module `{module_name}` is not loaded!", ephemeral=True)
        except Exception as e:
            await ctx.send(f"❌ Error unloading `{module_name}`: {str(e)}", ephemeral=True)


def setup(bot: commands.Bot):
    """Load the Resync cog."""
    bot.add_cog(Resync(bot))
    print("[OK] Resync cog loaded - Module management ready")

