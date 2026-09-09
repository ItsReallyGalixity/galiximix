"""
SelfRoles - Unified Self-Assign Role System
A simplified, user-friendly role management cog.

Features:
- Dropdown role panels
- Button role panels  
- Reaction roles
- Auto-role (welcome roles)
- Interactive setup wizard
"""

import disnake
from disnake.ext import commands
import json
import os
from typing import Optional, List
import asyncio
from utils.disnake_modal import DiscordStyleModal

CONFIG_PATH = os.path.join(os.path.dirname(__file__), "SelfRolesConfig.json")

MAX_REACTION_ROLES = 15

def load_config():
    """Load configuration from JSON file."""
    if not os.path.exists(CONFIG_PATH):
        return {"guilds": {}}
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"guilds": {}}

def save_config(config):
    """Save configuration to JSON file."""
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(config, f, indent=2)


# ==================== Role Panel Views ====================

class RoleDropdownView(disnake.ui.View):
    """Dropdown menu for selecting multiple roles."""
    def __init__(self, panel_id: str, roles: List[dict], min_values: int = 0, max_values: int = None):
        super().__init__(timeout=None)
        self.panel_id = panel_id
        options = [
            disnake.SelectOption(label=r["name"], value=str(r["id"]), emoji=r.get("emoji"))
            for r in roles
        ]
        select = disnake.ui.Select(
            placeholder="🎭 Select your roles...",
            min_values=min_values,
            max_values=max_values or len(roles),
            options=options,
            custom_id=f"selfrole_dropdown_{panel_id}"
        )
        select.callback = self._callback
        self.add_item(select)
    
    async def _callback(self, interaction:
        disnake.ApplicationCommandInteraction):
        guild = interaction.guild
        member = interaction.user
        selected_ids = set(map(int, self.children[0].values))
        all_ids = set(int(opt.value) for opt in self.children[0].options)
        
        # Determine roles to add/remove
        roles_to_add = [guild.get_role(rid) for rid in selected_ids if guild.get_role(rid)]
        roles_to_remove = [guild.get_role(rid) for rid in all_ids - selected_ids if guild.get_role(rid)]
        
        try:
            if roles_to_add:
                await member.add_roles(*roles_to_add, reason="Self-role selection")
            if roles_to_remove:
                await member.remove_roles(*roles_to_remove, reason="Self-role deselection")
            await interaction.response.send_message(
                "✅ Your roles have been updated!", ephemeral=True
            )
        except disnake.Forbidden:
            await interaction.response.send_message(
                "❌ I don't have permission to manage these roles. The roles may be above my position in the hierarchy. "
                "Ask a server admin to move my role higher.", ephemeral=True
            )


class RoleButtonView(disnake.ui.View):
    """Button panel for toggling individual roles."""
    def __init__(self, panel_id: str, roles: List[dict]):
        super().__init__(timeout=None)
        self.panel_id = panel_id
        for role in roles:
            button = disnake.ui.Button(
                label=role["name"],
                style=disnake.ButtonStyle.primary,
                emoji=role.get("emoji"),
                custom_id=f"selfrole_button_{panel_id}_{role['id']}"
            )
            button.callback = self._make_callback(role["id"])
            self.add_item(button)
    
    def _make_callback(self, role_id: int):
        async def callback(interaction:
            disnake.ApplicationCommandInteraction):
            guild = interaction.guild
            member = interaction.user
            role = guild.get_role(role_id)
            
            if not role:
                await interaction.response.send_message("❌ Role not found.", ephemeral=True)
                return
            
            try:
                if role in member.roles:
                    await member.remove_roles(role, reason="Self-role toggle")
                    await interaction.response.send_message(
                        f"✅ Removed **{role.name}**", ephemeral=True
                    )
                else:
                    await member.add_roles(role, reason="Self-role toggle")
                    await interaction.response.send_message(
                        f"✅ Added **{role.name}**", ephemeral=True
                    )
            except disnake.Forbidden:
                await interaction.response.send_message(
                    f"❌ I don't have permission to manage **{role.name}**. It may be above my role in the hierarchy. "
                    "Ask a server admin to move my role higher.", ephemeral=True
                )
        return callback


# ==================== Setup Views ====================

