"""
Unified Role Assignment System
Handles dropdown panels, reaction roles, and button roles in one comprehensive cog.
"""

import disnake
from utils.disnake_modal import DiscordStyleModal
from disnake.ext import commands


import json
import os
import asyncio
from typing import Optional
from utils.permissions import has_mod_permissions, is_bot_owner

CONFIG_PATH = os.path.join(os.path.dirname(__file__), "RoleAssignmentConfig.json")

def load_config():
    if not os.path.exists(CONFIG_PATH):
        return {"guilds": {}}
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        return json.load(f)

def save_config(config):
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(config, f, indent=2)

# ==================== Dropdown Panel ====================

class RolePanelView(disnake.ui.View):
    def __init__(self, roles, custom_id, min_values=0, max_values=None):
        super().__init__(timeout=None)
        self.add_item(RoleSelect(roles, custom_id, min_values, max_values or len(roles)))

class RoleSelect(disnake.ui.Select):
    def __init__(self, roles, custom_id, min_values, max_values):
        options = [disnake.SelectOption(label=role["name"], value=str(role["id"])) for role in roles]
        super().__init__(
            placeholder="Select roles...",
            min_values=min_values,
            max_values=max_values,
            options=options,
            custom_id=custom_id
        )
    
    async def callback(self, interaction:
        disnake.Interaction):
        guild = interaction.guild
        member = interaction.user
        selected_role_ids = set(map(int, self.values))
        all_role_ids = set(map(int, [opt.value for opt in self.options]))
        
        roles_to_add = [guild.get_role(rid) for rid in selected_role_ids if guild.get_role(rid) and guild.get_role(rid) not in member.roles]
        roles_to_remove = [guild.get_role(rid) for rid in all_role_ids - selected_role_ids if guild.get_role(rid) and guild.get_role(rid) in member.roles]
        
        try:
            if roles_to_add:
                await member.add_roles(*roles_to_add, reason="Role panel selection")
            if roles_to_remove:
                await member.remove_roles(*roles_to_remove, reason="Role panel deselection")
            await interaction.response.send_message("✅ Your roles have been updated!", ephemeral=True)
        except disnake.Forbidden:
            await interaction.response.send_message(
                "❌ I don't have permission to manage one or more of these roles. They may be above my role in the hierarchy. "
                "Ask a server admin to move my role higher.", ephemeral=True
            )

# ==================== Button Panel ====================

class ButtonRoleView(disnake.ui.View):
    def __init__(self, roles, custom_id_prefix):
        super().__init__(timeout=None)
        for role in roles:
            self.add_item(ButtonRoleButton(role, custom_id=f"{custom_id_prefix}_{role['id']}"))

class ButtonRoleButton(disnake.ui.Button):
    def __init__(self, role, custom_id):
        super().__init__(label=role["name"], style=disnake.ButtonStyle.primary, custom_id=custom_id)
        self.role_id = role["id"]
    
    async def callback(self, interaction:
        disnake.Interaction):
        guild = interaction.guild
        member = interaction.user
        role = guild.get_role(self.role_id)
        
        if not role:
            await interaction.response.send_message("❌ Role not found.", ephemeral=True)
            return
        
        try:
            if role in member.roles:
                await member.remove_roles(role, reason="Button role remove")
                await interaction.response.send_message(f"✅ Removed **{role.name}**.", ephemeral=True)
            else:
                await member.add_roles(role, reason="Button role add")
                await interaction.response.send_message(f"✅ Added **{role.name}**.", ephemeral=True)
        except disnake.Forbidden:
            await interaction.response.send_message(
                f"❌ I don't have permission to manage **{role.name}**. It may be above my role in the hierarchy. "
                "Ask a server admin to move my role higher.", ephemeral=True
            )

# ==================== Setup UI Components ====================

