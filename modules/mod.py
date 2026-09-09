import disnake
from disnake.ext import commands
from disnake import ui
import sys
import os

# Add the parent directory to the path so we can import utils.permissions
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from utils.permissions import has_mod_permissions

class ModPanelView(ui.View):
    """
    A view for moderator actions: Kick, Ban, Unban, Timeout, Untimeout
    """
    def __init__(self, cog):
        super().__init__(timeout=300)
        self.cog = cog

    async def interaction_check(self, interaction:
        disnake.Interaction) -> bool:
        # Require Moderator or admin permissions
        if not isinstance(interaction.user, disnake.Member):
            await interaction.response.send_message(
                "❌ This command cannot be used in private messages.",
                ephemeral=True
            )
            return False
        
        if not has_mod_permissions(interaction.user):
            await interaction.response.send_message(
                "❌ You need moderator permissions or the mod role to use this!",
                ephemeral=True
            )
            return False
        
        return True

    @ui.button(label="Kick", style=disnake.ButtonStyle.danger, emoji="🔨", row=0)
    async def kick_btn(self, button: ui.Button, interaction: disnake.Interaction):
        await interaction.response.send_modal(self.cog.KickModal(self.cog))

    @ui.button(label="Timeout", style=disnake.ButtonStyle.secondary, emoji="⏰", row=0)
    async def timeout_btn(self, button: ui.Button, interaction: disnake.Interaction):
        await interaction.response.send_modal(self.cog.TimeoutModal(self.cog))

    @ui.button(label="Remove Timeout", style=disnake.ButtonStyle.success, emoji="🔓", row=0)
    async def untimeout_btn(self, button: ui.Button, interaction: disnake.Interaction):
        await interaction.response.send_modal(self.cog.UntimeoutModal(self.cog))

    @ui.button(label="Request Ban", style=disnake.ButtonStyle.secondary, emoji="⛔", row=1)
    async def request_ban_btn(self, button: ui.Button, interaction: disnake.Interaction):
        await interaction.response.send_modal(self.cog.RequestBanModal(self.cog))

    @ui.button(label="Request Shadow Ban", style=disnake.ButtonStyle.secondary, emoji="👻", row=1)
    async def request_shadowban_btn(self, button: ui.Button, interaction: disnake.Interaction):
        await interaction.response.send_modal(self.cog.RequestShadowBanModal(self.cog))

    async def on_timeout(self):
        for item in self.children:
            item.disabled = True

class Mod(commands.Cog):
    """Moderator commands and views."""
    def __init__(self, bot, admin_cog):
        self.bot = bot
        self.admin_cog = admin_cog

    @commands.slash_command(
        name="mod",
        description="Open the moderation panel (kick, timeout, and request admin actions)",
    )
    async def mod(self, ctx):
        # Check if user has moderator permissions
        if not isinstance(ctx.author, disnake.Member):
            return await ctx.send("❌ This command cannot be used in private messages.", ephemeral=True)
        
        if not has_mod_permissions(ctx.author):
            return await ctx.send("❌ You need moderator permissions or the mod role to use this command.", ephemeral=True)
        embed = disnake.Embed(
            title="🔨 Moderation Panel",
            description=(
                "Basic moderator actions for managing users.\n\n"
                "**Direct Actions:** Kick, Timeout, Untimeout\n"
                "**Request from Admins:** Ban, Shadow Ban\n\n"
                "Ban and shadow ban requests will be sent to the log channel for admin review."
            ),
            color=disnake.Color.orange(),
            timestamp=disnake.utils.utcnow(),
        )
        embed.set_footer(
            text=f"Requested by {ctx.author}", icon_url=ctx.author.display_avatar.url
        )
        view = ModPanelView(self.admin_cog)
        await ctx.send(embed=embed, view=view, ephemeral=True)

def setup(bot):
    # Import the Administration cog to pass as dependency
    admin_cog = bot.get_cog("Administration")
    bot.add_cog(Mod(bot, admin_cog))
