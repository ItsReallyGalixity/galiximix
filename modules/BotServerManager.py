# BotServerManager.py
"""
Bot Server Manager – Modern UI-based management of bot presence & blacklists.
All actions are accessible through the `/botserver` command panel.
"""

import disnake
import json
import os
from datetime import datetime
from typing import Optional, List
from disnake.ext import commands
from disnake import app_commands, ui
from utils.disnake_modal import DiscordStyleModal

# --------------------------------------------------------------------------- #
#  Configuration                                                              #
# --------------------------------------------------------------------------- #
DEV_TEAM_IDS = {
    397564843051188226,
    1482252830407528502,
    1511833091717464176,
}

BLACKLIST_FILE = "Servers/blacklist.json"


# --------------------------------------------------------------------------- #
#  Permission Checks                                                          #
# --------------------------------------------------------------------------- #
def is_developer(user_id: int) -> bool:
    """Check if user is in the dev team."""
    return user_id in DEV_TEAM_IDS


async def check_dev_interaction(interaction:
    disnake.Interaction) -> bool:
    """Check if interaction user is a developer."""
    if not is_developer(interaction.user.id):
        await interaction.response.send_message(
            "❌ This feature is restricted to the development team.",
            ephemeral=True
        )
        return False
    return True


# --------------------------------------------------------------------------- #
#  JSON Utilities                                                             #
# --------------------------------------------------------------------------- #
def load_json(filepath: str, default=None) -> dict:
    """Load JSON file with error handling."""
    default = {} if default is None else default
    try:
        if os.path.exists(filepath):
            with open(filepath, "r", encoding="utf-8") as f:
                return json.load(f)
    except Exception as e:
        print(f"[BotServerManager] Failed to load {filepath}: {e}")
    return default