class RoleSetupSelect(disnake.ui.Select):
    """Select type of role panel to create."""
    def __init__(self, cog):
        self.cog = cog
        options = [
            disnake.SelectOption(
                label="📋 Dropdown Menu",
                description="Users select multiple roles from a dropdown",
                value="dropdown"
            ),
            disnake.SelectOption(
                label="🔘 Button Panel",
                description="Users click buttons to toggle roles",
                value="buttons"
            ),
            disnake.SelectOption(
                label="😀 Reaction Roles",
                description="Users react with emojis to get roles",
                value="reaction"
            ),
        ]
        super().__init__(
            placeholder="Choose panel type...",
            options=options,
            custom_id="selfrole_setup_type"
        )
    
    async def callback(self, interaction:
        disnake.ApplicationCommandInteraction):
        """Show modal when panel type is selected."""
        panel_type = self.values[0]
        modal = RoleSelectModal(panel_type, self.cog)
        await interaction.response.send_modal(modal)


class RoleSetupView(disnake.ui.View):
    """Interactive role panel setup wizard."""
    def __init__(self, cog):
        super().__init__(timeout=300)
        self.cog = cog
        self.add_item(RoleSetupSelect(cog))


class RoleSelectModal(DiscordStyleModal):
    """Modal for entering role panel details."""
    def __init__(self, panel_type: str, cog):
        self.panel_type = panel_type
        self.cog = cog
        
        self.title_input = disnake.ui.TextInput(
            label="Title",
            placeholder="🎭 Role Selection",
            required=True,
            max_length=100
        )
        self.description_input = disnake.ui.TextInput(
            label="Description",
            placeholder="Select roles from the menu below!",
            required=False,
            max_length=500,
            style=disnake.TextInputStyle.paragraph
        )
        self.channel_input = disnake.ui.TextInput(
            label="Channel ID (optional)",
            placeholder="Leave blank to use current channel",
            required=False,
            min_length=15,
            max_length=25
        )
        super().__init__(
            title="📝 Create Role Panel",
            components=[
                self.title_input,
                self.description_input,
                self.channel_input,
            ],
        )
    
    async def on_submit(self, interaction:
        disnake.ApplicationCommandInteraction):
        """Handle modal submission - show role selector."""
        await interaction.response.defer(ephemeral=True)
        
        try:
            title = self.title_input.value
            description = self.description_input.value or "Select your roles!"
            
            # Try to parse channel if provided
            channel = interaction.channel
            if self.channel_input.value:
                try:
                    channel = interaction.guild.get_channel(int(self.channel_input.value))
                    if not channel:
                        await interaction.followup.send(
                            "❌ Channel not found! Using current channel.",
                            ephemeral=True
                        )
                        channel = interaction.channel
                except ValueError:
                    await interaction.followup.send(
                        "❌ Invalid channel ID format! Using current channel.",
                        ephemeral=True
                    )
                    channel = interaction.channel
            
            # Get available roles that bot can manage (below bot's highest role)
            bot_top_role = interaction.guild.me.top_role
            roles = [r for r in interaction.guild.roles 
                    if r < bot_top_role and not r.managed and r != interaction.guild.default_role]
            roles = roles[:25]  # disnake select limit
            
            if not roles:
                await interaction.followup.send(
                    "❌ No roles available! The bot can only assign roles that are **below** the bot's highest role in the hierarchy. "  
                    "Check server settings to raise the bot's role position.",
                    ephemeral=True
                )
                return
            
            # Show role selector
            view = RoleSelectView(self.cog, self.panel_type, title, description, channel, interaction)
            await interaction.followup.send(
                "📋 Select roles for this panel:",
                view=view,
                ephemeral=True
            )
        except Exception as e:
            await interaction.followup.send(
                f"❌ Error: {str(e)}",
                ephemeral=True
            )


# ==================== Role Selection View ====================

