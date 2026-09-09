# --------------------------------------------------------------------------- #

# Ensure imports are before usage
import os
# Path to the verification config file
VERIFICATION_CONFIG_FILE = os.path.join("Servers", "verification_config.json")
# --------------------------------------------------------------------------- #
#  Server Owner Restriction Decorator                                         #
# --------------------------------------------------------------------------- #
import json
def load_json(path, default=None):
    if not os.path.exists(path):
        return default if default is not None else {}
    with open(path, 'r', encoding='utf-8') as f:
        return json.load(f)
def save_json(path, data):
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
import disnake
from disnake import ui
from disnake.ext import commands
from datetime import datetime, timezone
from typing import Optional
from utils.permissions import is_bot_owner

def owner_only():
    async def predicate(ctx):
        # Only allow the server owner
        return is_bot_owner(getattr(ctx, "author", None)) or (
            ctx.guild is not None and ctx.author.id == ctx.guild.owner_id
        )
    return commands.check(predicate)

# Button-only VerificationButton
async def handle_successful_verification(cog:
    "VerificationCog", interaction: disnake.Interaction, challenge_name: str):
    """Legacy handler retained for compatibility; no-op for simplified one-click flow."""
    return False


# --------------------------------------------------------------------------- #
#  Simplified (VaultCord-style) Flow (No Captcha Modals)                      #
# --------------------------------------------------------------------------- #
# Captcha/unscramble challenges removed to streamline verification similar to
# VaultCord approach: direct role grant + optional backup guild invite.
# --------------------------------------------------------------------------- #
# Role selection UI removed: verification is one-click (assign verified role and remove unverified role)


# --------------------------------------------------------------------------- #
#  Verification Button                                                        #
# --------------------------------------------------------------------------- #
class VerificationButton(ui.View):
    """Persistent verification button."""
    
    def __init__(self, cog: "VerificationCog"):
        super().__init__(timeout=None)
        self.cog = cog
    
    @ui.button(label="✅ Verify", style=disnake.ButtonStyle.success, custom_id="verify_button")
    async def verify_button(self, button: ui.Button, interaction: disnake.Interaction):
        """One-click verification: assign verified role and remove unverified role."""
        guild = interaction.guild
        if guild is None:
            await interaction.response.send_message("❌ This command must be used in a guild.", ephemeral=True)
            return

        guild_id = str(guild.id)
        if self.cog:
            config = self.cog.verification_config.get(guild_id, {})
        else:
            config = load_json(VERIFICATION_CONFIG_FILE, {}).get(guild_id, {})

        verified_role_id = config.get("verified_role_id")
        if not verified_role_id:
            await interaction.response.send_message("❌ Verification role not configured. Ask an admin to run `/verification setup`.", ephemeral=True)
            return

        member = interaction.user if isinstance(interaction.user, disnake.Member) else guild.get_member(interaction.user.id)
        if member is None:
            await interaction.response.send_message("❌ Could not resolve your member object.", ephemeral=True)
            return

        verified_role = guild.get_role(verified_role_id)
        if not verified_role:
            await interaction.response.send_message("❌ Verified role not found on this server.", ephemeral=True)
            return

        bot_member = guild.me or (self.cog.bot.get_user(self.cog.bot.user.id) if self.cog and getattr(self.cog, 'bot', None) else None)
        if bot_member and not bot_member.guild_permissions.manage_roles:
            await interaction.response.send_message("❌ I need the Manage Roles permission to assign roles.", ephemeral=True)
            return

        # Already verified
        if verified_role in member.roles:
            await interaction.response.send_message("✅ You're already verified.", ephemeral=True)
            return

        # Assign verified role
        try:
            await member.add_roles(verified_role, reason="One-click verification")
        except Exception as e:
            await interaction.response.send_message("❌ Failed to assign the verified role. Check my permissions and role position.", ephemeral=True)
            return

        # Remove unverified role if configured
        unverified_role_id = config.get("unverified_role_id")
        if unverified_role_id:
            unverified_role = guild.get_role(unverified_role_id)
            if unverified_role and unverified_role in member.roles:
                try:
                    # ensure bot can remove
                    if bot_member and unverified_role.position >= bot_member.top_role.position:
                        # cannot remove; ignore silently
                        pass
                    else:
                        await member.remove_roles(unverified_role, reason="One-click verification")
                except Exception:
                    pass

        # Minimal success message
        await interaction.response.send_message("✅ Verification complete — role granted.", ephemeral=True)