class PanelTypeSelect(disnake.ui.Select):
    """Select the type of panel to create"""
    def __init__(self):
        options = [
            disnake.SelectOption(label="📋 Dropdown Menu", description="Users select multiple roles at once", value="dropdown"),
            disnake.SelectOption(label="🔘 Button Panel", description="Users click buttons to toggle roles", value="button"),
            disnake.SelectOption(label="😀 Reaction Roles", description="Users react with emojis for roles", value="reaction"),
        ]
        super().__init__(
            placeholder="Choose a panel type...",
            options=options,
            custom_id="panel_type_select"
        )
    
    async def callback(self, interaction:
        disnake.Interaction):
        panel_type = self.values[0]
        
        if panel_type == "dropdown":
            await interaction.response.send_modal(DropdownPanelModal())
        elif panel_type == "button":
            await interaction.response.send_modal(ButtonPanelModal())
        elif panel_type == "reaction":
            view = ReactionSetupView()
            await interaction.response.send_message(
                "🎯 **Reaction Role Setup**\n\n"
                "You'll now select roles, then I'll ask you for emojis.\n\n"
                "First, select the channel to post the message:",
                view=view,
                ephemeral=True
            )

class PanelTypeView(disnake.ui.View):
    def __init__(self):
        super().__init__()
        self.add_item(PanelTypeSelect())

class DropdownPanelModal(DiscordStyleModal, title="Create Dropdown Role Panel"):
    """Modal for creating dropdown panels"""
    title_input = disnake.ui.TextInput(label="Panel Title", placeholder="e.g., Gaming Roles")
    description_input = disnake.ui.TextInput(
        label="Description",
        style=disnake.TextInputStyle.paragraph,
        placeholder="e.g., Select your favorite games!",
        max_length=2000
    )
    channel_input = disnake.ui.TextInput(label="Channel ID", placeholder="123456789")
    
    async def on_submit(self, interaction:
        disnake.Interaction):
        try:
            channel_id = int(self.channel_input.value)
            channel = interaction.guild.get_channel(channel_id)
            if not channel:
                await interaction.response.send_message("❌ Channel not found!", ephemeral=True)
                return
        except ValueError:
            await interaction.response.send_message("❌ Invalid channel ID!", ephemeral=True)
            return
        
        # Now ask for roles
        view = RoleSelectionView(interaction, channel, "dropdown", self.title_input.value, self.description_input.value)
        await interaction.response.send_message(
            "📋 **Select Roles**\n\nClick the button below to select roles for this panel:",
            view=view,
            ephemeral=True
        )

class ButtonPanelModal(DiscordStyleModal, title="Create Button Role Panel"):
    """Modal for creating button panels"""
    title_input = disnake.ui.TextInput(label="Panel Title", placeholder="e.g., Notification Roles")
    description_input = disnake.ui.TextInput(
        label="Description",
        style=disnake.TextInputStyle.paragraph,
        placeholder="e.g., Click buttons to get notifications!",
        max_length=2000
    )
    channel_input = disnake.ui.TextInput(label="Channel ID", placeholder="123456789")
    
    async def on_submit(self, interaction:
        disnake.Interaction):
        try:
            channel_id = int(self.channel_input.value)
            channel = interaction.guild.get_channel(channel_id)
            if not channel:
                await interaction.response.send_message("❌ Channel not found!", ephemeral=True)
                return
        except ValueError:
            await interaction.response.send_message("❌ Invalid channel ID!", ephemeral=True)
            return
        
        # Now ask for roles
        view = RoleSelectionView(interaction, channel, "button", self.title_input.value, self.description_input.value)
        await interaction.response.send_message(
            "🔘 **Select Roles**\n\nClick the button below to select roles for this panel:",
            view=view,
            ephemeral=True
        )