class RoleSelectView(disnake.ui.View):
    """View for selecting which roles to add to a panel."""
    def __init__(self, cog, panel_type: str, title: str, description: str, channel: disnake.TextChannel, interaction: disnake.ApplicationCommandInteraction):
        super().__init__(timeout=300)
        self.cog = cog
        self.panel_type = panel_type
        self.title = title
        self.description = description
        self.channel = channel
        self.interaction = interaction
        self.selected_roles = []
        
        # Get available roles that bot can manage (below bot's highest role)
        bot_top_role = interaction.guild.me.top_role
        roles = [r for r in interaction.guild.roles 
                if r < bot_top_role and not r.managed and r != interaction.guild.default_role]
        roles = roles[:25]  # disnake select limit
        
        # Create role selector - sort by name for better UX
        roles = sorted(roles, key=lambda r: r.name)
        options = [disnake.SelectOption(label=r.name, value=str(r.id)) for r in roles]
        max_selectable = len(options)
        if panel_type == "reaction":
            max_selectable = min(max_selectable, MAX_REACTION_ROLES)
        
        role_select = disnake.ui.Select(
            placeholder="Select roles...",
            options=options,
            min_values=1,
            max_values=max_selectable,
            custom_id="role_select_panel"
        )
        role_select.callback = self.role_select_callback
        self.add_item(role_select)
        
        # Add confirm button
        confirm_button = disnake.ui.Button(
            label="✅ Create Panel",
            style=disnake.ButtonStyle.success,
            custom_id="confirm_roles"
        )
        confirm_button.callback = self.confirm_callback
        self.add_item(confirm_button)
    
    async def role_select_callback(self, interaction:
        disnake.ApplicationCommandInteraction):
        """Store selected roles."""
        select = interaction.data["values"]
        self.selected_roles = [int(rid) for rid in select]
        await interaction.response.defer()
    
    async def confirm_callback(self, interaction:
        disnake.ApplicationCommandInteraction):
        """Create the role panel with selected roles."""
        if not self.selected_roles:
            await interaction.response.send_message(
                "❌ Please select at least one role!",
                ephemeral=True
            )
            return
        
        await interaction.response.defer(ephemeral=True)
        
        try:
            # Get role objects
            roles = [self.interaction.guild.get_role(rid) for rid in self.selected_roles]
            roles = [r for r in roles if r]
            
            if self.panel_type == "dropdown":
                panel_id = await self.cog.create_dropdown_panel(
                    self.channel,
                    self.title,
                    self.description,
                    roles
                )
                await interaction.followup.send(
                    f"✅ Dropdown panel created! ({len(roles)} roles)\nPanel ID: `{panel_id}`",
                    ephemeral=True
                )
            elif self.panel_type == "buttons":
                panel_id = await self.cog.create_button_panel(
                    self.channel,
                    self.title,
                    self.description,
                    roles
                )
                await interaction.followup.send(
                    f"✅ Button panel created! ({len(roles)} roles)\nPanel ID: `{panel_id}`",
                    ephemeral=True
                )
            elif self.panel_type == "reaction":
                view = ReactionEmojiAssignmentView(
                    self.cog,
                    self.interaction.channel,
                    self.channel,
                    self.title,
                    self.description,
                    roles,
                )
                await interaction.followup.send(
                    "😀 React to the setup prompts with the emojis you want to use for each selected role.",
                    view=view,
                    ephemeral=True,
                )
            else:
                await interaction.followup.send(
                    f"❌ Unknown panel type: {self.panel_type}",
                    ephemeral=True
                )
        except Exception as e:
            await interaction.followup.send(
                f"❌ Error creating panel: {str(e)}",
                ephemeral=True
            )

# ==================== Auto Role View ====================

class AutoRoleView(disnake.ui.View):
    """View for managing auto-role settings."""
    def __init__(self, cog, guild_id: int):
        super().__init__(timeout=None)
        self.cog = cog
        self.guild_id = guild_id
    
    @disnake.ui.button(label="➕ Add Auto Role", style=disnake.ButtonStyle.green, custom_id="selfrole_auto_add")
    async def add_auto_role(self, button: disnake.ui.Button, interaction: disnake.ApplicationCommandInteraction):
        # Show role selector
        view = AutoRoleSelectorView(self.cog, self.guild_id)
        await interaction.response.send_message(
            "Select a role to add as auto-role:",
            view=view,
            ephemeral=True
        )
    
    @disnake.ui.button(label="➖ Remove Auto Role", style=disnake.ButtonStyle.red, custom_id="selfrole_auto_remove")
    async def remove_auto_role(self, button: disnake.ui.Button, interaction: disnake.ApplicationCommandInteraction):
        cfg = self.cog.get_guild_config(self.guild_id)
        auto_roles = cfg.get("auto_roles", [])
        
        if not auto_roles:
            await interaction.response.send_message(
                "❌ No auto-roles configured.", ephemeral=True
            )
            return
        
        # Show roles to remove
        view = AutoRoleRemoveView(self.cog, self.guild_id, auto_roles)
        await interaction.response.send_message(
            "Select an auto-role to remove:",
            view=view,
            ephemeral=True
        )