# --------------------------------------------------------------------------- #
#  Main Cog                                                                   #
# --------------------------------------------------------------------------- #
class VerificationCog(commands.Cog, name="Verification"):
    """Human verification system with captcha challenges."""
    
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        raw = load_json(VERIFICATION_CONFIG_FILE, {})
        _int_fields = ("verified_role_id", "unverified_role_id", "log_channel_id")
        for gdata in raw.values():
            for f in _int_fields:
                if isinstance(gdata.get(f), str):
                    try:
                        gdata[f] = int(gdata[f])
                    except (ValueError, TypeError):
                        pass
        self.verification_config = raw
    async def cog_load(self):
        pass

    @commands.Cog.listener()
    async def on_ready(self):
        self.bot.add_view(VerificationButton(self))

    # All legacy background tasks and OAuth logic removed.
    
    def save_config(self):
        """Save verification configuration."""
        save_json(VERIFICATION_CONFIG_FILE, self.verification_config)

    # All backup/invite logic removed.
    
    @commands.group(name="verification", description="Verification system management")
    @owner_only()
    async def verification(self, ctx):
        """Verification system management commands."""
        if ctx.invoked_subcommand is None:
            embed = disnake.Embed(
                title="🔐 Verification System",
                description="Manage the server verification system",
                color=disnake.Color.blue()
            )
            embed.add_field(
                name="Commands",
                value=(
                    "`/verification setup <verified_role> [unverified_role]` - Set roles\n"
                    "`/verification unverified <role>` - Set unverified role\n"
                    "`/verification add_role <role> <emoji> <description>` - Add role option\n"
                    "`/verification remove_role <role>` - Remove role option\n"
                    "`/verification panel [channel]` - Send verification panel\n"
                    "`/verification log <channel>` - Set log channel\n"
                    "`/verification info` - View current settings"
                ),
                inline=False
            )
            await ctx.send(embed=embed, ephemeral=True)
    
    @verification.command(name="setup", description="Set the verified role")
    @owner_only()
    async def setup(self, ctx, verified_role:
        disnake.Role, unverified_role: Optional[disnake.Role] = None):
        """Set the verified role and optionally an unverified role."""
        try:
            guild_id = str(ctx.guild.id)
            
            if guild_id not in self.verification_config:
                self.verification_config[guild_id] = {}
            
            self.verification_config[guild_id]["verified_role_id"] = verified_role.id
            
            if unverified_role:
                self.verification_config[guild_id]["unverified_role_id"] = unverified_role.id

            self.save_config()

            embed = disnake.Embed(
                title="✅ Verification Roles Set",
                description=f"Users who pass verification will receive {verified_role.mention}",
                color=disnake.Color.green()
            )
            if unverified_role:
                # Check whether the bot can remove the unverified role (permissions & hierarchy)
                bot_member = ctx.guild.me
                warn = None
                if not bot_member.guild_permissions.manage_roles:
                    warn = "Bot lacks `Manage Roles` permission; it cannot remove the unverified role."
                elif unverified_role.position >= bot_member.top_role.position:
                    warn = "Bot's top role is not higher than the unverified role; it cannot remove that role."

                embed.add_field(
                    name="Unverified Role",
                    value=f"{unverified_role.mention} will be removed upon verification",
                    inline=False
                )
                if warn:
                    embed.add_field(
                        name="⚠️ Removal Warning",
                        value=warn,
                        inline=False
                    )

            await ctx.send(embed=embed, ephemeral=True)
        except Exception as e:
            await ctx.send(f"❌ Error: {str(e)[:100]}", ephemeral=True)
    
    @verification.command(name="unverified", description="Set the unverified role")
    @owner_only()
    async def unverified(self, ctx, role:
        disnake.Role):
        """Set the unverified role (removed when user verifies)."""
        try:
            guild_id = str(ctx.guild.id)
            
            if guild_id not in self.verification_config:
                self.verification_config[guild_id] = {}
            
            self.verification_config[guild_id]["unverified_role_id"] = role.id
            self.save_config()

            # Check whether the bot can remove the role (permissions & hierarchy)
            bot_member = ctx.guild.me
            warn = None
            if not bot_member.guild_permissions.manage_roles:
                warn = "Bot lacks `Manage Roles` permission; it cannot remove the unverified role."
            elif role.position >= bot_member.top_role.position:
                warn = "Bot's top role is not higher than the unverified role; it cannot remove that role."

            embed = disnake.Embed(
                title="✅ Unverified Role Set",
                description=f"{role.mention} will be removed when users verify",
                color=disnake.Color.green()
            )
            if warn:
                embed.add_field(name="⚠️ Removal Warning", value=warn, inline=False)

            await ctx.send(embed=embed, ephemeral=True)
        except Exception as e:
            await ctx.send(f"❌ Error: {str(e)[:100]}", ephemeral=True)
    
    # Role option commands removed: verification is a one-click flow and role selection UI is disabled.
    
    @verification.command(name="panel", description="Send verification panel")
    @owner_only()
    async def panel(self, ctx, channel:
        Optional[disnake.TextChannel] = None):
        """Send verification panel to a channel."""
        try:
            target_channel = channel or ctx.channel
            embed = disnake.Embed(
                title="🔐 Verify Here",
                description="Click the button below to verify.",
                color=disnake.Color.blue()
            )
            view = VerificationButton(self)
            await target_channel.send(embed=embed, view=view)
            if channel:
                await ctx.send(f"✅ Verification panel sent to {channel.mention}", ephemeral=True)
            else:
                await ctx.send("✅ Verification panel sent!", ephemeral=True)
        except Exception as e:
            await ctx.send(f"❌ Error: {str(e)[:100]}", ephemeral=True)
    
    @verification.command(name="log", description="Set verification log channel")
    @owner_only()
    async def log(self, ctx, channel:
        disnake.TextChannel):
        """Set the verification log channel."""
        try:
            guild_id = str(ctx.guild.id)
            
            if guild_id not in self.verification_config:
                self.verification_config[guild_id] = {}
            
            self.verification_config[guild_id]["log_channel_id"] = channel.id
            self.save_config()
            
            embed = disnake.Embed(
                title="✅ Log Channel Set",
                description=f"Verification logs will be sent to {channel.mention}",
                color=disnake.Color.green()
            )
            await ctx.send(embed=embed, ephemeral=True)
        except Exception as e:
            await ctx.send(f"❌ Error: {str(e)[:100]}", ephemeral=True)
    
    @verification.command(name="info", description="View verification settings")
    @owner_only()
    async def info(self, ctx):
        """View current verification settings."""
        try:
            guild_id = str(ctx.guild.id)
            config = self.verification_config.get(guild_id, {})
            
            embed = disnake.Embed(
                title="🔐 Verification Settings",
                color=disnake.Color.blue()
            )
            
            # Verified role
            role_id = config.get("verified_role_id")
            if role_id:
                role = ctx.guild.get_role(role_id)
                embed.add_field(
                    name="Verified Role",
                    value=role.mention if role else "❌ Role not found",
                    inline=False
                )
            else:
                embed.add_field(name="Verified Role", value="❌ Not configured", inline=False)
            
            # Unverified role
            unverified_id = config.get("unverified_role_id")
            if unverified_id:
                unverified_role = ctx.guild.get_role(unverified_id)
                embed.add_field(
                    name="Unverified Role",
                    value=unverified_role.mention if unverified_role else "❌ Role not found",
                    inline=False
                )
            else:
                embed.add_field(name="Unverified Role", value="❌ Not configured", inline=False)
            
            # Role options feature removed (verification is one-click)
            embed.add_field(name="Role Options", value="Feature removed — verification is one-click.", inline=False)
            
            # Log channel
            log_id = config.get("log_channel_id")
            if log_id:
                log_channel = ctx.guild.get_channel(log_id)
                embed.add_field(
                    name="Log Channel",
                    value=log_channel.mention if log_channel else "❌ Channel not found",
                    inline=False
                )
            else:
                embed.add_field(name="Log Channel", value="❌ Not configured", inline=False)

            # ...existing code...
            
            await ctx.send(embed=embed, ephemeral=True)
        except Exception as e:
            await ctx.send(f"❌ Error: {str(e)[:100]}", ephemeral=True)


def setup(bot: commands.Bot):
    """Load the Verification cog."""
    bot.add_cog(VerificationCog(bot))
    print("[OK] Verification cog loaded - Human verification ready")