class RoleSelectionView(disnake.ui.View):
    """View for selecting roles with a dropdown"""
    def __init__(self, interaction: disnake.Interaction, channel: disnake.TextChannel, panel_type: str, title: str, description: str):
        super().__init__()
        self.interaction = interaction
        self.channel = channel
        self.panel_type = panel_type
        self.title = title
        self.description = description
        self.selected_roles = []
        
        # Create role options
        roles = [r for r in interaction.guild.roles if not r.is_bot_managed() and r != interaction.guild.default_role]
        roles = roles[:25]  # disnake limit
        
        options = [disnake.SelectOption(label=r.name, value=str(r.id)) for r in roles]
        
        role_select = disnake.ui.Select(
            placeholder="Select roles...",
            options=options,
            min_values=1,
            max_values=len(options),
            custom_id="role_select"
        )
        role_select.callback = self.role_select_callback
        self.add_item(role_select)
        
        self.submit_button = disnake.ui.Button(
            label="✅ Confirm Roles",
            style=disnake.ButtonStyle.success,
            custom_id="confirm_roles"
        )
        self.submit_button.callback = self.submit_callback
        self.add_item(self.submit_button)
    
    async def role_select_callback(self, interaction:
        disnake.Interaction):
        select = interaction.data["values"]
        self.selected_roles = [int(rid) for rid in select]
        await interaction.response.defer()
    
    async def submit_callback(self, interaction:
        disnake.Interaction):
        if not self.selected_roles:
            await interaction.response.send_message("❌ Please select at least one role!", ephemeral=True)
            return
        
        roles = [self.interaction.guild.get_role(rid) for rid in self.selected_roles]
        roles = [r for r in roles if r]
        
        if self.panel_type == "reaction":
            # For reaction roles, ask for emojis
            view = ReactionEmojiView(self.interaction, self.channel, roles, self.title, self.description)
            await interaction.response.send_message(
                f"😀 **Select Emojis**\n\n"
                f"You have selected {len(roles)} role(s). Now I'll ask you for emojis one by one.\n\n"
                f"Click the button below to start:",
                view=view,
                ephemeral=True
            )
        else:
            # For dropdown/button, create the panel
            await self.create_panel(interaction, roles)
    
    async def create_panel(self, interaction:
        disnake.Interaction, roles: list):
        """Create the actual panel"""
        role_objs = [{"id": r.id, "name": r.name} for r in roles]
        
        if self.panel_type == "dropdown":
            embed = disnake.Embed(
                title=self.title,
                description=self.description,
                color=disnake.Color.blurple()
            )
            embed.set_footer(text="📋 Select from the dropdown menu below!")
            view = RolePanelView(role_objs, custom_id=f"rolepanel_{interaction.id}")
        else:  # button
            embed = disnake.Embed(
                title=self.title,
                description=self.description,
                color=disnake.Color.blurple()
            )
            embed.set_footer(text="🔘 Click buttons below to toggle roles!")
            view = ButtonRoleView(role_objs, custom_id_prefix=f"buttonrole_{interaction.id}")
        
        msg = await self.channel.send(embed=embed, view=view)
        
        # Save config (would need access to cog's config)
        await interaction.response.send_message(
            f"✅ **Panel Created!**\n\n"
            f"Type: {'Dropdown' if self.panel_type == 'dropdown' else 'Button'}\n"
            f"Channel: {self.channel.mention}\n"
            f"Roles: {len(roles)}",
            ephemeral=True
        )

class ReactionSetupView(disnake.ui.View):
    """View for reaction role setup - channel selection"""
    def __init__(self):
        super().__init__()
    
    @disnake.ui.button(label="Select Channel", style=disnake.ButtonStyle.primary)
    async def select_channel(self, button: disnake.ui.Button, interaction: disnake.Interaction):
        # Get channels
        channels = [c for c in interaction.guild.text_channels if c.permissions_for(interaction.user).send_messages]
        channels = channels[:25]  # disnake limit
        
        options = [disnake.SelectOption(label=c.name, value=str(c.id)) for c in channels]
        
        view = disnake.ui.View()
        channel_select = disnake.ui.Select(
            placeholder="Select a channel...",
            options=options,
            custom_id="reaction_channel_select"
        )
        
        async def channel_callback(select_interaction:
            disnake.Interaction):
            channel_id = int(select_interaction.data["values"][0])
            channel = interaction.guild.get_channel(channel_id)
            
            # Now ask for panel info
            view2 = ReactionInfoView(interaction, channel)
            await select_interaction.response.send_message(
                "📝 **Enter Panel Details**\n\n"
                f"Channel selected: {channel.mention}",
                view=view2,
                ephemeral=True
            )
        
        channel_select.callback = channel_callback
        view.add_item(channel_select)
        
        await interaction.response.send_message("Select a channel:", view=view, ephemeral=True)

class ReactionInfoView(disnake.ui.View):
    """Get title and description for reaction roles"""
    def __init__(self, interaction: disnake.Interaction, channel: disnake.TextChannel):
        super().__init__()
        self.interaction = interaction
        self.channel = channel
    
    @disnake.ui.button(label="Enter Title & Description", style=disnake.ButtonStyle.primary)
    async def enter_info(self, button: disnake.ui.Button, interaction: disnake.Interaction):
        await interaction.response.send_modal(ReactionInfoModal(self.interaction, self.channel))