class AutoRoleSelectorView(disnake.ui.View):
    """View for selecting a role to add as auto-role."""
    def __init__(self, cog, guild_id: int):
        super().__init__(timeout=60)
        self.cog = cog
        self.guild_id = guild_id
        self.add_item(AutoRoleSelect(cog, guild_id))


class AutoRoleSelect(disnake.ui.Select):
    """Select a role to add."""
    def __init__(self, cog, guild_id: int):
        cfg = cog.get_guild_config(guild_id)
        guild = cog.bot.get_guild(guild_id)
        
        # Get assignable roles (roles below bot's highest role)
        if guild:
            bot_member = guild.me
            assignable = [r for r in guild.role_hierarchy 
                         if r < bot_member.top_role and not r.managed]
        else:
            assignable = []
        
        options = [
            disnake.SelectOption(label=r.name, value=str(r.id))
            for r in assignable[:25]
        ]
        
        super().__init__(
            placeholder="Select a role...",
            options=options,
            custom_id="selfrole_auto_role_select"
        )
    
    async def callback(self, interaction:
        disnake.ApplicationCommandInteraction):
        role_id = int(self.values[0])
        cfg = self.cog.get_guild_config(interaction.guild.id)
        
        auto_roles = cfg.setdefault("auto_roles", [])
        if role_id not in auto_roles:
            auto_roles.append(role_id)
            save_config(self.cog.config)
        
        role = interaction.guild.get_role(role_id)
        await interaction.response.send_message(
            f"✅ Added **{role.name}** to auto-roles!",
            ephemeral=True
        )


class AutoRoleRemoveView(disnake.ui.View):
    """View for selecting auto-role to remove."""
    def __init__(self, cog, guild_id: int, auto_roles: List[int]):
        super().__init__(timeout=60)
        self.cog = cog
        self.guild_id = guild_id
        
        guild = cog.bot.get_guild(guild_id)
        options = [
            disnake.SelectOption(label=guild.get_role(rid).name if guild.get_role(rid) else f"Unknown (ID: {rid})", value=str(rid))
            for rid in auto_roles if guild and guild.get_role(rid)
        ]
        
        select = disnake.ui.Select(
            placeholder="Select role to remove...",
            options=options,
            custom_id="selfrole_auto_remove_select"
        )
        select.callback = self._callback
        self.add_item(select)
    
    async def _callback(self, interaction:
        disnake.ApplicationCommandInteraction):
        role_id = int(self.values[0])
        cfg = self.cog.get_guild_config(interaction.guild.id)
        
        auto_roles = cfg.get("auto_roles", [])
        if role_id in auto_roles:
            auto_roles.remove(role_id)
            save_config(self.cog.config)
        
        role = interaction.guild.get_role(role_id)
        await interaction.response.send_message(
            f"✅ Removed **{role.name}** from auto-roles!",
            ephemeral=True
        )