def save_json(filepath: str, data: dict) -> bool:
    """Save JSON file with error handling."""
    try:
        os.makedirs(os.path.dirname(filepath), exist_ok=True)
        with open(filepath, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        return True
    except Exception as e:
        print(f"[BotServerManager] Failed to save {filepath}: {e}")
        return False


# --------------------------------------------------------------------------- #
#  Modals - Input Collection                                                  #
# --------------------------------------------------------------------------- #
class ServerIDModal(DiscordStyleModal):
    """Modal for collecting server ID and reason."""
    
    server_id = ui.TextInput(
        label="Server ID",
        placeholder="123456789012345678",
        required=True,
        max_length=20,
        style=disnake.TextInputStyle.short,
    )
    reason = ui.TextInput(
        label="Reason (optional)",
        placeholder="Spam, abuse, violation of terms, etc.",
        required=False,
        max_length=200,
        style=disnake.TextInputStyle.paragraph,
    )

    def __init__(self, cog: "BotServerManager", action: str):
        super().__init__(title=f"{action.title()} Server")
        self.cog = cog
        self.action = action

    async def on_submit(self, interaction:
        disnake.Interaction):
        """Handle modal submission."""
        try:
            # Validate input first
            try:
                guild_id = int(self.server_id.value.strip())
            except ValueError:
                return await interaction.response.send_message(
                    "❌ Invalid server ID! Please provide a valid numeric ID.",
                    ephemeral=True
                )
            
            # Defer after validation
            await interaction.response.defer(ephemeral=True)

            if self.action == "leave":
                await self._handle_leave(interaction, guild_id)
            elif self.action == "blacklist":
                await self._handle_blacklist(interaction, guild_id)
            elif self.action == "unblacklist":
                await self._handle_unblacklist(interaction, guild_id)
        except Exception as e:
            print(f"[BotServerManager] Error in {self.action}: {e}")
            import traceback
            traceback.print_exc()
            try:
                if interaction.response.is_done():
                    await interaction.followup.send(
                        f"❌ An error occurred: {str(e)[:100]}",
                        ephemeral=True
                    )
                else:
                    await interaction.response.send_message(
                        f"❌ An error occurred: {str(e)[:100]}",
                        ephemeral=True
                    )
            except Exception as e2:
                print(f"[BotServerManager] Failed to send error message: {e2}")

    async def _handle_leave(self, interaction:
        disnake.Interaction, guild_id: int):
        """Handle leaving a server."""
        guild = self.cog.bot.get_guild(guild_id)
        if not guild:
            return await interaction.followup.send(
                f"❌ Bot is not in server `{guild_id}`!",
                ephemeral=True
            )

        guild_name = guild.name
        await guild.leave()
        
        embed = disnake.Embed(
            title="✅ Left Server",
            description=f"Successfully left **{guild_name}**",
            color=disnake.Color.green(),
            timestamp=datetime.utcnow()
        )
        embed.add_field(name="Server ID", value=f"`{guild_id}`")
        await interaction.followup.send(embed=embed, ephemeral=True)

    async def _handle_blacklist(self, interaction:
        disnake.Interaction, guild_id: int):
        """Handle blacklisting a server."""
        if self.cog.is_server_blacklisted(guild_id):
            return await interaction.followup.send(
                f"⚠️ Server `{guild_id}` is already blacklisted!",
                ephemeral=True
            )

        guild = self.cog.bot.get_guild(guild_id)
        guild_name = guild.name if guild else "Unknown Server"
        reason = self.reason.value.strip() or "Not specified"

        # Add to blacklist
        self.cog.blacklist_data["servers"].append(str(guild_id))
        self.cog.blacklist_data["server_details"][str(guild_id)] = {
            "name": guild_name,
            "reason": reason,
            "date": datetime.utcnow().isoformat(),
            "blacklisted_by": interaction.user.id,
        }
        self.cog.save_blacklist()

        # Leave if currently in server
        if guild:
            try:
                if guild.owner:
                    await guild.owner.send(
                        f"❌ **Server Blacklisted**\n"
                        f"Your server **{guild_name}** has been blacklisted.\n"
                        f"**Reason:** {reason}"
                    )
            except:
                pass
            await guild.leave()

        embed = disnake.Embed(
            title="✅ Server Blacklisted",
            description=f"**{guild_name}** has been blacklisted" + (" and left" if guild else ""),
            color=disnake.Color.red(),
            timestamp=datetime.utcnow()
        )
        embed.add_field(name="Server ID", value=f"`{guild_id}`", inline=True)
        embed.add_field(name="Reason", value=reason, inline=False)
        await interaction.followup.send(embed=embed, ephemeral=True)

    async def _handle_unblacklist(self, interaction:
        disnake.Interaction, guild_id: int):
        """Handle removing a server from blacklist."""
        if not self.cog.is_server_blacklisted(guild_id):
            return await interaction.followup.send(
                f"⚠️ Server `{guild_id}` is not blacklisted!",
                ephemeral=True
            )

        self.cog.blacklist_data["servers"].remove(str(guild_id))
        info = self.cog.blacklist_data["server_details"].pop(str(guild_id), {})
        self.cog.save_blacklist()

        guild_name = info.get("name", "Unknown Server")
        
        embed = disnake.Embed(
            title="✅ Server Unblacklisted",
            description=f"**{guild_name}** has been removed from the blacklist",
            color=disnake.Color.green(),
            timestamp=datetime.utcnow()
        )
        embed.add_field(name="Server ID", value=f"`{guild_id}`")
        await interaction.followup.send(embed=embed, ephemeral=True)


class UserIDModal(DiscordStyleModal):
    """Modal for collecting user ID and reason."""
    
    user_id = ui.TextInput(
        label="User ID",
        placeholder="123456789012345678",
        required=True,
        max_length=20,
        style=disnake.TextInputStyle.short,
    )
    reason = ui.TextInput(
        label="Reason (optional)",
        placeholder="Harassment, spam, abuse, etc.",
        required=False,
        max_length=200,
        style=disnake.TextInputStyle.paragraph,
    )

    def __init__(self, cog: "BotServerManager", action: str):
        super().__init__(title=f"{action.title()} User")
        self.cog = cog
        self.action = action

    async def on_submit(self, interaction:
        disnake.Interaction):
        """Handle modal submission."""
        try:
            # Validate input first
            try:
                uid = int(self.user_id.value.strip())
            except ValueError:
                return await interaction.response.send_message(
                    "❌ Invalid user ID! Please provide a valid numeric ID.",
                    ephemeral=True
                )
            
            # Defer after validation
            await interaction.response.defer(ephemeral=True)

            if self.action == "blacklist":
                await self._handle_blacklist(interaction, uid)
            elif self.action == "unblacklist":
                await self._handle_unblacklist(interaction, uid)
        except Exception as e:
            print(f"[BotServerManager] Error in {self.action}: {e}")
            import traceback
            traceback.print_exc()
            try:
                if interaction.response.is_done():
                    await interaction.followup.send(
                        f"❌ An error occurred: {str(e)[:100]}",
                        ephemeral=True
                    )
                else:
                    await interaction.response.send_message(
                        f"❌ An error occurred: {str(e)[:100]}",
                        ephemeral=True
                    )
            except Exception as e2:
                print(f"[BotServerManager] Failed to send error message: {e2}")

    async def _handle_blacklist(self, interaction:
        disnake.Interaction, uid: int):
        """Handle blacklisting a user."""
        if self.cog.is_user_blacklisted(uid):
            return await interaction.followup.send(
                f"⚠️ User `{uid}` is already blacklisted!",
                ephemeral=True
            )

        # Try to fetch user info
        try:
            user = await self.cog.bot.fetch_user(uid)
            user_name = str(user)
        except Exception:
            user_name = "Unknown User"
            user = None

        reason = self.reason.value.strip() or "Not specified"

        # Add to blacklist
        self.cog.blacklist_data["users"].append(str(uid))
        self.cog.blacklist_data["user_details"][str(uid)] = {
            "name": user_name,
            "reason": reason,
            "date": datetime.utcnow().isoformat(),
            "blacklisted_by": interaction.user.id,
        }
        self.cog.save_blacklist()

        # Leave servers owned by this user
        left_servers = []
        for guild in self.cog.bot.guilds:
            if guild.owner_id == uid:
                try:
                    if user:
                        await user.send(
                            f"❌ **User Blacklisted**\n"
                            f"You have been blacklisted from using this bot.\n"
                            f"**Reason:** {reason}\n"
                            f"The bot will leave all servers you own."
                        )
                except:
                    pass
                await guild.leave()
                left_servers.append(guild.name)

        embed = disnake.Embed(
            title="✅ User Blacklisted",
            description=f"**{user_name}** has been blacklisted",
            color=disnake.Color.red(),
            timestamp=datetime.utcnow()
        )
        embed.add_field(name="User ID", value=f"`{uid}`", inline=True)
        embed.add_field(name="Reason", value=reason, inline=False)
        
        if left_servers:
            embed.add_field(
                name=f"Left {len(left_servers)} Server(s)",
                value="\n".join([f"• {name}" for name in left_servers[:5]]) + 
                      (f"\n...and {len(left_servers) - 5} more" if len(left_servers) > 5 else ""),
                inline=False
            )
        
        await interaction.followup.send(embed=embed, ephemeral=True)

    async def _handle_unblacklist(self, interaction:
        disnake.Interaction, uid: int):
        """Handle removing a user from blacklist."""
        if not self.cog.is_user_blacklisted(uid):
            return await interaction.followup.send(
                f"⚠️ User `{uid}` is not blacklisted!",
                ephemeral=True
            )

        self.cog.blacklist_data["users"].remove(str(uid))
        info = self.cog.blacklist_data["user_details"].pop(str(uid), {})
        self.cog.save_blacklist()

        user_name = info.get("name", "Unknown User")
        
        embed = disnake.Embed(
            title="✅ User Unblacklisted",
            description=f"**{user_name}** has been removed from the blacklist",
            color=disnake.Color.green(),
            timestamp=datetime.utcnow()
        )
        embed.add_field(name="User ID", value=f"`{uid}`")
        await interaction.followup.send(embed=embed, ephemeral=True)


# --------------------------------------------------------------------------- #
#  Server List Paginator                                                      #
# --------------------------------------------------------------------------- #
class ServerListPaginator(ui.View):
    """Modern paginated view for displaying all servers the bot is in."""

    def __init__(self, cog: "BotServerManager", guilds: List[disnake.Guild]):
        super().__init__(timeout=300)
        self.cog = cog
        self.guilds = guilds
        self.current_page = 0
        self.per_page = 5
        self.total_pages = max(1, (len(guilds) + self.per_page - 1) // self.per_page)
        self.update_buttons()

    async def interaction_check(self, interaction:
        disnake.Interaction) -> bool:
        """Only developers can interact."""
        return await check_dev_interaction(interaction)

    def update_buttons(self):
        """Update button states based on current page."""
        self.first_page.disabled = self.current_page == 0
        self.prev_page.disabled = self.current_page == 0
        self.next_page.disabled = self.current_page >= self.total_pages - 1
        self.last_page.disabled = self.current_page >= self.total_pages - 1

    def create_embed(self) -> disnake.Embed:
        """Create embed for current page."""
        if not self.guilds:
            embed = disnake.Embed(
                title="🌐 Server List",
                description="Bot is not in any servers.",
                color=disnake.Color.blurple(),
                timestamp=datetime.utcnow()
            )
            return embed

        start = self.current_page * self.per_page
        end = min(start + self.per_page, len(self.guilds))
        page_guilds = self.guilds[start:end]

        # Calculate stats
        total_members = sum(g.member_count for g in self.guilds)
        blacklisted_count = sum(1 for g in self.guilds if self.cog.is_server_blacklisted(g.id))

        embed = disnake.Embed(
            title="🌐 Server List",
            description=(
                f"**Total Servers:** {len(self.guilds):,}\n"
                f"**Total Members:** {total_members:,}\n"
                f"**Blacklisted:** {blacklisted_count}"
            ),
            color=disnake.Color.blurple(),
            timestamp=datetime.utcnow()
        )

        for g in page_guilds:
            bl_icon = "🚫 " if self.cog.is_server_blacklisted(g.id) else "✅ "
            owner_name = str(g.owner) if g.owner else "Unknown"
            
            value_parts = [
                f"**ID:** `{g.id}`",
                f"**Owner:** {owner_name}",
                f"**Members:** {g.member_count:,}",
                f"**Created:** <t:{int(g.created_at.timestamp())}:R>",
            ]
            
            embed.add_field(
                name=f"{bl_icon}{g.name}",
                value="\n".join(value_parts),
                inline=False,
            )
        
        embed.set_footer(text=f"Page {self.current_page + 1} of {self.total_pages}")
        return embed

    @ui.button(label="⏮️ First", style=disnake.ButtonStyle.secondary, row=0)
    async def first_page(self, button: ui.Button, interaction: disnake.Interaction):
        """Jump to first page."""
        self.current_page = 0
        self.update_buttons()
        await interaction.response.edit_message(embed=self.create_embed(), view=self)

    @ui.button(label="◀️ Previous", style=disnake.ButtonStyle.primary, row=0)
    async def prev_page(self, button: ui.Button, interaction: disnake.Interaction):
        """Go to previous page."""
        self.current_page = max(0, self.current_page - 1)
        self.update_buttons()
        await interaction.response.edit_message(embed=self.create_embed(), view=self)

    @ui.button(label="Next ▶️", style=disnake.ButtonStyle.primary, row=0)
    async def next_page(self, button: ui.Button, interaction: disnake.Interaction):
        """Go to next page."""
        self.current_page = min(self.total_pages - 1, self.current_page + 1)
        self.update_buttons()
        await interaction.response.edit_message(embed=self.create_embed(), view=self)

    @ui.button(label="Last ⏭️", style=disnake.ButtonStyle.secondary, row=0)
    async def last_page(self, button: ui.Button, interaction: disnake.Interaction):
        """Jump to last page."""
        self.current_page = self.total_pages - 1
        self.update_buttons()
        await interaction.response.edit_message(embed=self.create_embed(), view=self)


# --------------------------------------------------------------------------- #
#  Root UI panel – the view the `/botserver` command spawns                #
# --------------------------------------------------------------------------- #
class BotServerPanel(disnake.ui.View):
    """Main management panel with buttons for each sub‑feature."""

    def __init__(self, cog, user):
        super().__init__(timeout=300)
        self.cog = cog
        self.user = user

    async def interaction_check(self, interaction:
        disnake.Interaction) -> bool:
        """Only developers may press any of the buttons."""
        if interaction.user.id not in DEV_TEAM_IDS:
            await interaction.response.send_message(
                "❌ You are not a developer.", 
                ephemeral=True
            )
            return False
        return True

    def create_embed(self):
        embed = disnake.Embed(
            title="🛠️ Bot Server Management",
            description="Use the buttons below to manage the bot's presence and blacklists.",
            colour=disnake.Color.blurple(),
        )
        embed.set_footer(
            text=f"Requested by {self.user}",
            icon_url=self.user.display_avatar.url,
        )
        return embed

    # ------------------- List servers ------------------- #
    @disnake.ui.button(label="📋 List Servers", style=disnake.ButtonStyle.primary, row=0)
    async def list_servers(self, button: ui.Button, interaction: disnake.Interaction):
        """Display paginated list of all servers."""
        try:
            guilds = sorted(self.cog.bot.guilds, key=lambda g: g.member_count, reverse=True)
            if not guilds:
                return await interaction.response.send_message(
                    "❌ Bot is not in any servers!", 
                    ephemeral=True
                )

            view = ServerListPaginator(self.cog, guilds)
            await interaction.response.send_message(
                embed=view.create_embed(),
                view=view,
                ephemeral=True,
            )
        except Exception as e:
            print(f"[BotServerManager] Error in list_servers: {e}")
            import traceback
            traceback.print_exc()
            await interaction.response.send_message(
                f"❌ Error: {str(e)[:100]}",
                ephemeral=True
            )

    # ------------------- Server actions ------------------- #
    @ui.button(label="🚺 Leave Server", style=disnake.ButtonStyle.secondary, row=0)
    async def leave_server(self, button: ui.Button, interaction: disnake.Interaction):
        """Leave a specific server."""
        try:
            await interaction.response.send_modal(ServerIDModal(self.cog, "leave"))
        except Exception as e:
            print(f"[BotServerManager] Error opening leave modal: {e}")
            import traceback
            traceback.print_exc()
            await interaction.response.send_message(
                f"❌ Error: {str(e)[:100]}",
                ephemeral=True
            )

    @ui.button(label="🚫 Blacklist Server", style=disnake.ButtonStyle.danger, row=1)
    async def blacklist_server(self, button: ui.Button, interaction: disnake.Interaction):
        """Blacklist a server and leave it."""
        try:
            await interaction.response.send_modal(ServerIDModal(self.cog, "blacklist"))
        except Exception as e:
            print(f"[BotServerManager] Error opening blacklist modal: {e}")
            import traceback
            traceback.print_exc()
            await interaction.response.send_message(
                f"❌ Error: {str(e)[:100]}",
                ephemeral=True
            )

    @ui.button(label="✅ Unblacklist Server", style=disnake.ButtonStyle.success, row=1)
    async def unblacklist_server(self, button: ui.Button, interaction: disnake.Interaction):
        """Remove a server from blacklist."""
        try:
            await interaction.response.send_modal(ServerIDModal(self.cog, "unblacklist"))
        except Exception as e:
            print(f"[BotServerManager] Error opening unblacklist modal: {e}")
            import traceback
            traceback.print_exc()
            await interaction.response.send_message(
                f"❌ Error: {str(e)[:100]}",
                ephemeral=True
            )

    # ------------------- User actions ------------------- #
    @ui.button(label="👤 Blacklist User", style=disnake.ButtonStyle.danger, row=1)
    async def blacklist_user(self, button: ui.Button, interaction: disnake.Interaction):
        """Blacklist a user (leaves all their servers)."""
        try:
            await interaction.response.send_modal(UserIDModal(self.cog, "blacklist"))
        except Exception as e:
            print(f"[BotServerManager] Error opening user blacklist modal: {e}")
            import traceback
            traceback.print_exc()
            await interaction.response.send_message(
                f"❌ Error: {str(e)[:100]}",
                ephemeral=True
            )

    @ui.button(label="👥 Unblacklist User", style=disnake.ButtonStyle.success, row=2)
    async def unblacklist_user(self, button: ui.Button, interaction: disnake.Interaction):
        """Remove a user from blacklist."""
        try:
            await interaction.response.send_modal(UserIDModal(self.cog, "unblacklist"))
        except Exception as e:
            print(f"[BotServerManager] Error opening user unblacklist modal: {e}")
            import traceback
            traceback.print_exc()
            await interaction.response.send_message(
                f"❌ Error: {str(e)[:100]}",
                ephemeral=True
            )

    # ------------------- View blacklist ------------------- #
    @ui.button(label="📜 View Blacklist", style=disnake.ButtonStyle.primary, row=2)
    async def view_blacklist(self, button: ui.Button, interaction: disnake.Interaction):
        """View all blacklisted servers and users."""
        try:
            data = self.cog.blacklist_data
            embed = disnake.Embed(
                title="📜 Blacklist Overview",
                description="Current blacklisted servers and users with reasons.",
                color=disnake.Color.red(),
                timestamp=datetime.utcnow()
            )

            # Servers
            servers = data.get("servers", [])
            if servers:
                lines = []
                for sid in servers[:8]:  # Show up to 8 servers
                    info = data["server_details"].get(sid, {})
                    name = info.get("name", "Unknown")
                    reason = info.get("reason", "Not specified")
                    date = info.get("date", "")
                    
                    # Format date if available
                    date_str = ""
                    if date:
                        try:
                            dt = datetime.fromisoformat(date)
                            date_str = f" (<t:{int(dt.timestamp())}:R>)"
                        except:
                            pass
                    
                    lines.append(f"**{name}**{date_str}\n`{sid}` • {reason}")
                
                if len(servers) > 8:
                    lines.append(f"*...and {len(servers) - 8} more*")
                
                embed.add_field(
                    name=f"🌐 Blacklisted Servers ({len(servers)})",
                    value="\n\n".join(lines),
                    inline=False,
                )
            else:
                embed.add_field(name="🌐 Blacklisted Servers", value="*None*", inline=False)

            # Users
            users = data.get("users", [])
            if users:
                lines = []
                for uid in users[:8]:  # Show up to 8 users
                    info = data["user_details"].get(uid, {})
                    name = info.get("name", "Unknown")
                    reason = info.get("reason", "Not specified")
                    date = info.get("date", "")
                    
                    # Format date if available
                    date_str = ""
                    if date:
                        try:
                            dt = datetime.fromisoformat(date)
                            date_str = f" (<t:{int(dt.timestamp())}:R>)"
                        except:
                            pass
                    
                    lines.append(f"**{name}**{date_str}\n`{uid}` • {reason}")
                
                if len(users) > 8:
                    lines.append(f"*...and {len(users) - 8} more*")
                
                embed.add_field(
                    name=f"👤 Blacklisted Users ({len(users)})",
                    value="\n\n".join(lines),
                    inline=False,
                )
            else:
                embed.add_field(name="👤 Blacklisted Users", value="*None*", inline=False)

            await interaction.response.send_message(embed=embed, ephemeral=True)
        except Exception as e:
            print(f"[BotServerManager] Error in view_blacklist: {e}")
            import traceback
            traceback.print_exc()
            try:
                await interaction.response.send_message(
                    f"❌ Error loading blacklist: {str(e)[:100]}",
                    ephemeral=True
                )
            except:
                pass

    async def on_timeout(self):
        """Disable all buttons after the view expires."""
        for item in self.children:
            item.disabled = True


# --------------------------------------------------------------------------- #
#  Cog – core logic (load/save blacklist, helper shortcuts)                  #
# --------------------------------------------------------------------------- #
class BotServerManager(commands.Cog):
    """Manage bot server presence and blacklists – accessed via the UI."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.blacklist_data = load_json(BLACKLIST_FILE, {
            "servers": [],
            "users": [],
            "server_details": {},
            "user_details": {},
        })

    # ------------------------------------------------------------------- #
    #  Persistence helpers                                               #
    # ------------------------------------------------------------------- #
    def save_blacklist(self):
        save_json(BLACKLIST_FILE, self.blacklist_data)

    def is_server_blacklisted(self, guild_id: int) -> bool:
        return str(guild_id) in self.blacklist_data.get("servers", [])

    def is_user_blacklisted(self, user_id: int) -> bool:
        return str(user_id) in self.blacklist_data.get("users", [])

    # ------------------------------------------------------------------- #
    #  Auto‑leave blacklisted servers / owners                           #
    # ------------------------------------------------------------------- #
    @commands.Cog.listener()
    async def on_guild_join(self, guild:
        disnake.Guild):
        if self.is_server_blacklisted(guild.id):
            try:
                if guild.owner:
                    await guild.owner.send(
                        f"❌ **Server Blacklisted**\nYour server **{guild.name}** is blacklisted.\n"
                        f"Reason: {self.blacklist_data['server_details'].get(str(guild.id), {}).get('reason', 'Not specified')}"
                    )
                await guild.leave()
                print(f"[BotServerManager] Left blacklisted server {guild.id}")
            except Exception as e:
                print(f"[BotServerManager] Failed to leave blacklisted server: {e}")
            return

        if guild.owner and self.is_user_blacklisted(guild.owner.id):
            try:
                await guild.owner.send(
                    f"❌ **User Blacklisted**\nYou are blacklisted from adding this bot.\n"
                    f"Reason: {self.blacklist_data['user_details'].get(str(guild.owner.id), {}).get('reason', 'Not specified')}"
                )
                await guild.leave()
                print(f"[BotServerManager] Left server owned by blacklisted user {guild.owner.id}")
            except Exception as e:
                print(f"[BotServerManager] Failed to leave server with blacklisted owner: {e}")

    # ------------------------------------------------------------------- #
    #  Command - Main Management Panel                                    #
    # ------------------------------------------------------------------- #
    @commands.slash_command(
        name="botserver",
        description="Open the bot server management panel (admin/dev only)",
    )
    async def botserver(self, ctx):
        try:
            if not is_developer(ctx.author.id):
                return await ctx.send(
                    "❌ This command is restricted to the development team.",
                    ephemeral=True
                )
            view = BotServerPanel(self, ctx.author)
            embed = view.create_embed()
            await ctx.send(embed=embed, view=view, ephemeral=True)
        except Exception as e:
            print(f"[BotServerManager] Error in botserver command: {e}")
            import traceback
            traceback.print_exc()
            await ctx.send(
                f"❌ Error loading panel: {str(e)[:100]}",
                ephemeral=True
            )


# --------------------------------------------------------------------------- #
#  Setup Function                                                             #
# --------------------------------------------------------------------------- #
def setup(bot: commands.Bot):
    """Load the BotServerManager cog."""
    cog = BotServerManager(bot)
    bot.add_cog(cog)
    print("[OK] BotServerManager cog loaded - Modern UI ready")