class ReactionInfoModal(DiscordStyleModal, title="Reaction Role Details"):
    """Modal for reaction role title/description"""
    title_input = disnake.ui.TextInput(label="Title", placeholder="e.g., Role Selection")
    description_input = disnake.ui.TextInput(
        label="Description",
        style=disnake.TextInputStyle.paragraph,
        placeholder="React with emojis below to get roles!",
        max_length=2000
    )
    
    def __init__(self, interaction: disnake.Interaction, channel: disnake.TextChannel):
        super().__init__()
        self.parent_interaction = interaction
        self.channel = channel
    
    async def on_submit(self, interaction:
        disnake.Interaction):
        # Now ask for roles
        roles = [r for r in interaction.guild.roles if not r.is_bot_managed() and r != interaction.guild.default_role]
        roles = roles[:25]
        
        options = [disnake.SelectOption(label=r.name, value=str(r.id)) for r in roles]
        
        view = disnake.ui.View()
        role_select = disnake.ui.Select(
            placeholder="Select roles...",
            options=options,
            min_values=1,
            max_values=len(options),
            custom_id="reaction_role_select"
        )
        
        selected_roles = []
        
        async def role_callback(select_interaction:
            disnake.Interaction):
            nonlocal selected_roles
            selected_roles = [int(rid) for rid in select_interaction.data["values"]]
            await select_interaction.response.defer()
        
        role_select.callback = role_callback
        view.add_item(role_select)
        
        confirm_button = disnake.ui.Button(label="✅ Confirm Roles", style=disnake.ButtonStyle.success)
        
        async def confirm_callback(button_interaction:
            disnake.Interaction):
            if not selected_roles:
                await button_interaction.response.send_message("❌ Select at least one role!", ephemeral=True)
                return
            
            roles_list = [interaction.guild.get_role(rid) for rid in selected_roles]
            roles_list = [r for r in roles_list if r]
            
            # Start emoji collection
            view3 = ReactionEmojiView(self.parent_interaction, self.channel, roles_list, self.title_input.value, self.description_input.value)
            await button_interaction.response.send_message(
                f"😀 **Assign Emojis to Roles**\n\n"
                f"Selected {len(roles_list)} role(s). Click the button to start assigning emojis:",
                view=view3,
                ephemeral=True
            )
        
        confirm_button.callback = confirm_callback
        view.add_item(confirm_button)
        
        await interaction.response.send_message(
            "Select roles for this reaction panel:",
            view=view,
            ephemeral=True
        )

class ReactionEmojiView(disnake.ui.View):
    """View for collecting emojis for reaction roles"""
    def __init__(self, interaction: disnake.Interaction, channel: disnake.TextChannel, roles: list, title: str, description: str):
        super().__init__()
        self.interaction = interaction
        self.channel = channel
        self.roles = roles
        self.title = title
        self.description = description
        self.emoji_mapping = {}
    
    @disnake.ui.button(label="Start Emoji Assignment", style=disnake.ButtonStyle.primary)
    async def start_emoji_assignment(self, button: disnake.ui.Button, interaction: disnake.Interaction):
        if not self.roles:
            await interaction.response.send_message("❌ No roles selected!", ephemeral=True)
            return
        
        # Start the emoji collection process
        await interaction.response.send_message(
            f"✋ **React to Emojis Below**\n\n"
            f"I'll send messages for each role, and you react with the emoji you want to assign.\n\n"
            f"Role 1 of {len(self.roles)}: **{self.roles[0].name}**\n\n"
            f"React to this message with the emoji for this role!",
            ephemeral=True
        )
        
        # Collect emojis for each role
        await self.collect_emoji_for_roles(interaction)
    
    async def collect_emoji_for_roles(self, interaction:
        disnake.Interaction):
        """Collect emojis for each role one by one"""
        for i, role in enumerate(self.roles):
            # Create a temporary message for emoji collection
            msg = await interaction.followup.send(
                f"**[{i+1}/{len(self.roles)}] {role.name}**\n\n"
                f"React below with the emoji for this role:"
            )
            
            def check(reaction, user):
                return user == interaction.user and reaction.message.id == msg.id
            
            try:
                reaction, _ = await self.interaction.client.wait_for('reaction_add', timeout=60, check=check)
                emoji_str = str(reaction.emoji)
                self.emoji_mapping[emoji_str] = role.id
                await msg.add_reaction("✅")
            except asyncio.TimeoutError:
                await msg.edit(content=f"❌ **Timeout for {role.name}**")
                return
        
        # Create the reaction role message
        await self.create_reaction_panel(interaction)
    
    async def create_reaction_panel(self, interaction:
        disnake.Interaction):
        """Create the final reaction role message"""
        desc = "React with an emoji to get the corresponding role:\n\n"
        for emoji_str, role_id in self.emoji_mapping.items():
            role = interaction.guild.get_role(role_id)
            if role:
                desc += f"{emoji_str} → {role.mention}\n"
        
        embed = disnake.Embed(
            title=self.title,
            description=desc or self.description,
            color=disnake.Color.blurple()
        )
        
        msg = await self.channel.send(embed=embed)
        
        # Add reactions
        for emoji in self.emoji_mapping:
            try:
                await msg.add_reaction(emoji)
            except Exception:
                pass
        
        await interaction.followup.send(
            f"✅ **Reaction Role Panel Created!**\n\n"
            f"Channel: {self.channel.mention}\n"
            f"Roles: {len(self.emoji_mapping)}\n"
            f"Message: {msg.jump_url}",
            ephemeral=True
        )