class ReactionEmojiAssignmentView(disnake.ui.View):
    """Collect custom emojis for each selected role."""
    def __init__(
        self,
        cog,
        setup_channel: disnake.TextChannel,
        target_channel: disnake.TextChannel,
        title: str,
        description: str,
        roles: List[disnake.Role],
    ):
        super().__init__(timeout=300)
        self.cog = cog
        self.setup_channel = setup_channel
        self.target_channel = target_channel
        self.title = title
        self.description = description
        self.roles = roles
        self.emoji_mapping = {}
        self.is_running = False

    @disnake.ui.button(label="🎨 Choose Emojis", style=disnake.ButtonStyle.primary)
    async def choose_emojis(self, button: disnake.ui.Button, interaction: disnake.ApplicationCommandInteraction):
        if self.is_running:
            await interaction.response.send_message(
                "❌ Emoji assignment is already running.",
                ephemeral=True,
            )
            return

        if not self.roles:
            await interaction.response.send_message(
                "❌ No roles selected.",
                ephemeral=True,
            )
            return

        self.is_running = True
        button.disabled = True
        await interaction.response.edit_message(view=self)
        await interaction.followup.send(
            f"📝 I will post {len(self.roles)} setup message(s) in {self.setup_channel.mention}. React to each one with the emoji you want to use.",
            ephemeral=True,
        )

        try:
            role_entries = await self.collect_emoji_for_roles(interaction)
            if role_entries is None:
                return

            await self.cog.create_reaction_panel(
                self.target_channel,
                self.title,
                self.description,
                role_entries,
                interaction,
            )
        finally:
            self.stop()

    async def collect_emoji_for_roles(self, interaction:
        disnake.ApplicationCommandInteraction):
        """Prompt the admin to react with one emoji per role."""
        role_entries = []

        for index, role in enumerate(self.roles, start=1):
            prompt = await self.setup_channel.send(
                f"**Reaction Role Setup [{index}/{len(self.roles)}]**\n"
                f"React to this message with the emoji for {role.mention}."
            )

            while True:
                def check(reaction, user):
                    return user.id == interaction.user.id and reaction.message.id == prompt.id

                try:
                    reaction, _ = await interaction.client.wait_for("reaction_add", timeout=120, check=check)
                except asyncio.TimeoutError:
                    await self._safe_edit_setup_prompt(
                        prompt,
                        f"❌ Timed out while waiting for an emoji for {role.mention}."
                    )
                    await interaction.followup.send(
                        f"❌ Timed out while assigning an emoji for **{role.name}**. Start setup again to retry.",
                        ephemeral=True,
                    )
                    return None

                emoji_str = str(reaction.emoji)
                if emoji_str in self.emoji_mapping:
                    await prompt.channel.send(
                        f"❌ {emoji_str} is already assigned to another role. React again on the same setup message with a different emoji.",
                        delete_after=10,
                    )
                    continue

                self.emoji_mapping[emoji_str] = role.id
                role_entries.append({"id": role.id, "name": role.name, "emoji": emoji_str})
                await self._safe_edit_setup_prompt(
                    prompt,
                    f"✅ {emoji_str} assigned to {role.mention}."
                )
                break

        return role_entries

    async def _safe_edit_setup_prompt(self, message:
        disnake.Message, content: str):
        """Edit a setup prompt without failing the whole flow."""
        try:
            await message.edit(content=content)
        except disnake.HTTPException:
            pass


# ==================== Main Cog ====================

