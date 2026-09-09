# GreetingsAndGoodbyes.py
"""
Modern Greetings and Goodbyes System - Advanced customizable welcome/goodbye messages
Includes embed customization, role assignment, DM messages, and more
"""


import disnake
from disnake.ext import commands
from disnake import ui
from typing import Optional, List
import json
import os
from datetime import datetime
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from utils.permissions import has_admin_permissions
from utils.disnake_modal import DiscordStyleModal

# --------------------------------------------------------------------------- #
#  Configuration                                                              #
# --------------------------------------------------------------------------- #
BASE_DIR = "Servers"


# --------------------------------------------------------------------------- #
#  Multi-Server JSON Utilities                                                #
# --------------------------------------------------------------------------- #
def get_guild_dir(guild_id: int) -> str:
    """Get the directory path for a specific guild."""
    return os.path.join(BASE_DIR, str(guild_id))


def get_greetings_path(guild_id: int) -> str:
    """Get the greetings config file path for a guild."""
    return os.path.join(get_guild_dir(guild_id), "greetings_config.json")


def load_guild_json(filepath: str, default: dict) -> dict:
    """Load JSON file or return default."""
    os.makedirs(os.path.dirname(filepath), exist_ok=True)
    if os.path.exists(filepath):
        try:
            with open(filepath, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            print(f"[GreetingsAndGoodbyes] Error loading {filepath}: {e}")
            return default
    return default


def save_guild_json(filepath: str, data: dict):
    """Save data to JSON file."""
    os.makedirs(os.path.dirname(filepath), exist_ok=True)
    try:
        with open(filepath, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
    except Exception as e:
        print(f"[GreetingsAndGoodbyes] Error saving {filepath}: {e}")


# --------------------------------------------------------------------------- #
#  Advanced Message Editor Modal                                              #
# --------------------------------------------------------------------------- #
class WelcomeMessageModal(DiscordStyleModal):
    """Advanced welcome message editor with more options."""
    
    def __init__(self, cog: "GreetingsAndGoodbyes", guild_id: int):
        self.cog = cog
        self.guild_id = guild_id
        config = cog.get_guild_config(guild_id)

        self.title_input = ui.TextInput(
            label="Embed Title",
            custom_id="title_input",
            placeholder="Welcome to {server.name}!",
            value=config["welcome"].get("embed_title", "Welcome!"),
            max_length=256,
            required=False,
        )

        self.description_input = ui.TextInput(
            label="Embed Description",
            custom_id="description_input",
            placeholder="{user.mention} just joined! We now have {server.members} members!",
            value=config["welcome"].get("embed_description", "{user.mention} just joined the server!"),
            style=disnake.TextInputStyle.paragraph,
            max_length=4000,
            required=True,
        )

        self.footer_input = ui.TextInput(
            label="Embed Footer",
            custom_id="footer_input",
            placeholder="Member #{member.count} • {user.joined}",
            value=config["welcome"].get("embed_footer", "Member #{member.count}"),
            max_length=256,
            required=False,
        )

        self.image_input = ui.TextInput(
            label="Image URL (optional)",
            custom_id="image_input",
            placeholder="https://example.com/welcome.png",
            value=config["welcome"].get("embed_image", ""),
            max_length=500,
            required=False,
        )
        super().__init__(
            title="Edit Welcome Message",
            components=[
                self.title_input,
                self.description_input,
                self.footer_input,
                self.image_input,
            ],
        )

    async def on_submit(self, interaction:
        disnake.Interaction):
        """Save welcome message configuration."""
        config = self.cog.get_guild_config(self.guild_id)
        
        config["welcome"]["embed_title"] = self.submitted_value(interaction, "title_input")
        config["welcome"]["embed_description"] = self.submitted_value(interaction, "description_input")
        config["welcome"]["embed_footer"] = self.submitted_value(interaction, "footer_input")
        config["welcome"]["embed_image"] = self.submitted_value(interaction, "image_input")

        self.cog.save_guild_config(self.guild_id, config)
        await interaction.response.send_message("✅ Welcome message updated!", ephemeral=True)


class GoodbyeMessageModal(DiscordStyleModal):
    """Advanced goodbye message editor."""
    
    def __init__(self, cog: "GreetingsAndGoodbyes", guild_id: int):
        self.cog = cog
        self.guild_id = guild_id
        config = cog.get_guild_config(guild_id)

        self.title_input = ui.TextInput(
            label="Embed Title",
            custom_id="title_input",
            placeholder="Goodbye from {server.name}",
            value=config["goodbye"].get("embed_title", "Goodbye!"),
            max_length=256,
            required=False,
        )

        self.description_input = ui.TextInput(
            label="Embed Description",
            custom_id="description_input",
            placeholder="{user.name} has left the server. We'll miss you!",
            value=config["goodbye"].get("embed_description", "{user.name} has left **{server.name}**"),
            style=disnake.TextInputStyle.paragraph,
            max_length=4000,
            required=True,
        )

        self.footer_input = ui.TextInput(
            label="Embed Footer",
            custom_id="footer_input",
            placeholder="We now have {server.members} members",
            value=config["goodbye"].get("embed_footer", "We now have {server.members} members"),
            max_length=256,
            required=False,
        )

        self.image_input = ui.TextInput(
            label="Image URL (optional)",
            custom_id="image_input",
            placeholder="https://example.com/goodbye.png",
            value=config["goodbye"].get("embed_image", ""),
            max_length=500,
            required=False,
        )
        super().__init__(
            title="Edit Goodbye Message",
            components=[
                self.title_input,
                self.description_input,
                self.footer_input,
                self.image_input,
            ],
        )

    async def on_submit(self, interaction:
        disnake.Interaction):
        """Save goodbye message configuration."""
        config = self.cog.get_guild_config(self.guild_id)
        
        config["goodbye"]["embed_title"] = self.submitted_value(interaction, "title_input")
        config["goodbye"]["embed_description"] = self.submitted_value(interaction, "description_input")
        config["goodbye"]["embed_footer"] = self.submitted_value(interaction, "footer_input")
        config["goodbye"]["embed_image"] = self.submitted_value(interaction, "image_input")

        self.cog.save_guild_config(self.guild_id, config)
        await interaction.response.send_message("✅ Goodbye message updated!", ephemeral=True)


class DMMessageModal(DiscordStyleModal):
    """DM message editor for welcome DMs."""
    
    def __init__(self, cog: "GreetingsAndGoodbyes", guild_id: int):
        self.cog = cog
        self.guild_id = guild_id
        config = cog.get_guild_config(guild_id)

        self.message_input = ui.TextInput(
            label="DM Message",
            custom_id="message_input",
            placeholder="Welcome to {server.name}! Check out #rules to get started.",
            value=config["welcome"].get("dm_message", "Welcome to {server.name}! We're glad to have you here."),
            style=disnake.TextInputStyle.paragraph,
            max_length=2000,
            required=True,
        )
        super().__init__(
            title="Edit Welcome DM Message",
            components=[self.message_input],
        )

    async def on_submit(self, interaction:
        disnake.Interaction):
        """Save DM message configuration."""
        config = self.cog.get_guild_config(self.guild_id)
        config["welcome"]["dm_message"] = self.submitted_value(interaction, "message_input")
        self.cog.save_guild_config(self.guild_id, config)
        await interaction.response.send_message("✅ Welcome DM message updated!", ephemeral=True)


class EmbedStyleModal(DiscordStyleModal):
    """Modal for customizing embed appearance."""
    
    def __init__(self, cog: "GreetingsAndGoodbyes", guild_id: int, message_type: str):
        self.cog = cog
        self.guild_id = guild_id
        self.message_type = message_type
        config = cog.get_guild_config(guild_id)[message_type]

        self.color_input = ui.TextInput(
            label="Embed Color (hex)",
            custom_id="color_input",
            placeholder="#5865F2 or 5865F2",
            value=config.get("embed_color", "#5865F2" if message_type == "welcome" else "#ED4245"),
            max_length=7,
            required=False,
        )

        self.author_name_input = ui.TextInput(
            label="Author Name (optional)",
            custom_id="author_name_input",
            placeholder="{user.name} joined!",
            value=config.get("embed_author", ""),
            max_length=256,
            required=False,
        )

        self.thumbnail_input = ui.TextInput(
            label="Thumbnail URL (or 'avatar' for user avatar)",
            custom_id="thumbnail_input",
            placeholder="avatar or https://example.com/image.png",
            value=config.get("embed_thumbnail", "avatar" if message_type == "welcome" else ""),
            max_length=500,
            required=False,
        )
        super().__init__(
            title=f"Customize {message_type.capitalize()} Embed Style",
            components=[
                self.color_input,
                self.author_name_input,
                self.thumbnail_input,
            ],
        )

    async def on_submit(self, interaction:
        disnake.Interaction):
        """Save embed style configuration."""
        config = self.cog.get_guild_config(self.guild_id)[self.message_type]
        
        color = self.submitted_value(interaction, "color_input") or ("#5865F2" if self.message_type == "welcome" else "#ED4245")
        if not color.startswith("#"):
            color = "#" + color
        config["embed_color"] = color
        
        config["embed_author"] = self.submitted_value(interaction, "author_name_input")
        config["embed_thumbnail"] = self.submitted_value(interaction, "thumbnail_input")

        # Persist full guild config after updating style
        full_config = self.cog.get_guild_config(self.guild_id)
        full_config[self.message_type] = config
        self.cog.save_guild_config(self.guild_id, full_config)
        await interaction.response.send_message(
            f"✅ {self.message_type.capitalize()} embed style updated!",
            ephemeral=True
        )



# ------------------- Role Multi-Select View ------------------- #
class RoleMultiSelectView(ui.View):
    def __init__(self, cog: "GreetingsAndGoodbyes", guild_id: int):
        super().__init__(timeout=120)
        self.cog = cog
        self.guild_id = guild_id
        config = cog.get_guild_config(guild_id)
        self.current_roles = config["welcome"].get("auto_roles", [])

    @ui.select(
        cls=ui.RoleSelect,
        placeholder="Select auto-roles (multiple allowed)",
        min_values=0,
        max_values=25,
        row=0,
    )
    async def select_roles(self, select: ui.RoleSelect, interaction: disnake.Interaction):
        try:
            config = self.cog.get_guild_config(self.guild_id)
            selected_roles = select.values
            config["welcome"]["auto_roles"] = [role.id for role in selected_roles]
            self.cog.save_guild_config(self.guild_id, config)
            
            if selected_roles:
                roles_mentions = ", ".join(role.mention for role in selected_roles)
                await interaction.response.send_message(f"✅ Auto-roles set to: {roles_mentions}", ephemeral=True)
            else:
                await interaction.response.send_message("✅ Auto-roles cleared!", ephemeral=True)
            self.stop()
        except Exception as e:
            print(f"[GreetingsAndGoodbyes] Error in select_roles: {e}")
            try:
                if not interaction.response.is_done():
                    await interaction.response.send_message(f"❌ Error setting auto-roles: {str(e)}", ephemeral=True)
                else:
                    await interaction.followup.send(f"❌ Error setting auto-roles: {str(e)}", ephemeral=True)
            except:
                pass
    
    async def on_timeout(self):
        """Handle view timeout."""
        print(f"[GreetingsAndGoodbyes] RoleMultiSelectView timed out for guild {self.guild_id}")
        self.stop()
    
    async def on_error(self, error:
        Exception, item: ui.Item, interaction: disnake.Interaction):
        """Handle errors in view interactions."""
        print(f"[GreetingsAndGoodbyes] View error: {error}")
        try:
            if not interaction.response.is_done():
                await interaction.response.send_message(f"❌ An error occurred: {str(error)}", ephemeral=True)
            else:
                await interaction.followup.send(f"❌ An error occurred: {str(error)}", ephemeral=True)
        except:
            pass


# --------------------------------------------------------------------------- #
#  Channel Selection Views                                                    #
# --------------------------------------------------------------------------- #
class ChannelSelectView(ui.View):
    """View for selecting a channel with dropdown."""
    
    def __init__(self, cog: "GreetingsAndGoodbyes", guild_id: int, message_type: str):
        super().__init__(timeout=120)
        self.cog = cog
        self.guild_id = guild_id
        self.message_type = message_type

    @ui.select(
        cls=ui.ChannelSelect,
        placeholder="Select a channel",
        channel_types=[disnake.ChannelType.text],
    )
    async def channel_select(self, select: ui.ChannelSelect, interaction: disnake.Interaction):
        """Handle channel selection."""
        try:
            channel = select.values[0]
            config = self.cog.get_guild_config(self.guild_id)
            config[self.message_type]["channel"] = channel.id
            self.cog.save_guild_config(self.guild_id, config)
            
            await interaction.response.send_message(
                f"✅ {self.message_type.capitalize()} channel set to {channel.mention}!",
                ephemeral=True,
            )
            self.stop()
        except Exception as e:
            print(f"[GreetingsAndGoodbyes] Error in channel_select: {e}")
            try:
                if not interaction.response.is_done():
                    await interaction.response.send_message(f"❌ Error setting channel: {str(e)}", ephemeral=True)
                else:
                    await interaction.followup.send(f"❌ Error setting channel: {str(e)}", ephemeral=True)
            except:
                pass
    
    async def on_timeout(self):
        """Handle view timeout."""
        print(f"[GreetingsAndGoodbyes] ChannelSelectView timed out for guild {self.guild_id}")
        self.stop()
    
    async def on_error(self, error:
        Exception, item: ui.Item, interaction: disnake.Interaction):
        """Handle errors in view interactions."""
        print(f"[GreetingsAndGoodbyes] View error: {error}")
        try:
            if not interaction.response.is_done():
                await interaction.response.send_message(f"❌ An error occurred: {str(error)}", ephemeral=True)
            else:
                await interaction.followup.send(f"❌ An error occurred: {str(error)}", ephemeral=True)
        except:
            pass


# --------------------------------------------------------------------------- #
#  Main Configuration Panel                                                   #
# --------------------------------------------------------------------------- #
class GreetingsPanel(ui.View):
    """Modern greetings configuration panel with advanced options."""
    
    def __init__(self, cog: "GreetingsAndGoodbyes", guild_id: int):
        super().__init__(timeout=300)
        self.cog = cog
        self.guild_id = guild_id
        # All buttons are now registered via @ui.button decorators only

    async def interaction_check(self, interaction:
        disnake.Interaction) -> bool:
        # Permission check: Only admin permissions required
        if not isinstance(interaction.user, disnake.Member):
            await interaction.response.send_message(
                "❌ This command cannot be used in private messages.",
                ephemeral=True
            )
            return False
        
        if not has_admin_permissions(interaction.user):
            await interaction.response.send_message(
                "❌ You need administrator permissions or the admin role to configure greetings.",
                ephemeral=True
            )
            return False
        return True

    def create_embed(self) -> disnake.Embed:
        """Create the configuration panel embed."""
        config = self.cog.get_guild_config(self.guild_id)
        guild = self.cog.bot.get_guild(self.guild_id)

        embed = disnake.Embed(
            title="👋 Greetings & Goodbyes Configuration",
            description=(
                "**Advanced customization for welcome and goodbye messages**\n\n"
                "**Available Variables:**\n"
                "`{user}` `{user.name}` `{user.mention}` `{user.id}` `{user.joined}`\n"
                "`{server}` `{server.name}` `{server.id}` `{server.members}`\n"
                "`{member.count}` `{date}` `{time}`"
            ),
            color=disnake.Color.blurple(),
            timestamp=datetime.utcnow()
        )

        # Welcome configuration
        welcome_channel = self.cog.bot.get_channel(config["welcome"]["channel"]) if config["welcome"]["channel"] else None
        welcome_status = "🟢 Enabled" if config["welcome"]["enabled"] else "🔴 Disabled"
        welcome_dm_status = "✅ DM Enabled" if config["welcome"]["dm_enabled"] else "❌ DM Disabled"
        auto_roles = config["welcome"].get("auto_roles", [])
        auto_role_count = len(auto_roles)
        
        embed.add_field(
            name="👋 Welcome Messages",
            value=(
                f"**Status:** {welcome_status}\n"
                f"**Channel:** {welcome_channel.mention if welcome_channel else '❌ Not set'}\n"
                f"**DM:** {welcome_dm_status}\n"
                f"**Auto-Roles:** {auto_role_count} role(s) configured"
            ),
            inline=False,
        )

        # Goodbye configuration
        goodbye_channel = self.cog.bot.get_channel(config["goodbye"]["channel"]) if config["goodbye"]["channel"] else None
        goodbye_status = "🟢 Enabled" if config["goodbye"]["enabled"] else "🔴 Disabled"
        
        embed.add_field(
            name="👋 Goodbye Messages",
            value=(
                f"**Status:** {goodbye_status}\n"
                f"**Channel:** {goodbye_channel.mention if goodbye_channel else '❌ Not set'}"
            ),
            inline=False,
        )

        embed.set_footer(
            text=f"Server: {guild.name if guild else 'Unknown'} • Use buttons below to configure"
        )
        return embed

    # _update_and_refresh is no longer needed; view is always recreated

    # ------------------- Row 0: Toggles ------------------- #
    @ui.button(label="Toggle Welcome", style=disnake.ButtonStyle.secondary, row=0)
    async def welcome_toggle(self, button: ui.Button, interaction: disnake.Interaction):
        """Toggle welcome messages on/off."""
        if not has_admin_permissions(interaction.user):
            await interaction.response.send_message("❌ You need administrator permissions to toggle welcome messages.", ephemeral=True)
            return
        config = self.cog.get_guild_config(self.guild_id)
        config["welcome"]["enabled"] = not config["welcome"]["enabled"]
        self.cog.save_guild_config(self.guild_id, config)
        # Reload config from disk to ensure latest state
        config = self.cog.get_guild_config(self.guild_id)
        new_view = GreetingsPanel(self.cog, self.guild_id)
        embed = self.create_embed()
        await interaction.response.edit_message(embed=embed, view=new_view)

    @ui.button(label="Toggle Goodbye", style=disnake.ButtonStyle.secondary, row=0)
    async def goodbye_toggle(self, button: ui.Button, interaction: disnake.Interaction):
        """Toggle goodbye messages on/off."""
        if not has_admin_permissions(interaction.user):
            await interaction.response.send_message("❌ You need administrator permissions to toggle goodbye messages.", ephemeral=True)
            return
        config = self.cog.get_guild_config(self.guild_id)
        config["goodbye"]["enabled"] = not config["goodbye"]["enabled"]
        self.cog.save_guild_config(self.guild_id, config)
        # Reload config from disk to ensure latest state
        config = self.cog.get_guild_config(self.guild_id)
        new_view = GreetingsPanel(self.cog, self.guild_id)
        embed = self.create_embed()
        await interaction.response.edit_message(embed=embed, view=new_view)

    @ui.button(label="Toggle DM", style=disnake.ButtonStyle.secondary, row=0)
    async def dm_toggle(self, button: ui.Button, interaction: disnake.Interaction):
        """Toggle welcome DMs on/off."""
        if not has_admin_permissions(interaction.user):
            await interaction.response.send_message("❌ You need administrator permissions to toggle welcome DMs.", ephemeral=True)
            return
        config = self.cog.get_guild_config(self.guild_id)
        config["welcome"]["dm_enabled"] = not config["welcome"]["dm_enabled"]
        self.cog.save_guild_config(self.guild_id, config)
        config = self.cog.get_guild_config(self.guild_id)
        new_view = GreetingsPanel(self.cog, self.guild_id)
        embed = self.create_embed()
        await interaction.response.edit_message(embed=embed, view=new_view)

    # ------------------- Row 1: Channel Setup ------------------- #
    @ui.button(label="📝 Welcome Channel", style=disnake.ButtonStyle.primary, row=1)
    async def set_welcome_channel(self, button: ui.Button, interaction: disnake.Interaction):
        """Set welcome channel."""
        if not has_admin_permissions(interaction.user):
            await interaction.response.send_message("❌ You need administrator permissions to set the welcome channel.", ephemeral=True)
            return
        view = ChannelSelectView(self.cog, self.guild_id, "welcome")
        await interaction.response.send_message(
            "Select the channel for welcome messages:",
            view=view,
            ephemeral=True
        )

    @ui.button(label="📝 Goodbye Channel", style=disnake.ButtonStyle.primary, row=1)
    async def set_goodbye_channel(self, button: ui.Button, interaction: disnake.Interaction):
        """Set goodbye channel."""
        if not has_admin_permissions(interaction.user):
            await interaction.response.send_message("❌ You need administrator permissions to set the goodbye channel.", ephemeral=True)
            return
        view = ChannelSelectView(self.cog, self.guild_id, "goodbye")
        await interaction.response.send_message(
            "Select the channel for goodbye messages:",
            view=view,
            ephemeral=True
        )

    @ui.button(label="👥 Auto-Roles", style=disnake.ButtonStyle.primary, row=1)
    async def configure_auto_roles(self, button: ui.Button, interaction: disnake.Interaction):
        """Configure auto-role assignment with a multi-select dropdown."""
        if not has_admin_permissions(interaction.user):
            await interaction.response.send_message("❌ You need administrator permissions to configure auto-roles.", ephemeral=True)
            return
        view = RoleMultiSelectView(self.cog, self.guild_id)
        await interaction.response.send_message(
            "Select the roles to assign automatically to new members:",
            view=view,
            ephemeral=True
        )

    # ------------------- Row 2: Message Customization ------------------- #
    @ui.button(label="✏️ Welcome Message", style=disnake.ButtonStyle.success, row=2)
    async def edit_welcome_message(self, button: ui.Button, interaction: disnake.Interaction):
        """Edit welcome message content."""
        if not has_admin_permissions(interaction.user):
            await interaction.response.send_message("❌ You need administrator permissions to edit the welcome message.", ephemeral=True)
            return
        await interaction.response.send_modal(WelcomeMessageModal(self.cog, self.guild_id))

    @ui.button(label="✏️ Goodbye Message", style=disnake.ButtonStyle.danger, row=2)
    async def edit_goodbye_message(self, button: ui.Button, interaction: disnake.Interaction):
        """Edit goodbye message content."""
        if not has_admin_permissions(interaction.user):
            await interaction.response.send_message("❌ You need administrator permissions to edit the goodbye message.", ephemeral=True)
            return
        await interaction.response.send_modal(GoodbyeMessageModal(self.cog, self.guild_id))

    @ui.button(label="💬 Welcome DM", style=disnake.ButtonStyle.success, row=2)
    async def edit_dm_message(self, button: ui.Button, interaction: disnake.Interaction):
        """Edit welcome DM content."""
        if not has_admin_permissions(interaction.user):
            await interaction.response.send_message("❌ You need administrator permissions to edit the welcome DM.", ephemeral=True)
            return
        await interaction.response.send_modal(DMMessageModal(self.cog, self.guild_id))

    # ------------------- Row 3: Style Customization ------------------- #
    @ui.button(label="🎨 Welcome Style", style=disnake.ButtonStyle.secondary, row=3)
    async def welcome_style(self, button: ui.Button, interaction: disnake.Interaction):
        """Customize welcome embed style."""
        if not has_admin_permissions(interaction.user):
            await interaction.response.send_message("❌ You need administrator permissions to customize the welcome style.", ephemeral=True)
            return
        await interaction.response.send_modal(EmbedStyleModal(self.cog, self.guild_id, "welcome"))

    @ui.button(label="🎨 Goodbye Style", style=disnake.ButtonStyle.secondary, row=3)
    async def goodbye_style(self, button: ui.Button, interaction: disnake.Interaction):
        """Customize goodbye embed style."""
        if not has_admin_permissions(interaction.user):
            await interaction.response.send_message("❌ You need administrator permissions to customize the goodbye style.", ephemeral=True)
            return
        await interaction.response.send_modal(EmbedStyleModal(self.cog, self.guild_id, "goodbye"))

    # ------------------- Row 4: Testing ------------------- #
    @ui.button(label="🧪 Test Welcome", style=disnake.ButtonStyle.secondary, row=4)
    async def test_welcome(self, button: ui.Button, interaction: disnake.Interaction):
        """Send a test welcome message."""
        if not has_admin_permissions(interaction.user):
            await interaction.response.send_message("❌ You need administrator permissions to test welcome messages.", ephemeral=True)
            return
        config = self.cog.get_guild_config(self.guild_id)

        if not config["welcome"]["channel"]:
            return await interaction.response.send_message(
                "❌ Please set a welcome channel first!",
                ephemeral=True
            )

        channel = self.cog.bot.get_channel(config["welcome"]["channel"])
        if not channel:
            return await interaction.response.send_message(
                "❌ Welcome channel not found!",
                ephemeral=True
            )

        try:
            embed = await self.cog.create_welcome_embed(interaction.user, interaction.guild, config)
            await channel.send(content="**🧪 Test Welcome Message:**", embed=embed, allowed_mentions=disnake.AllowedMentions(users=True))
            await interaction.response.send_message(
                f"✅ Test welcome sent to {channel.mention}!",
                ephemeral=True
            )
        except Exception as e:
            await interaction.response.send_message(
                f"❌ Error: {str(e)}",
                ephemeral=True
            )

    @ui.button(label="🧪 Test Goodbye", style=disnake.ButtonStyle.secondary, row=4)
    async def test_goodbye(self, button: ui.Button, interaction: disnake.Interaction):
        """Send a test goodbye message."""
        if not has_admin_permissions(interaction.user):
            await interaction.response.send_message("❌ You need administrator permissions to test goodbye messages.", ephemeral=True)
            return
        config = self.cog.get_guild_config(self.guild_id)

        if not config["goodbye"]["channel"]:
            return await interaction.response.send_message(
                "❌ Please set a goodbye channel first!",
                ephemeral=True
            )

        channel = self.cog.bot.get_channel(config["goodbye"]["channel"])
        if not channel:
            return await interaction.response.send_message(
                "❌ Goodbye channel not found!",
                ephemeral=True
            )

        try:
            embed = await self.cog.create_goodbye_embed(interaction.user, interaction.guild, config)
            await channel.send(content="**🧪 Test Goodbye Message:**", embed=embed, allowed_mentions=disnake.AllowedMentions(users=True))
            await interaction.response.send_message(
                f"✅ Test goodbye sent to {channel.mention}!",
                ephemeral=True
            )
        except Exception as e:
            await interaction.response.send_message(
                f"❌ Error: {str(e)}",
                ephemeral=True
            )

    @ui.button(label="🧪 Test DM", style=disnake.ButtonStyle.secondary, row=4)
    async def test_dm(self, button: ui.Button, interaction: disnake.Interaction):
        """Send a test welcome DM to yourself."""
        if not has_admin_permissions(interaction.user):
            await interaction.response.send_message("❌ You need administrator permissions to test welcome DMs.", ephemeral=True)
            return
        config = self.cog.get_guild_config(self.guild_id)

        if not config["welcome"]["dm_enabled"]:
            return await interaction.response.send_message(
                "❌ Welcome DMs are disabled!",
                ephemeral=True
            )

        try:
            message = self.cog.format_message(
                config["welcome"]["dm_message"],
                interaction.user,
                interaction.guild
            )
            await interaction.user.send(f"**🧪 Test Welcome DM:**\n{message}")
            await interaction.response.send_message(
                "✅ Test DM sent to your inbox!",
                ephemeral=True
            )
        except disnake.Forbidden:
            await interaction.response.send_message(
                "❌ Cannot send you DMs! Check your privacy settings.",
                ephemeral=True
            )
        except Exception as e:
            await interaction.response.send_message(
                f"❌ Error: {str(e)}",
                ephemeral=True
            )


# --------------------------------------------------------------------------- #
#  Main Cog                                                                   #
# --------------------------------------------------------------------------- #

class GreetingsAndGoodbyes(commands.Cog):
    """Advanced greetings and goodbyes system with extensive customization."""

    @commands.slash_command(
        name="greetings",
        description="Configure advanced welcome and goodbye messages"
    )
    async def greetings(self, ctx):
        """Open the greetings/goodbyes configuration panel."""
        if not isinstance(ctx.author, disnake.Member):
            return await ctx.send("❌ This command cannot be used in private messages.", ephemeral=True)
        
        if not has_admin_permissions(ctx.author):
            return await ctx.send("❌ You need administrator permissions or the admin role to configure greetings.", ephemeral=True)
        view = GreetingsPanel(self, ctx.guild.id)
        embed = view.create_embed()
        await ctx.send(embed=embed, view=view, ephemeral=True)

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    def get_guild_config(self, guild_id: int) -> dict:
        """Get or create config for a guild. Ensures all keys exist."""
        filepath = get_greetings_path(guild_id)
        config = load_guild_json(filepath, {})
        # Default structure
        default_config = {
            "welcome": {
                "enabled": False,
                "channel": None,
                "dm_enabled": False,
                "dm_message": "Welcome to {server.name}! We're glad to have you here.",
                "embed_title": "Welcome!",
                "embed_description": "{user.mention} just joined the server!",
                "embed_footer": "Member #{member.count}",
                "embed_color": "#5865F2",
                "embed_thumbnail": "avatar",
                "embed_image": "",
                "embed_author": "",
                "auto_roles": [],
            },
            "goodbye": {
                "enabled": False,
                "channel": None,
                "embed_title": "Goodbye!",
                "embed_description": "{user.name} has left **{server.name}**",
                "embed_footer": "We now have {server.members} members",
                "embed_color": "#ED4245",
                "embed_thumbnail": "",
                "embed_image": "",
                "embed_author": "",
            },
        }
        # Ensure all keys exist
        changed = False
        for section in default_config:
            if section not in config:
                config[section] = default_config[section]
                changed = True
            else:
                for key, value in default_config[section].items():
                    if key not in config[section]:
                        config[section][key] = value
                        changed = True
        if changed:
            self.save_guild_config(guild_id, config)
        return config

    def save_guild_config(self, guild_id: int, config: dict):
        """Save configuration to file."""
        filepath = get_greetings_path(guild_id)
        save_guild_json(filepath, config)

    def format_message(self, text: str, member: disnake.Member, guild: disnake.Guild) -> str:
        """Format message with variables."""
        now = datetime.utcnow()
        
        replacements = {
            "{user}": member.name,
            "{user.name}": member.name,
            "{user.mention}": member.mention,
            "{user.id}": str(member.id),
            "{user.joined}": f"<t:{int(member.joined_at.timestamp())}:R>" if member.joined_at else "recently",
            "{server}": guild.name,
            "{server.name}": guild.name,
            "{server.id}": str(guild.id),
            "{server.members}": str(guild.member_count),
            "{member.count}": str(guild.member_count),
            "{date}": now.strftime("%Y-%m-%d"),
            "{time}": now.strftime("%H:%M:%S UTC"),
        }
        
        for key, value in replacements.items():
            text = text.replace(key, str(value))
        
        return text

    async def create_welcome_embed(self, member:
        disnake.Member, guild: disnake.Guild, config: dict) -> disnake.Embed:
        """Create a welcome embed."""
        welcome_config = config["welcome"]
        
        # Parse color
        try:
            color = int(welcome_config["embed_color"].replace("#", ""), 16)
        except:
            color = 0x5865F2

        # Create embed
        title = self.format_message(welcome_config.get("embed_title", "Welcome!"), member, guild)
        description = self.format_message(welcome_config["embed_description"], member, guild)
        
        embed = disnake.Embed(
            title=title if title else None,
            description=description,
            color=color,
            timestamp=datetime.utcnow()
        )

        # Author
        if welcome_config.get("embed_author"):
            author_text = self.format_message(welcome_config["embed_author"], member, guild)
            embed.set_author(name=author_text, icon_url=member.display_avatar.url)

        # Thumbnail
        thumbnail = welcome_config.get("embed_thumbnail", "")
        if thumbnail == "avatar":
            embed.set_thumbnail(url=member.display_avatar.url)
        elif thumbnail and thumbnail.startswith("http"):
            embed.set_thumbnail(url=thumbnail)

        # Image
        image = welcome_config.get("embed_image", "")
        if image and image.startswith("http"):
            embed.set_image(url=image)

        # Footer
        if welcome_config.get("embed_footer"):
            footer_text = self.format_message(welcome_config["embed_footer"], member, guild)
            embed.set_footer(text=footer_text)

        return embed

    async def create_goodbye_embed(self, member:
        disnake.Member, guild: disnake.Guild, config: dict) -> disnake.Embed:
        """Create a goodbye embed."""
        goodbye_config = config["goodbye"]
        
        # Parse color
        try:
            color = int(goodbye_config["embed_color"].replace("#", ""), 16)
        except:
            color = 0xED4245

        # Create embed
        title = self.format_message(goodbye_config.get("embed_title", "Goodbye!"), member, guild)
        description = self.format_message(goodbye_config["embed_description"], member, guild)
        
        embed = disnake.Embed(
            title=title if title else None,
            description=description,
            color=color,
            timestamp=datetime.utcnow()
        )

        # Author
        if goodbye_config.get("embed_author"):
            author_text = self.format_message(goodbye_config["embed_author"], member, guild)
            embed.set_author(name=author_text, icon_url=member.display_avatar.url)

        # Thumbnail
        thumbnail = goodbye_config.get("embed_thumbnail", "")
        if thumbnail == "avatar":
            embed.set_thumbnail(url=member.display_avatar.url)
        elif thumbnail and thumbnail.startswith("http"):
            embed.set_thumbnail(url=thumbnail)

        # Image
        image = goodbye_config.get("embed_image", "")
        if image and image.startswith("http"):
            embed.set_image(url=image)

        # Footer
        if goodbye_config.get("embed_footer"):
            footer_text = self.format_message(goodbye_config["embed_footer"], member, guild)
            embed.set_footer(text=footer_text)

        return embed

    # ------------------------------------------------------------------- #
    #  Event Listeners                                                     #
    # ------------------------------------------------------------------- #
    @commands.Cog.listener()
    async def on_member_join(self, member:
        disnake.Member):
        """Handle member join event."""
        if member.bot:
            return

        config = self.get_guild_config(member.guild.id)

        # Send welcome message
        welcome_channel_id = config["welcome"].get("channel")
        if config["welcome"].get("enabled") and welcome_channel_id:
            channel = self.bot.get_channel(welcome_channel_id)
            if channel and hasattr(channel, "send"):
                try:
                    embed = await self.create_welcome_embed(member, member.guild, config)
                    await channel.send(embed=embed, allowed_mentions=disnake.AllowedMentions(users=True))
                except Exception as e:
                    print(f"[GreetingsAndGoodbyes] Error sending welcome message: {e}")
            else:
                print(f"[GreetingsAndGoodbyes] Welcome channel not found or invalid: {welcome_channel_id}")
        # Send welcome DM
        if config["welcome"].get("dm_enabled"):
            try:
                message = self.format_message(
                    config["welcome"].get("dm_message", "Welcome!"),
                    member,
                    member.guild
                )
                await member.send(message)
            except disnake.Forbidden:
                print(f"[GreetingsAndGoodbyes] Cannot DM {member} (privacy settings)")
            except Exception as e:
                print(f"[GreetingsAndGoodbyes] Error sending DM: {e}")

        # Assign auto-roles
        auto_roles = config["welcome"].get("auto_roles", [])
        if auto_roles:
            for role_id in auto_roles:
                role = member.guild.get_role(role_id)
                if role:
                    try:
                        # Only add role if bot can manage it
                        if member.guild.me.top_role > role and role < member.guild.me.top_role:
                            await member.add_roles(role, reason="Auto-role on join")
                        else:
                            print(f"[GreetingsAndGoodbyes] Cannot add role {role.name}: insufficient permissions.")
                    except Exception as e:
                        print(f"[GreetingsAndGoodbyes] Error adding role {role.name}: {e}")
                else:
                    print(f"[GreetingsAndGoodbyes] Auto-role not found: {role_id}")

    @commands.Cog.listener()
    async def on_member_remove(self, member:
        disnake.Member):
        """Handle member leave event."""
        if member.bot:
            return

        config = self.get_guild_config(member.guild.id)
        goodbye_channel_id = config["goodbye"].get("channel")
        if config["goodbye"].get("enabled") and goodbye_channel_id:
            channel = self.bot.get_channel(goodbye_channel_id)
            if channel and hasattr(channel, "send"):
                try:
                    embed = await self.create_goodbye_embed(member, member.guild, config)
                    await channel.send(embed=embed, allowed_mentions=disnake.AllowedMentions(users=True))
                except Exception as e:
                    print(f"[GreetingsAndGoodbyes] Error sending goodbye message: {e}")
            else:
                print(f"[GreetingsAndGoodbyes] Goodbye channel not found or invalid: {goodbye_channel_id}")
        # No test message logic here; only actual goodbye event handling


# --------------------------------------------------------------------------- #
#  Setup Function                                                             #
# --------------------------------------------------------------------------- #
def setup(bot: commands.Bot):
    """Load the GreetingsAndGoodbyes cog."""
    bot.add_cog(GreetingsAndGoodbyes(bot))
    print("[OK] GreetingsAndGoodbyes cog loaded - Advanced customization ready")