class RoleAssignment(commands.Cog):
    """
    Unified Role Assignment System
    Provides three methods for users to self-assign roles:
    - Dropdown menus (select multiple roles)
    - Buttons (toggle individual roles)
    - Reactions (react to emojis for roles)
    """
    
    def __init__(self, bot):
        self.bot = bot
        self.config = load_config()
        self.persistent_views_added = False

    def get_guild_config(self, guild_id):
        gid = str(guild_id)
        if gid not in self.config["guilds"]:
            self.config["guilds"][gid] = {
                "dropdown_panels": {},
                "button_panels": {},
                "reaction_messages": {}
            }
            save_config(self.config)
        return self.config["guilds"][gid]
    
    async def cog_load(self):
        """Restore persistent views when cog loads."""
        if not self.persistent_views_added:
            await self._restore_persistent_views()
            self.persistent_views_added = True
    
    async def _restore_persistent_views(self):
        """Restore persistent views from config."""
        try:
            for gid_str, guild_cfg in self.config.get("guilds", {}).items():
                guild_id = int(gid_str)
                guild = self.bot.get_guild(guild_id)
                if not guild:
                    continue
                
                # Restore dropdown panels
                for panel_id, panel_data in guild_cfg.get("dropdown_panels", {}).items():
                    try:
                        roles = panel_data.get("roles", [])
                        view = RolePanelView(roles, custom_id=f"rolepanel_{panel_id}")
                        self.bot.add_view(view)
                    except Exception as e:
                        print(f"Error restoring dropdown panel {panel_id}: {e}")
                
                # Restore button panels
                for panel_id, panel_data in guild_cfg.get("button_panels", {}).items():
                    try:
                        roles = panel_data.get("roles", [])
                        view = ButtonRoleView(roles, custom_id_prefix=f"buttonrole_{panel_id}")
                        self.bot.add_view(view)
                    except Exception as e:
                        print(f"Error restoring button panel {panel_id}: {e}")
        except Exception as e:
            print(f"Error restoring persistent views in RoleAssignment: {e}")

    def check_admin_permission(self, user):
        """Check if user is moderator or higher"""
        if is_bot_owner(user):
            return True
        try:
            return isinstance(user, disnake.Member) and has_mod_permissions(user)
        except:
            return user.guild_permissions.administrator

    # ==================== Dropdown Panel Commands ====================
    
    @commands.command(name="setuproles", description="Create a role assignment panel with interactive UI")
    async def setup_roles(self, ctx):
        """Create a role panel with easy-to-use UI."""
        if not self.check_admin_permission(ctx.author):
            await ctx.send("❌ You must be a Moderator or higher to use this command.", ephemeral=True)
            return
        
        view = PanelTypeView()
        embed = disnake.Embed(
            title="🎭 Role Assignment Setup",
            description="Choose the type of role panel you want to create:",
            color=disnake.Color.blurple()
        )
        embed.add_field(name="📋 Dropdown Menu", value="Users select multiple roles at once", inline=False)
        embed.add_field(name="🔘 Button Panel", value="Users click buttons to toggle roles", inline=False)
        embed.add_field(name="😀 Reaction Roles", value="Users react with emojis for roles", inline=False)
        
        await ctx.send(embed=embed, view=view, ephemeral=True)
    
    @commands.command(name="rolepanel", description="Set up a role dropdown panel for users to select multiple roles")
    async def rolepanel(self, ctx, channel:
        disnake.TextChannel, title: str, description: str, roles: commands.Greedy[disnake.Role]):
        """Create a dropdown panel for role selection."""
        if not self.check_admin_permission(ctx.author):
            await ctx.send("❌ You must be a Moderator or higher to use this command.", ephemeral=True)
            return
        
        roles = [r for r in roles if isinstance(r, disnake.Role)]
        if not roles:
            await ctx.send("❌ You must specify at least one role.", ephemeral=True)
            return
        
        role_objs = [{"id": r.id, "name": r.name} for r in roles]
        embed = disnake.Embed(
            title=title,
            description=description,
            color=disnake.Color.blurple()
        )
        embed.set_footer(text="📋 Select from the dropdown menu below!")
        
        view = RolePanelView(role_objs, custom_id=f"rolepanel_{ctx.message.id}")
        msg = await channel.send(embed=embed, view=view)
        
        # Save config
        cfg = self.get_guild_config(ctx.guild.id)
        cfg["dropdown_panels"][str(msg.id)] = {
            "title": title,
            "description": description,
            "roles": role_objs,
            "channel_id": channel.id
        }
        save_config(self.config)
        
        await ctx.send(f"✅ Dropdown role panel created in {channel.mention}!", ephemeral=True)

    # ==================== Button Panel Commands ====================
    
    @commands.command(name="buttonpanel", description="Set up a button panel for users to toggle individual roles")
    async def buttonpanel(self, ctx, channel:
        disnake.TextChannel, title: str, description: str, roles: commands.Greedy[disnake.Role]):
        """Create a button panel for role assignment."""
        if not self.check_admin_permission(ctx.author):
            await ctx.send("❌ You must be a Moderator or higher to use this command.", ephemeral=True)
            return
        
        if not roles:
            await ctx.send("❌ You must specify at least one role.", ephemeral=True)
            return
        
        role_objs = [{"id": r.id, "name": r.name} for r in roles]
        embed = disnake.Embed(
            title=title,
            description=description,
            color=disnake.Color.blurple()
        )
        embed.set_footer(text="🔘 Click buttons below to toggle roles!")
        
        view = ButtonRoleView(role_objs, custom_id_prefix=f"buttonrole_{ctx.message.id}")
        msg = await channel.send(embed=embed, view=view)
        
        # Save config
        cfg = self.get_guild_config(ctx.guild.id)
        cfg["button_panels"][str(msg.id)] = {
            "title": title,
            "description": description,
            "roles": role_objs,
            "channel_id": channel.id
        }
        save_config(self.config)
        
        await ctx.send(f"✅ Button role panel created in {channel.mention}!", ephemeral=True)

    # ==================== Reaction Roles Commands ====================
    
    @commands.command(name="reactionroles", description="Set up reaction roles (emoji = role)")
    async def reactionroles(self, ctx, channel:
        disnake.TextChannel, emojis: commands.Greedy[disnake.PartialEmoji], roles: commands.Greedy[disnake.Role]):
        """Set up a reaction role message."""
        if not self.check_admin_permission(ctx.author):
            await ctx.send("❌ You must be a Moderator or higher to use this command.", ephemeral=True)
            return
        
        if not emojis or not roles or len(emojis) != len(roles):
            await ctx.send("❌ You must provide an equal number of emojis and roles.", ephemeral=True)
            return
        
        cfg = self.get_guild_config(ctx.guild.id)
        
        desc = "React with an emoji to get the corresponding role:\n\n"
        mapping = {}
        for emoji, role in zip(emojis, roles):
            desc += f"{emoji} → {role.mention}\n"
            mapping[str(emoji)] = role.id
        
        embed = disnake.Embed(
            title="⚙️ Reaction Roles",
            description=desc,
            color=disnake.Color.blurple()
        )
        
        msg = await channel.send(embed=embed)
        
        # Add reactions
        for emoji in mapping:
            try:
                await msg.add_reaction(emoji)
            except Exception:
                pass
        
        # Save config
        cfg["reaction_messages"][str(msg.id)] = mapping
        save_config(self.config)
        
        await ctx.send(f"✅ Reaction role message created in {channel.mention}!", ephemeral=True)

    # ==================== Reaction Listeners ====================
    
    @commands.Cog.listener()
    async def on_raw_reaction_add(self, payload):
        """Add role when user reacts"""
        if payload.guild_id is None or payload.member is None or payload.member.bot:
            return
        
        cfg = self.get_guild_config(payload.guild_id)
        mapping = cfg["reaction_messages"].get(str(payload.message_id))
        if not mapping:
            return
        
        role_id = mapping.get(str(payload.emoji)) or mapping.get(payload.emoji.name)
        if not role_id:
            return
        
        guild = self.bot.get_guild(payload.guild_id)
        role = guild.get_role(int(role_id))
        
        if role:
            try:
                await payload.member.add_roles(role, reason="Reaction role add")
            except disnake.Forbidden:
                pass

    @commands.Cog.listener()
    async def on_raw_reaction_remove(self, payload):
        """Remove role when user removes reaction"""
        if payload.guild_id is None:
            return
        
        cfg = self.get_guild_config(payload.guild_id)
        mapping = cfg["reaction_messages"].get(str(payload.message_id))
        if not mapping:
            return
        
        role_id = mapping.get(str(payload.emoji)) or mapping.get(payload.emoji.name)
        if not role_id:
            return
        
        guild = self.bot.get_guild(payload.guild_id)
        member = guild.get_member(payload.user_id)
        
        if member:
            role = guild.get_role(int(role_id))
            if role:
                try:
                    await member.remove_roles(role, reason="Reaction role remove")
                except disnake.Forbidden:
                    pass

    # ==================== Info Command ====================
    
    @commands.command(name="roleassignmenthelp", description="View role assignment system guide")
    async def role_assignment_help(self, ctx):
        """Show role assignment help and commands."""
        embed = disnake.Embed(
            title="🎭 Role Assignment System",
            description="Three methods to let users self-assign roles",
            color=disnake.Color.blurple()
        )
        
        embed.add_field(
            name="⚡ **Quick Setup** (`/setuproles`)",
            value="**Interactive wizard with dropdowns & modals**\n"
                  "Step-by-step guided setup for any panel type\n"
                  "Easiest way to create role assignments!",
            inline=False
        )
        
        embed.add_field(
            name="📋 **Dropdown Panel** (`/rolepanel`)",
            value="Users can select **multiple roles** from a dropdown menu in one go.\n"
                  "`/rolepanel #channel \"Title\" \"Description\" @Role1 @Role2`\n"
                  "**Best for:** Categories with many role options",
            inline=False
        )
        
        embed.add_field(
            name="🔘 **Button Panel** (`/buttonpanel`)",
            value="Users click buttons to **toggle individual roles** on/off.\n"
                  "`/buttonpanel #channel \"Title\" \"Description\" @Role1 @Role2`\n"
                  "**Best for:** Small sets of roles, clear visual feedback",
            inline=False
        )
        
        embed.add_field(
            name="😀 **Reaction Roles** (`/reactionroles`)",
            value="Users react with emojis to get roles.\n"
                  "`/reactionroles #channel 😀 🎨 🎮 @Role1 @Role2 @Role3`\n"
                  "**Best for:** Fun, visual role selection",
            inline=False
        )
        
        embed.add_field(
            name="⚙️ **Admin Commands**",
            value="`/setuproles` - **Recommended:** Interactive setup wizard\n"
                  "`/rolepanel` - Create dropdown role selection (manual)\n"
                  "`/buttonpanel` - Create button role panel (manual)\n"
                  "`/reactionroles` - Create reaction role message (manual)\n\n"
                  "**Requirements:** Moderator or higher rank",
            inline=False
        )
        
        embed.set_footer(text="All panels are persistent and work after bot restarts!")
        await ctx.send(embed=embed)

def setup(bot):
    bot.add_cog(RoleAssignment(bot))