class SelfRoles(commands.Cog):
    """
    Unified Self-Assign Role System
    
    Provides easy-to-use role management with:
    - Dropdown menus for selecting multiple roles
    - Button panels for toggling individual roles
    - Reaction roles
    - Auto-role (roles given on join)
    """
    
    def __init__(self, bot):
        self.bot = bot
        self.config = load_config()
    
    def get_guild_config(self, guild_id: int):
        """Get or create guild configuration."""
        gid = str(guild_id)
        if gid not in self.config["guilds"]:
            self.config["guilds"][gid] = {
                "panels": {},           # Role panels
                "auto_roles": [],       # Roles to give on join
                "reaction_roles": {}    # Emoji -> role mappings
            }
            save_config(self.config)
        return self.config["guilds"][gid]
    
    # ── Component listeners — handle all selfrole panels (no persistent views needed) ──

    @commands.Cog.listener()
    async def on_dropdown(self, interaction: disnake.MessageInteraction):
        cid = interaction.component.custom_id
        if not cid.startswith("selfrole_dropdown_"):
            return
        await interaction.response.defer(ephemeral=True)
        panel_id = cid[len("selfrole_dropdown_"):]
        cfg = load_config()
        panel_data = None
        for guild_cfg in cfg.get("guilds", {}).values():
            panel_data = guild_cfg.get("panels", {}).get(panel_id)
            if panel_data:
                break
        if not panel_data:
            await interaction.edit_original_response(content="❌ Panel not found.")
            return

        guild = interaction.guild
        member = interaction.user
        all_ids = {int(r["id"]) for r in panel_data["roles"]}
        selected_ids = {int(v) for v in interaction.values}
        roles_to_add = [guild.get_role(rid) for rid in selected_ids if guild.get_role(rid)]
        roles_to_remove = [guild.get_role(rid) for rid in (all_ids - selected_ids) if guild.get_role(rid)]
        try:
            if roles_to_add:
                await member.add_roles(*roles_to_add, reason="Self-role selection")
            if roles_to_remove:
                await member.remove_roles(*roles_to_remove, reason="Self-role deselection")
            await interaction.edit_original_response(content="✅ Your roles have been updated!")
        except disnake.Forbidden:
            await interaction.edit_original_response(
                content="❌ I don't have permission to manage these roles. Move my role above the self-roles in server settings."
            )

    @commands.Cog.listener()
    async def on_button_click(self, interaction: disnake.MessageInteraction):
        cid = interaction.component.custom_id
        if not cid.startswith("selfrole_button_"):
            return
        await interaction.response.defer(ephemeral=True)
        parts = cid.split("_")
        if len(parts) < 4:
            return
        role_id = int(parts[-1])
        guild = interaction.guild
        member = interaction.user
        role = guild.get_role(role_id)
        if not role:
            await interaction.edit_original_response(content="❌ Role not found.")
            return
        try:
            if role in member.roles:
                await member.remove_roles(role, reason="Self-role toggle")
                await interaction.edit_original_response(content=f"✅ Removed **{role.name}**")
            else:
                await member.add_roles(role, reason="Self-role toggle")
                await interaction.edit_original_response(content=f"✅ Added **{role.name}**")
        except disnake.Forbidden:
            await interaction.edit_original_response(
                content="❌ I don't have permission to manage that role. Move my role above it in server settings."
            )
    
    # ==================== User Commands ====================
    
    @commands.slash_command(name="myroles", description="View and manage your self-assigned roles")
    async def myroles(self, interaction:
        disnake.ApplicationCommandInteraction):
        """Show user's current self-assigned roles."""
        member = interaction.user
        guild = interaction.guild
        
        # Get all self-assignable roles
        cfg = self.get_guild_config(guild.id)
        all_role_ids = set()
        for panel in cfg.get("panels", {}).values():
            all_role_ids.update(r["id"] for r in panel.get("roles", []))
        
        # Get member's roles that are self-assignable
        member_self_roles = [r for r in member.roles if r.id in all_role_ids]
        
        embed = disnake.Embed(
            title="🎭 Your Roles",
            color=disnake.Color.blurple()
        )
        
        if member_self_roles:
            embed.description = " | ".join(r.mention for r in member_self_roles)
        else:
            embed.description = "You don't have any self-assigned roles yet!"
        
        await interaction.response.send_message(embed=embed, ephemeral=True)
    
    # ==================== Admin Commands ====================
    
    @commands.slash_command(name="rolesetup", description="Create a role panel (admin)")
    @commands.default_member_permissions(manage_roles=True)
    async def rolesetup(self, interaction:
        disnake.ApplicationCommandInteraction):
        """Open the role panel setup wizard."""
        view = RoleSetupView(self)
        embed = disnake.Embed(
            title="🎭 Role Panel Setup",
            description="Choose the type of role panel you want to create:",
            color=disnake.Color.blurple()
        )
        embed.add_field(
            name="📋 Dropdown Menu",
            value="Users select multiple roles from a dropdown",
            inline=False
        )
        embed.add_field(
            name="🔘 Button Panel",
            value="Users click buttons to toggle individual roles",
            inline=False
        )
        embed.add_field(
            name="😀 Reaction Roles",
            value="Users react with emojis to get or remove roles",
            inline=False
        )
        
        await interaction.response.send_message(embed=embed, view=view, ephemeral=True)
    
    @commands.slash_command(name="autorole", description="Manage auto-roles (roles given on join)")
    @commands.default_member_permissions(manage_roles=True)
    async def autorole(self, interaction:
        disnake.ApplicationCommandInteraction):
        """Manage auto-role settings."""
        cfg = self.get_guild_config(interaction.guild.id)
        auto_roles = cfg.get("auto_roles", [])
        
        embed = disnake.Embed(
            title="⚙️ Auto-Role Settings",
            description="Auto-roles are given to members when they join the server.",
            color=disnake.Color.blurple()
        )
        
        if auto_roles:
            role_mentions = []
            for rid in auto_roles:
                role = interaction.guild.get_role(rid)
                if role:
                    role_mentions.append(role.mention)
            embed.add_field(
                name="Current Auto-Roles",
                value=" ".join(role_mentions) if role_mentions else "None",
                inline=False
            )
        else:
            embed.add_field(
                name="Current Auto-Roles",
                value="No auto-roles configured",
                inline=False
            )
        
        view = AutoRoleView(self, interaction.guild.id)
        await interaction.response.send_message(embed=embed, view=view, ephemeral=True)
    
    @commands.slash_command(name="listrolepanels", description="List all role panels")
    @commands.default_member_permissions(manage_roles=True)
    async def listrolepanels(self, interaction:
        disnake.ApplicationCommandInteraction):
        """List all configured role panels."""
        cfg = self.get_guild_config(interaction.guild.id)
        panels = cfg.get("panels", {})
        
        if not panels:
            await interaction.response.send_message(
                "❌ No role panels configured. Use `/rolesetup` to create one!",
                ephemeral=True
            )
            return
        
        embed = disnake.Embed(
            title="📋 Role Panels",
            color=disnake.Color.blurple()
        )
        
        for panel_id, panel_data in panels.items():
            role_count = len(panel_data.get("roles", []))
            embed.add_field(
                name=f"{panel_data.get('title', 'Unnamed')} ({panel_data.get('type', 'unknown')})",
                value=f"Roles: {role_count}\nMessage: {panel_data.get('message_id', 'N/A')}",
                inline=False
            )
        
        await interaction.response.send_message(embed=embed, ephemeral=True)
    
    @commands.slash_command(name="deletepanel", description="Delete a role panel")
    @commands.default_member_permissions(manage_roles=True)
    async def deletepanel(self, interaction:
        disnake.ApplicationCommandInteraction, panel_id: str):
        """Delete a role panel."""
        cfg = self.get_guild_config(interaction.guild.id)
        
        if panel_id not in cfg.get("panels", {}):
            await interaction.response.send_message(
                "❌ Panel not found. Use `/listrolepanels` to see available panels.",
                ephemeral=True
            )
            return
        
        del cfg["panels"][panel_id]
        save_config(self.config)
        
        await interaction.response.send_message(
            f"✅ Panel `{panel_id}` deleted!",
            ephemeral=True
        )
    
    # ==================== Interaction Handlers ====================
    
    @commands.Cog.listener()
    async def on_member_join(self, member:
        disnake.Member):
        """Give auto-roles to new members."""
        if member.bot:
            return
        
        cfg = self.get_guild_config(member.guild.id)
        auto_role_ids = cfg.get("auto_roles", [])
        
        if not auto_role_ids:
            return
        
        roles_to_add = [member.guild.get_role(rid) for rid in auto_role_ids 
                       if member.guild.get_role(rid)]
        
        if roles_to_add:
            try:
                await member.add_roles(*roles_to_add, reason="Auto-role on join")
            except disnake.Forbidden:
                pass  # Silently fail if no permission

    @commands.Cog.listener()
    async def on_raw_reaction_add(self, payload:
        disnake.RawReactionActionEvent):
        """Assign a reaction role when a user reacts."""
        if payload.guild_id is None or payload.user_id == self.bot.user.id:
            return

        guild = self.bot.get_guild(payload.guild_id)
        if guild is None:
            return

        member = payload.member or guild.get_member(payload.user_id)
        if member is None or member.bot:
            return

        role = self._get_reaction_role(guild.id, payload.message_id, str(payload.emoji))
        if role is None or role in member.roles:
            return

        try:
            await member.add_roles(role, reason="Reaction role add")
        except disnake.Forbidden:
            return

    @commands.Cog.listener()
    async def on_raw_reaction_remove(self, payload:
        disnake.RawReactionActionEvent):
        """Remove a reaction role when a user removes their reaction."""
        if payload.guild_id is None or payload.user_id == self.bot.user.id:
            return

        guild = self.bot.get_guild(payload.guild_id)
        if guild is None:
            return

        member = guild.get_member(payload.user_id)
        if member is None or member.bot:
            return

        role = self._get_reaction_role(guild.id, payload.message_id, str(payload.emoji))
        if role is None or role not in member.roles:
            return

        try:
            await member.remove_roles(role, reason="Reaction role remove")
        except disnake.Forbidden:
            return
    
    # ==================== Setup Helper Methods ====================
    
    async def create_dropdown_panel(
        self, 
        channel: disnake.TextChannel,
        title: str, 
        description: str, 
        roles: List[disnake.Role]
    ):
        """Create a dropdown role panel."""
        guild = channel.guild
        
        # Create panel ID
        import time
        panel_id = f"{guild.id}_{int(time.time())}"
        
        # Prepare role data
        role_data = [{"id": r.id, "name": r.name} for r in roles]
        
        # Create embed
        embed = disnake.Embed(
            title=title,
            description=description,
            color=disnake.Color.blurple()
        )
        embed.set_footer(text="📋 Select roles from the dropdown below!")
        
        # Create view
        view = RoleDropdownView(panel_id, role_data)
        
        # Send message to the channel
        try:
            msg = await channel.send(embed=embed, view=view)
        except disnake.Forbidden:
            raise RuntimeError("I don't have permission to send messages in that channel.")
        
        # Save config
        cfg = self.get_guild_config(guild.id)
        cfg["panels"][panel_id] = {
            "type": "dropdown",
            "title": title,
            "description": description,
            "roles": role_data,
            "message_id": str(msg.id),
            "channel_id": str(channel.id)
        }
        save_config(self.config)
        return panel_id
    
    async def create_button_panel(
        self, 
        channel: disnake.TextChannel,
        title: str, 
        description: str, 
        roles: List[disnake.Role]
    ):
        """Create a button role panel."""
        guild = channel.guild
        
        # Create panel ID
        import time
        panel_id = f"{guild.id}_{int(time.time())}"
        
        # Prepare role data
        role_data = [{"id": r.id, "name": r.name} for r in roles]
        
        # Create embed
        embed = disnake.Embed(
            title=title,
            description=description,
            color=disnake.Color.blurple()
        )
        embed.set_footer(text="🔘 Click buttons below to toggle roles!")
        
        # Create view
        view = RoleButtonView(panel_id, role_data)
        
        # Send message to the channel
        try:
            msg = await channel.send(embed=embed, view=view)
        except disnake.Forbidden:
            raise RuntimeError("I don't have permission to send messages in that channel.")
        
        # Save config
        cfg = self.get_guild_config(guild.id)
        cfg["panels"][panel_id] = {
            "type": "buttons",
            "title": title,
            "description": description,
            "roles": role_data,
            "message_id": str(msg.id),
            "channel_id": str(channel.id)
        }
        save_config(self.config)
        return panel_id

    async def create_reaction_panel(
        self,
        channel: disnake.TextChannel,
        title: str,
        description: str,
        role_entries: List[dict],
        interaction: disnake.ApplicationCommandInteraction,
    ):
        """Create a reaction role panel with admin-selected emojis."""
        guild = channel.guild

        if len(role_entries) > MAX_REACTION_ROLES:
            await interaction.followup.send(
                f"❌ Reaction roles support up to {MAX_REACTION_ROLES} roles per panel.",
                ephemeral=True,
            )
            return

        import time
        panel_id = f"{guild.id}_{int(time.time())}"

        lines = []
        valid_role_entries = []
        for role_entry in role_entries:
            role = guild.get_role(role_entry["id"])
            if role is None:
                continue
            valid_role_entries.append(role_entry)
            lines.append(f"{role_entry['emoji']} {role.mention}")

        if not lines:
            await interaction.followup.send(
                "❌ None of the selected roles were available when creating the reaction panel.",
                ephemeral=True,
            )
            return

        embed = disnake.Embed(
            title=title,
            description=f"{description}\n\n" + "\n".join(lines),
            color=disnake.Color.blurple(),
        )
        embed.set_footer(text="😀 React to add the role. Remove your reaction to remove it.")

        try:
            msg = await channel.send(embed=embed)
        except disnake.Forbidden:
            await interaction.followup.send(
                "❌ I don't have permission to send messages in that channel!",
                ephemeral=True,
            )
            return

        for role_entry in valid_role_entries:
            try:
                await msg.add_reaction(role_entry["emoji"])
            except disnake.HTTPException:
                await interaction.followup.send(
                    f"❌ I couldn't add the reaction {role_entry['emoji']} to the message.",
                    ephemeral=True,
                )
                return

        cfg = self.get_guild_config(guild.id)
        cfg["panels"][panel_id] = {
            "type": "reaction",
            "title": title,
            "description": description,
            "roles": valid_role_entries,
            "message_id": str(msg.id),
            "channel_id": str(channel.id),
        }
        save_config(self.config)

        await interaction.followup.send(
            f"✅ Reaction panel created! ({len(valid_role_entries)} roles)\nPanel ID: `{panel_id}`",
            ephemeral=True,
        )

    def _get_reaction_role(self, guild_id: int, message_id: int, emoji: str):
        """Resolve a reaction role from stored panel config."""
        cfg = self.get_guild_config(guild_id)
        message_id_str = str(message_id)

        for panel_data in cfg.get("panels", {}).values():
            if panel_data.get("type") != "reaction":
                continue
            if panel_data.get("message_id") != message_id_str:
                continue

            for role_data in panel_data.get("roles", []):
                if role_data.get("emoji") != emoji:
                    continue
                guild = self.bot.get_guild(guild_id)
                if guild is None:
                    return None
                return guild.get_role(role_data["id"])

        return None


def setup(bot):
    """Setup function for loading the cog."""
    bot.add_cog(SelfRoles(bot))
