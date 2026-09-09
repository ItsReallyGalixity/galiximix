
"""
VoiceMaster - Temporary Voice Channel Management System
Recreation of Bleed's VoiceMaster feature

Features:
- Join to Create channel (creates temp VC when joined)
- Interface channel with buttons for VC control
- Customizable default settings (name, bitrate, region, etc.)
- Per-user VC ownership and permissions
- Lock/unlock, rename, limit, claim, transfer ownership
- Auto-delete when empty
"""

import disnake
from utils.disnake_modal import DiscordStyleModal
from utils.permissions import is_bot_owner
from disnake.ext import commands


from disnake import app_commands


from typing import Optional, Dict, Set
import json
import os
import asyncio

# File paths for persistence
VOICEMASTER_CONFIG_FILE = "Servers/voicemaster_config.json"
TEMP_CHANNELS_FILE = "Servers/temp_voice_channels.json"

# Default settings
DEFAULT_VC_NAME = "{user.name}'s channel"
DEFAULT_BITRATE = 64  # kbps
DEFAULT_USER_LIMIT = 0  # 0 = unlimited
DEFAULT_REGION = None  # None = automatic


def load_json(filepath: str, default=None):
    """Load JSON file with error handling."""
    if default is None:
        default = {}
    try:
        if os.path.exists(filepath):
            with open(filepath, 'r') as f:
                return json.load(f)
    except Exception as e:
        print(f"Error loading {filepath}: {e}")
    return default


def save_json(filepath: str, data: dict):
    """Save JSON file with error handling."""
    try:
        os.makedirs(os.path.dirname(filepath), exist_ok=True)
        with open(filepath, 'w') as f:
            json.dump(data, f, indent=2)
    except Exception as e:
        print(f"Error saving {filepath}: {e}")


class VoiceMasterControlView(disnake.ui.View):
    """Persistent view with buttons for voice channel control."""

    def __init__(self):
        super().__init__(timeout=None)

    @disnake.ui.button(label="🔒 Lock", style=disnake.ButtonStyle.gray, custom_id="vm_lock")
    async def lock_button(self, button: disnake.ui.Button, interaction: disnake.Interaction):
        """Lock the voice channel."""
        await interaction.response.defer(ephemeral=True)
        cog = interaction.client.get_cog("VoiceMaster")
        if cog:
            await cog.lock_channel(interaction)

    @disnake.ui.button(label="🔓 Unlock", style=disnake.ButtonStyle.gray, custom_id="vm_unlock")
    async def unlock_button(self, button: disnake.ui.Button, interaction: disnake.Interaction):
        """Unlock the voice channel."""
        await interaction.response.defer(ephemeral=True)
        cog = interaction.client.get_cog("VoiceMaster")
        if cog:
            await cog.unlock_channel(interaction)

    @disnake.ui.button(label="👻 Ghost", style=disnake.ButtonStyle.gray, custom_id="vm_ghost")
    async def ghost_button(self, button: disnake.ui.Button, interaction: disnake.Interaction):
        """Make channel invisible to @everyone."""
        await interaction.response.defer(ephemeral=True)
        cog = interaction.client.get_cog("VoiceMaster")
        if cog:
            await cog.ghost_channel(interaction)

    @disnake.ui.button(label="👁️ Reveal", style=disnake.ButtonStyle.gray, custom_id="vm_reveal")
    async def reveal_button(self, button: disnake.ui.Button, interaction: disnake.Interaction):
        """Make channel visible to @everyone."""
        await interaction.response.defer(ephemeral=True)
        cog = interaction.client.get_cog("VoiceMaster")
        if cog:
            await cog.reveal_channel(interaction)

    @disnake.ui.button(label="✏️ Rename", style=disnake.ButtonStyle.gray, custom_id="vm_rename")
    async def rename_button(self, button: disnake.ui.Button, interaction: disnake.Interaction):
        """Rename the voice channel."""
        await interaction.response.defer(ephemeral=True)
        cog = interaction.client.get_cog("VoiceMaster")
        if cog:
            await cog.prompt_rename_channel(interaction)

    @disnake.ui.button(label="👥 Limit", style=disnake.ButtonStyle.gray, custom_id="vm_limit")
    async def limit_button(self, button: disnake.ui.Button, interaction: disnake.Interaction):
        """Set user limit."""
        await interaction.response.defer(ephemeral=True)
        cog = interaction.client.get_cog("VoiceMaster")
        if cog:
            await cog.prompt_set_limit(interaction)

    @disnake.ui.button(label="🎯 Claim", style=disnake.ButtonStyle.gray, custom_id="vm_claim")
    async def claim_button(self, button: disnake.ui.Button, interaction: disnake.Interaction):
        """Claim ownership of abandoned channel."""
        await interaction.response.defer(ephemeral=True)
        cog = interaction.client.get_cog("VoiceMaster")
        if cog:
            await cog.claim_channel(interaction)

    @disnake.ui.button(label="✅ Permit", style=disnake.ButtonStyle.green, custom_id="vm_permit")
    async def permit_button(self, button: disnake.ui.Button, interaction: disnake.Interaction):
        """Permit a user to join."""
        await interaction.response.defer(ephemeral=True)
        cog = interaction.client.get_cog("VoiceMaster")
        if cog:
            await cog.prompt_permit_user(interaction)

    @disnake.ui.button(label="⛔ Reject", style=disnake.ButtonStyle.red, custom_id="vm_reject")
    async def reject_button(self, button: disnake.ui.Button, interaction: disnake.Interaction):
        """Reject a user from joining."""
        await interaction.response.defer(ephemeral=True)
        cog = interaction.client.get_cog("VoiceMaster")
        if cog:
            await cog.prompt_reject_user(interaction)

    @disnake.ui.button(label="🔄 Transfer", style=disnake.ButtonStyle.blurple, custom_id="vm_transfer")
    async def transfer_button(self, button: disnake.ui.Button, interaction: disnake.Interaction):
        """Transfer ownership."""
        await interaction.response.defer(ephemeral=True)
        cog = interaction.client.get_cog("VoiceMaster")
        if cog:
            await cog.prompt_transfer_ownership(interaction)


class RenameModal(DiscordStyleModal, title="Rename Voice Channel"):
    """Modal for renaming voice channel."""

    name_input = disnake.ui.TextInput(
        label="New Channel Name",
        placeholder="Enter new name...",
        max_length=100,
        required=True
    )

    async def on_submit(self, interaction:
        disnake.Interaction):
        await interaction.response.defer(ephemeral=True)
        cog = interaction.client.get_cog("VoiceMaster")
        if cog:
            await cog.rename_channel(interaction, self.name_input.value)


class LimitModal(DiscordStyleModal, title="Set User Limit"):
    """Modal for setting user limit."""

    limit_input = disnake.ui.TextInput(
        label="User Limit (0 = unlimited)",
        placeholder="Enter number (0-99)...",
        max_length=2,
        required=True
    )

    async def on_submit(self, interaction:
        disnake.Interaction):
        await interaction.response.defer(ephemeral=True)
        cog = interaction.client.get_cog("VoiceMaster")
        if cog:
            try:
                limit = int(self.limit_input.value)
                await cog.set_limit(interaction, limit)
            except ValueError:
                await interaction.followup.send("❌ Invalid number!", ephemeral=True)


class PermitModal(DiscordStyleModal, title="Permit User"):
    """Modal for permitting a user."""

    user_input = disnake.ui.TextInput(
        label="User ID or Mention",
        placeholder="Enter user ID or @mention...",
        required=True
    )

    async def on_submit(self, interaction:
        disnake.Interaction):
        await interaction.response.defer(ephemeral=True)
        cog = interaction.client.get_cog("VoiceMaster")
        if cog:
            # Parse user ID from input
            user_input = self.user_input.value.strip()
            # Remove mention formatting if present
            user_input = user_input.replace('<@', '').replace('>', '').replace('!', '')

            try:
                user_id = int(user_input)
                user = interaction.guild.get_member(user_id)
                if not user:
                    await interaction.followup.send("❌ User not found in this server!", ephemeral=True)
                    return
                await cog.permit_user_action(interaction, user)
            except ValueError:
                await interaction.followup.send("❌ Invalid user ID or mention!", ephemeral=True)


class RejectModal(DiscordStyleModal, title="Reject User"):
    """Modal for rejecting a user."""

    user_input = disnake.ui.TextInput(
        label="User ID or Mention",
        placeholder="Enter user ID or @mention...",
        required=True
    )

    async def on_submit(self, interaction:
        disnake.Interaction):
        await interaction.response.defer(ephemeral=True)
        cog = interaction.client.get_cog("VoiceMaster")
        if cog:
            # Parse user ID from input
            user_input = self.user_input.value.strip()
            # Remove mention formatting if present
            user_input = user_input.replace('<@', '').replace('>', '').replace('!', '')

            try:
                user_id = int(user_input)
                user = interaction.guild.get_member(user_id)
                if not user:
                    await interaction.followup.send("❌ User not found in this server!", ephemeral=True)
                    return
                await cog.reject_user_action(interaction, user)
            except ValueError:
                await interaction.followup.send("❌ Invalid user ID or mention!", ephemeral=True)


class TransferModal(DiscordStyleModal, title="Transfer Ownership"):
    """Modal for transferring ownership."""

    user_input = disnake.ui.TextInput(
        label="User ID or Mention",
        placeholder="Enter user ID or @mention...",
        required=True
    )

    async def on_submit(self, interaction:
        disnake.Interaction):
        await interaction.response.defer(ephemeral=True)
        cog = interaction.client.get_cog("VoiceMaster")
        if cog:
            # Parse user ID from input
            user_input = self.user_input.value.strip()
            # Remove mention formatting if present
            user_input = user_input.replace('<@', '').replace('>', '').replace('!', '')

            try:
                user_id = int(user_input)
                user = interaction.guild.get_member(user_id)
                if not user:
                    await interaction.followup.send("❌ User not found in this server!", ephemeral=True)
                    return
                await cog.transfer_ownership_action(interaction, user)
            except ValueError:
                await interaction.followup.send("❌ Invalid user ID or mention!", ephemeral=True)


class VoiceMaster(commands.Cog):
    """VoiceMaster - Temporary Voice Channel Management."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.config = load_json(VOICEMASTER_CONFIG_FILE, {})
        self.temp_channels = load_json(TEMP_CHANNELS_FILE, {})
        self._startup_reconcile_done = False

    def save_config(self):
        """Save configuration to file."""
        save_json(VOICEMASTER_CONFIG_FILE, self.config)

    def save_temp_channels(self):
        """Save temp channels to file."""
        save_json(TEMP_CHANNELS_FILE, self.temp_channels)

    @commands.Cog.listener()
    async def on_ready(self):
        self.bot.add_view(VoiceMasterControlView())
        await self.reconcile_after_startup()

    def get_guild_config(self, guild_id: int) -> dict:
        """Get guild configuration."""
        gid = str(guild_id)
        if gid not in self.config:
            self.config[gid] = {
                "join_to_create_channel": None,
                "interface_channel": None,
                "category": None,
                "default_name": DEFAULT_VC_NAME,
                "default_bitrate": DEFAULT_BITRATE,
                "default_region": DEFAULT_REGION,
                "default_limit": DEFAULT_USER_LIMIT,
                "role": None,  # Role given to users in temp VCs
                "members_role": 1435081681060102295  # Members role to manage
            }
            self.save_config()
        return self.config[gid]

    def get_join_to_create_ids(self, config: dict) -> Set[int]:
        """Return every configured join-to-create channel for a guild."""
        ids: Set[int] = set()
        primary = config.get("join_to_create_channel")
        if primary:
            try:
                ids.add(int(primary))
            except (TypeError, ValueError):
                pass

        for channel_id in config.get("join_to_create_channels", []) or []:
            try:
                ids.add(int(channel_id))
            except (TypeError, ValueError):
                pass
        return ids

    def get_category_for_join_channel(self, config: dict, join_channel_id: Optional[int] = None):
        """Resolve the category configured for a specific join-to-create channel."""
        if join_channel_id is not None:
            categories = config.get("categories", {}) or {}
            category_id = categories.get(str(join_channel_id))
            if category_id:
                return category_id
        return config.get("category")

    def is_controller_channel(self, channel: Optional[disnake.abc.GuildChannel]) -> bool:
        """Check whether a channel is one of VoiceMaster's configured control channels."""
        if channel is None or not getattr(channel, "guild", None):
            return False

        config = self.get_guild_config(channel.guild.id)
        controller_ids: Set[int] = set()
        primary = config.get("interface_channel")
        if primary:
            try:
                controller_ids.add(int(primary))
            except (TypeError, ValueError):
                pass

        for channel_id in config.get("interface_channels", []) or []:
            try:
                controller_ids.add(int(channel_id))
            except (TypeError, ValueError):
                pass

        if channel.id in controller_ids:
            return True

        return getattr(channel, "name", "").lower() in {"voice-control", "voice-controller"}

    async def reconcile_after_startup(self):
        """Restore VoiceMaster state after a bot restart."""
        if self._startup_reconcile_done:
            return
        self._startup_reconcile_done = True

        await self.bot.wait_until_ready()
        changed = False

        for channel_id_str, data in list(self.temp_channels.items()):
            try:
                channel_id = int(channel_id_str)
                guild_id = int(data.get("guild"))
            except (TypeError, ValueError):
                self.temp_channels.pop(channel_id_str, None)
                changed = True
                continue

            guild = self.bot.get_guild(guild_id)
            channel = guild.get_channel(channel_id) if guild else None
            if not isinstance(channel, disnake.VoiceChannel):
                self.temp_channels.pop(channel_id_str, None)
                changed = True
                continue

            if len(channel.members) == 0:
                self.temp_channels.pop(channel_id_str, None)
                changed = True
                try:
                    await channel.delete(reason="VoiceMaster: Empty temp channel after bot restart")
                except Exception as exc:
                    print(f"VoiceMaster startup cleanup failed for {channel_id}: {exc}")
                continue

            owner_id = data.get("owner")
            owner = guild.get_member(owner_id) if owner_id else None
            if owner not in channel.members:
                owner = next((member for member in channel.members if not member.bot), channel.members[0])
                self.temp_channels[channel_id_str]["owner"] = owner.id
                changed = True

            try:
                await channel.set_permissions(
                    owner,
                    connect=True,
                    speak=True,
                    stream=True,
                    manage_channels=True,
                    move_members=True,
                    reason="VoiceMaster: Restored owner permissions after restart",
                )
            except Exception as exc:
                print(f"VoiceMaster failed to restore owner permissions for {channel_id}: {exc}")

        if changed:
            self.save_temp_channels()

    def is_temp_channel(self, channel_id: int) -> bool:
        """Check if channel is a temp voice channel."""
        return str(channel_id) in self.temp_channels

    def get_channel_owner(self, channel_id: int) -> Optional[int]:
        """Get owner of temp channel."""
        ch_data = self.temp_channels.get(str(channel_id))
        return ch_data.get("owner") if ch_data else None

    def is_owner(self, channel_id: int, user_id: int) -> bool:
        """Check if user is owner of temp channel."""
        return self.get_channel_owner(channel_id) == user_id

    async def check_ownership(self, interaction:
        disnake.Interaction) -> Optional[disnake.VoiceChannel]:
        """Check if user owns a temp VC. Returns the channel if yes."""
        if not interaction.user.voice or not interaction.user.voice.channel:
            await interaction.followup.send("❌ You must be in a voice channel!", ephemeral=True)
            return None

        channel = interaction.user.voice.channel
        if not self.is_temp_channel(channel.id):
            await interaction.followup.send("❌ This is not a temporary voice channel!", ephemeral=True)
            return None

        if not self.is_owner(channel.id, interaction.user.id):
            await interaction.followup.send("❌ You don't own this voice channel!", ephemeral=True)
            return None

        return channel

    async def check_ownership_ctx(self, ctx) -> Optional[disnake.VoiceChannel]:
        """Check if user owns a temp VC (for hybrid commands). Returns the channel if yes."""
        if not ctx.author.voice or not ctx.author.voice.channel:
            await ctx.send("❌ You must be in a voice channel!", ephemeral=True)
            return None

        channel = ctx.author.voice.channel
        if not self.is_temp_channel(channel.id):
            await ctx.send("❌ This is not a temporary voice channel!", ephemeral=True)
            return None

        if not self.is_owner(channel.id, ctx.author.id):
            await ctx.send("❌ You don't own this voice channel!", ephemeral=True)
            return None

        return channel

    async def _try_delete_message(self, message:
        Optional[disnake.Message]):
        if not message:
            return
        try:
            await message.delete()
        except Exception:
            pass

    async def ask_channel_input(
        self,
        interaction: disnake.Interaction,
        prompt: str,
        *,
        timeout: float = 45.0,
    ) -> Optional[str]:
        """Ask for input in channel chat and auto-delete prompt/input messages."""
        channel = await self.check_ownership(interaction)
        if not channel:
            return None

        prompt_message = await interaction.followup.send(
            f"{prompt}\nType `cancel` to cancel. Expires in {int(timeout)} seconds.",
            ephemeral=False,
        )

        def check(message: disnake.Message) -> bool:
            return (
                message.author.id == interaction.user.id
                and message.channel.id == interaction.channel.id
                and not message.author.bot
            )

        try:
            message = await self.bot.wait_for("message", check=check, timeout=timeout)
        except asyncio.TimeoutError:
            await self._try_delete_message(prompt_message)
            return await interaction.followup.send("⏱️ Timed out waiting for your response.", ephemeral=True)

        value = message.content.strip()
        await self._try_delete_message(message)
        await self._try_delete_message(prompt_message)

        if value.lower() == "cancel":
            await interaction.followup.send("Cancelled.", ephemeral=True)
            return None
        return value

    async def resolve_member_from_text(self, guild:
        disnake.Guild, value: str) -> Optional[disnake.Member]:
        user_input = value.strip().replace("<@", "").replace(">", "").replace("!", "")
        try:
            return guild.get_member(int(user_input))
        except ValueError:
            return None

    async def prompt_rename_channel(self, interaction:
        disnake.Interaction):
        value = await self.ask_channel_input(interaction, "Send the new voice channel name in this chat.")
        if value is None:
            return
        if not value or len(value) > 100:
            return await interaction.followup.send("❌ Channel name must be 1-100 characters.", ephemeral=True)
        await self.rename_channel(interaction, value)

    async def prompt_set_limit(self, interaction:
        disnake.Interaction):
        value = await self.ask_channel_input(interaction, "Send the user limit as a number from `0` to `99`.")
        if value is None:
            return
        try:
            limit = int(value)
        except ValueError:
            return await interaction.followup.send("❌ Invalid number.", ephemeral=True)
        await self.set_limit(interaction, limit)

    async def prompt_permit_user(self, interaction:
        disnake.Interaction):
        value = await self.ask_channel_input(interaction, "Mention the user to permit, or send their user ID.")
        if value is None:
            return
        user = await self.resolve_member_from_text(interaction.guild, value)
        if not user:
            return await interaction.followup.send("❌ User not found in this server.", ephemeral=True)
        await self.permit_user_action(interaction, user)

    async def prompt_reject_user(self, interaction:
        disnake.Interaction):
        value = await self.ask_channel_input(interaction, "Mention the user to reject, or send their user ID.")
        if value is None:
            return
        user = await self.resolve_member_from_text(interaction.guild, value)
        if not user:
            return await interaction.followup.send("❌ User not found in this server.", ephemeral=True)
        await self.reject_user_action(interaction, user)

    async def prompt_transfer_ownership(self, interaction:
        disnake.Interaction):
        value = await self.ask_channel_input(interaction, "Mention the user to transfer ownership to, or send their user ID.")
        if value is None:
            return
        user = await self.resolve_member_from_text(interaction.guild, value)
        if not user:
            return await interaction.followup.send("❌ User not found in this server.", ephemeral=True)
        await self.transfer_ownership_action(interaction, user)

    @commands.Cog.listener()
    async def on_message(self, message:
        disnake.Message):
        """Keep VoiceMaster controller channels clean."""
        if message.author.bot or not message.guild:
            return
        if not self.is_controller_channel(message.channel):
            return

        await asyncio.sleep(1)
        await self._try_delete_message(message)

    @commands.Cog.listener()
    async def on_voice_state_update(self, member:
        disnake.Member, before: disnake.VoiceState, after: disnake.VoiceState):
        """Handle voice state updates."""
        guild_id = member.guild.id
        config = self.get_guild_config(guild_id)

        # Prevent duplicate temp channel creation by checking if user is still in join-to-create channel
        join_to_create_ids = self.get_join_to_create_ids(config)
        if after.channel and after.channel.id in join_to_create_ids:
            # Only create if user was not already in a temp channel and not being moved
            if not before.channel or before.channel.id != after.channel.id:
                # Double-check user is still in the join-to-create channel before creating
                await asyncio.sleep(0.5)  # Small delay to allow disnake to update state
                # Re-fetch member to get latest state
                refreshed = member.guild.get_member(member.id)
                if refreshed and refreshed.voice and refreshed.voice.channel and refreshed.voice.channel.id == after.channel.id:
                    await self.create_temp_channel(refreshed, config, after.channel.id)

        # Check if temp channel is now empty
        if before.channel and self.is_temp_channel(before.channel.id):
            if len(before.channel.members) == 0:
                await self.delete_temp_channel(before.channel)

        # Grant/remove role if configured
        role_id = config.get("role")
        if role_id:
            role = member.guild.get_role(role_id)
            if role:
                # User joined a temp VC
                if after.channel and self.is_temp_channel(after.channel.id):
                    try:
                        await member.add_roles(role, reason="Joined temporary voice channel")
                    except:
                        pass
                # User left a temp VC
                if before.channel and self.is_temp_channel(before.channel.id):
                    if not (after.channel and self.is_temp_channel(after.channel.id)):
                        try:
                            await member.remove_roles(role, reason="Left temporary voice channel")
                        except:
                            pass

    async def create_temp_channel(self, member:
        disnake.Member, config: dict, join_channel_id: Optional[int] = None):
        """Create a temporary voice channel for a user."""
        try:
            # Get category
            category = None
            category_id = self.get_category_for_join_channel(config, join_channel_id)
            if category_id:
                category = member.guild.get_channel(category_id)

            # Format channel name
            name = config.get("default_name", DEFAULT_VC_NAME)
            name = name.replace("{user}", member.display_name)
            name = name.replace("{user.name}", member.name)
            name = name.replace("{user.display_name}", member.display_name)

            # Create channel
            channel = await member.guild.create_voice_channel(
                name=name,
                category=category,
                bitrate=config.get("default_bitrate", DEFAULT_BITRATE) * 1000,  # Convert to bps
                user_limit=config.get("default_limit", DEFAULT_USER_LIMIT),
                rtc_region=config.get("default_region"),
                reason=f"VoiceMaster: Temporary channel for {member}"
            )

            # Give owner permissions
            await channel.set_permissions(
                member,
                connect=True,
                speak=True,
                stream=True,
                manage_channels=True,
                move_members=True,
                reason="VoiceMaster: Channel owner permissions"
            )

            # Move user to new channel
            await member.move_to(channel, reason="VoiceMaster: Moved to temporary channel")

            # Save temp channel data
            self.temp_channels[str(channel.id)] = {
                "owner": member.id,
                "guild": member.guild.id,
                "join_to_create_channel": join_channel_id,
                "created_at": disnake.utils.utcnow().isoformat()
            }
            self.save_temp_channels()

        except Exception as e:
            print(f"Error creating temp channel: {e}")

    async def delete_temp_channel(self, channel:
        disnake.VoiceChannel):
        """Delete a temporary voice channel."""
        try:
            # Remove from tracking
            if str(channel.id) in self.temp_channels:
                del self.temp_channels[str(channel.id)]
                self.save_temp_channels()

            # Delete channel
            await channel.delete(reason="VoiceMaster: Temporary channel empty")
        except Exception as e:
            print(f"Error deleting temp channel: {e}")

    # Button callback methods
    async def lock_channel(self, interaction:
        disnake.Interaction):
        """Lock the voice channel (prevent new users from joining, allow current members to stay and use features)."""
        channel = await self.check_ownership(interaction)
        if not channel:
            return

        try:
            config = self.get_guild_config(interaction.guild.id)
            members_role_id = config.get("members_role")

            # Lock for @everyone
            await channel.set_permissions(
                interaction.guild.default_role,
                connect=False,
                reason=f"VoiceMaster: Locked by {interaction.user}"
            )

            # Lock for ALL roles in the server (to override role permissions)
            for role in interaction.guild.roles:
                if role.is_default():  # Skip @everyone (already done)
                    continue
                if role.managed:  # Skip bot roles
                    continue
                try:
                    await channel.set_permissions(
                        role,
                        connect=False,
                        reason=f"VoiceMaster: Locked by {interaction.user}"
                    )
                except:
                    pass  # Skip roles we can't modify

            # Explicitly lock Members role if configured
            if members_role_id:
                members_role = interaction.guild.get_role(members_role_id)
                if members_role:
                    try:
                        await channel.set_permissions(
                            members_role,
                            connect=False,
                            reason=f"VoiceMaster: Locked by {interaction.user}"
                        )
                    except:
                        pass

            # Ensure owner and all current members can still connect and use VC features
            for member in channel.members:
                try:
                    await channel.set_permissions(
                        member,
                        connect=True,
                        speak=True,
                        stream=True,
                        manage_channels=True if member.id == interaction.user.id else None,
                        move_members=True if member.id == interaction.user.id else None,
                        reason=f"VoiceMaster: Allowed current member during lock"
                    )
                except Exception:
                    pass

            await interaction.followup.send("🔒 Channel locked! Only you and current members can stay. New users cannot join until unlocked.", ephemeral=True)
        except Exception as e:
            await interaction.followup.send(f"❌ Error: {e}", ephemeral=True)

    async def unlock_channel(self, interaction:
        disnake.Interaction):
        """Unlock the voice channel."""
        channel = await self.check_ownership(interaction)
        if not channel:
            return

        try:
            config = self.get_guild_config(interaction.guild.id)
            members_role_id = config.get("members_role")

            # Unlock for @everyone
            await channel.set_permissions(
                interaction.guild.default_role,
                connect=None,  # Reset to default
                reason=f"VoiceMaster: Unlocked by {interaction.user}"
            )

            # Remove role overrides (reset to default)
            for role in interaction.guild.roles:
                if role.is_default():  # Skip @everyone (already done)
                    continue
                if role.managed:  # Skip bot roles
                    continue
                try:
                    # Check if this role has an override
                    overwrite = channel.overwrites_for(role)
                    if overwrite.connect is not None:  # Has override
                        await channel.set_permissions(
                            role,
                            connect=None,  # Reset to default
                            reason=f"VoiceMaster: Unlocked by {interaction.user}"
                        )
                except:
                    pass

            # Explicitly unlock Members role if configured
            if members_role_id:
                members_role = interaction.guild.get_role(members_role_id)
                if members_role:
                    try:
                        await channel.set_permissions(
                            members_role,
                            connect=None,  # Reset to default
                            reason=f"VoiceMaster: Unlocked by {interaction.user}"
                        )
                    except:
                        pass

            # Keep owner permissions
            await channel.set_permissions(
                interaction.user,
                connect=True,
                speak=True,
                stream=True,
                manage_channels=True,
                move_members=True,
                reason=f"VoiceMaster: Owner permissions"
            )

            await interaction.followup.send("🔓 Channel unlocked! Everyone can join.", ephemeral=True)
        except Exception as e:
            await interaction.followup.send(f"❌ Error: {e}", ephemeral=True)

    async def ghost_channel(self, interaction:
        disnake.Interaction):
        """Make channel invisible to everyone except owner."""
        channel = await self.check_ownership(interaction)
        if not channel:
            return

        try:
            config = self.get_guild_config(interaction.guild.id)
            members_role_id = config.get("members_role")

            # Hide from @everyone
            await channel.set_permissions(
                interaction.guild.default_role,
                view_channel=False,
                reason=f"VoiceMaster: Ghosted by {interaction.user}"
            )

            # Hide from ALL roles
            for role in interaction.guild.roles:
                if role.is_default():
                    continue
                if role.managed:
                    continue
                try:
                    await channel.set_permissions(
                        role,
                        view_channel=False,
                        reason=f"VoiceMaster: Ghosted by {interaction.user}"
                    )
                except:
                    pass

            # Explicitly hide from Members role if configured
            if members_role_id:
                members_role = interaction.guild.get_role(members_role_id)
                if members_role:
                    try:
                        await channel.set_permissions(
                            members_role,
                            view_channel=False,
                            reason=f"VoiceMaster: Ghosted by {interaction.user}"
                        )
                    except:
                        pass

            # Ensure owner can see it
            await channel.set_permissions(
                interaction.user,
                view_channel=True,
                connect=True,
                speak=True,
                stream=True,
                manage_channels=True,
                move_members=True,
                reason=f"VoiceMaster: Owner permissions"
            )

            await interaction.followup.send("👻 Channel is now hidden from everyone except you!", ephemeral=True)
        except Exception as e:
            await interaction.followup.send(f"❌ Error: {e}", ephemeral=True)

    async def reveal_channel(self, interaction:
        disnake.Interaction):
        """Make channel visible to everyone."""
        channel = await self.check_ownership(interaction)
        if not channel:
            return

        try:
            config = self.get_guild_config(interaction.guild.id)
            members_role_id = config.get("members_role")

            # Show to @everyone
            await channel.set_permissions(
                interaction.guild.default_role,
                view_channel=None,  # Reset to default
                reason=f"VoiceMaster: Revealed by {interaction.user}"
            )

            # Remove role overrides for visibility
            for role in interaction.guild.roles:
                if role.is_default():
                    continue
                if role.managed:
                    continue
                try:
                    overwrite = channel.overwrites_for(role)
                    if overwrite.view_channel is not None:
                        await channel.set_permissions(
                            role,
                            view_channel=None,  # Reset to default
                            reason=f"VoiceMaster: Revealed by {interaction.user}"
                        )
                except:
                    pass

            # Explicitly reveal to Members role if configured
            if members_role_id:
                members_role = interaction.guild.get_role(members_role_id)
                if members_role:
                    try:
                        await channel.set_permissions(
                            members_role,
                            view_channel=None,  # Reset to default
                            reason=f"VoiceMaster: Revealed by {interaction.user}"
                        )
                    except:
                        pass

            # Keep owner permissions
            await channel.set_permissions(
                interaction.user,
                connect=True,
                speak=True,
                stream=True,
                manage_channels=True,
                move_members=True,
                reason=f"VoiceMaster: Owner permissions"
            )

            await interaction.followup.send("👁️ Channel is now visible to everyone!", ephemeral=True)
        except Exception as e:
            await interaction.followup.send(f"❌ Error: {e}", ephemeral=True)

    async def rename_channel(self, interaction:
        disnake.Interaction, new_name: str):
        """Rename the voice channel."""
        channel = await self.check_ownership(interaction)
        if not channel:
            return

        try:
            await channel.edit(name=new_name, reason=f"VoiceMaster: Renamed by {interaction.user}")
            await interaction.followup.send(f"✏️ Channel renamed to **{new_name}**!", ephemeral=True)
        except Exception as e:
            await interaction.followup.send(f"❌ Error: {e}", ephemeral=True)

    async def set_limit(self, interaction:
        disnake.Interaction, limit: int):
        """Set user limit for the channel."""
        channel = await self.check_ownership(interaction)
        if not channel:
            return

        if limit < 0 or limit > 99:
            await interaction.followup.send("❌ Limit must be between 0 and 99!", ephemeral=True)
            return

        try:
            await channel.edit(user_limit=limit, reason=f"VoiceMaster: Limit set by {interaction.user}")
            if limit == 0:
                await interaction.followup.send("👥 User limit removed (unlimited)!", ephemeral=True)
            else:
                await interaction.followup.send(f"👥 User limit set to **{limit}**!", ephemeral=True)
        except Exception as e:
            await interaction.followup.send(f"❌ Error: {e}", ephemeral=True)

    async def claim_channel(self, interaction:
        disnake.Interaction):
        """Claim ownership of an abandoned channel."""
        if not interaction.user.voice or not interaction.user.voice.channel:
            await interaction.followup.send("❌ You must be in a voice channel!", ephemeral=True)
            return

        channel = interaction.user.voice.channel
        if not self.is_temp_channel(channel.id):
            await interaction.followup.send("❌ This is not a temporary voice channel!", ephemeral=True)
            return

        owner_id = self.get_channel_owner(channel.id)
        owner = interaction.guild.get_member(owner_id)

        # Check if owner is still in the channel
        if owner and owner in channel.members:
            await interaction.followup.send("❌ The owner is still in the channel!", ephemeral=True)
            return

        # Transfer ownership
        self.temp_channels[str(channel.id)]["owner"] = interaction.user.id
        self.save_temp_channels()

        # Update permissions
        try:
            # Remove old owner permissions
            if owner:
                await channel.set_permissions(owner, overwrite=None)

            # Give new owner permissions
            await channel.set_permissions(
                interaction.user,
                connect=True,
                speak=True,
                stream=True,
                manage_channels=True,
                move_members=True,
                reason=f"VoiceMaster: Claimed by {interaction.user}"
            )

            await interaction.followup.send("🎯 You are now the owner of this channel!", ephemeral=True)
        except Exception as e:
            await interaction.followup.send(f"❌ Error: {e}", ephemeral=True)

    async def permit_user_action(self, interaction:
        disnake.Interaction, user: disnake.Member):
        """Permit a user to join the channel (called from modal)."""
        channel = await self.check_ownership(interaction)
        if not channel:
            return

        try:
            # Give user explicit permission to connect (overrides role denies)
            await channel.set_permissions(
                user,
                view_channel=True,
                connect=True,
                speak=True,
                reason=f"VoiceMaster: Permitted by {interaction.user}"
            )
            await interaction.followup.send(f"✅ {user.mention} can now join your channel!", ephemeral=True)
        except Exception as e:
            await interaction.followup.send(f"❌ Error: {e}", ephemeral=True)

    async def reject_user_action(self, interaction:
        disnake.Interaction, user: disnake.Member):
        """Reject a user from the channel (called from modal)."""
        channel = await self.check_ownership(interaction)
        if not channel:
            return

        if user not in channel.members:
            await interaction.followup.send("❌ That user is not in your channel!", ephemeral=True)
            return

        try:
            # Kick user first
            await user.move_to(None, reason=f"VoiceMaster: Rejected by {interaction.user}")

            # Block them from rejoining (overrides role permissions)
            await channel.set_permissions(
                user,
                view_channel=True,  # Can see it but can't join
                connect=False,
                reason=f"VoiceMaster: Rejected by {interaction.user}"
            )
            await interaction.followup.send(f"✅ {user.mention} has been kicked and blocked!", ephemeral=True)
        except Exception as e:
            await interaction.followup.send(f"❌ Error: {e}", ephemeral=True)

    async def transfer_ownership_action(self, interaction:
        disnake.Interaction, user: disnake.Member):
        """Transfer ownership to another user (called from modal)."""
        channel = await self.check_ownership(interaction)
        if not channel:
            return

        if user not in channel.members:
            await interaction.followup.send("❌ That user must be in your channel!", ephemeral=True)
            return

        # Update ownership
        self.temp_channels[str(channel.id)]["owner"] = user.id
        self.save_temp_channels()

        try:
            # Remove old owner permissions
            await channel.set_permissions(interaction.user, overwrite=None)

            # Give new owner permissions
            await channel.set_permissions(
                user,
                connect=True,
                speak=True,
                stream=True,
                manage_channels=True,
                move_members=True,
                reason=f"VoiceMaster: Transferred by {interaction.user}"
            )

            await interaction.followup.send(f"✅ Ownership transferred to {user.mention}!", ephemeral=True)
        except Exception as e:
            await interaction.followup.send(f"❌ Error: {e}", ephemeral=True)

    # Hybrid Commands (work with both slash and prefix)
    @commands.slash_command(name="voicemaster", description="Setup VoiceMaster system")
    async def voicemaster(self, ctx, category:
        Optional[disnake.CategoryChannel] = None):
        """Setup VoiceMaster system."""
        # Permission check: Server owner or administrator
        if (
            ctx.author.id != ctx.guild.owner_id
            and not ctx.author.guild_permissions.administrator
            and not is_bot_owner(ctx.author)
        ):
            await ctx.send("❌ Only the server owner or administrators can use this command.", ephemeral=True)
            return
        
        # Defer response for slash commands
        if hasattr(ctx, 'interaction') and ctx.interaction:
            await ctx.response.defer(ephemeral=True)

        # Check bot permissions. Administrator bypasses channel/category overwrites.
        bot_member = ctx.guild.me or ctx.guild.get_member(self.bot.user.id)
        bot_has_administrator = bool(
            bot_member and bot_member.guild_permissions.administrator
        )
        
        missing_perms = []
        if not bot_has_administrator and not bot_member.guild_permissions.manage_channels:
            missing_perms.append("Manage Channels")
        if not bot_has_administrator and not bot_member.guild_permissions.manage_roles:
            missing_perms.append("Manage Roles")
        if not bot_has_administrator and not bot_member.guild_permissions.move_members:
            missing_perms.append("Move Members")
        
        if missing_perms:
            await ctx.send(
                f"❌ The bot is missing the following permissions:\n" +
                "\n".join(f"• {perm}" for perm in missing_perms) +
                "\n\nPlease grant these permissions in Server Settings > Roles and try again.",
                ephemeral=True
            )
            return
        
        # Check category permissions if specified
        if category and not bot_has_administrator:
            category_perms = category.permissions_for(bot_member)
            if not category_perms.manage_channels:
                await ctx.send(
                    f"❌ The bot doesn't have **Manage Channels** permission in {category.mention}!\n"
                    f"Please grant this permission in the category settings and try again.",
                    ephemeral=True
                )
                return

        config = self.get_guild_config(ctx.guild.id)

        try:
            # Create interface channel
            try:
                interface_channel = await ctx.guild.create_text_channel(
                    name="voice-control",
                    category=category,
                    topic="Control your temporary voice channel here!",
                    reason="VoiceMaster: Interface channel"
                )
            except disnake.Forbidden:
                await ctx.send(
                    f"❌ Failed to create text channel. Please ensure:\n"
                    f"• The bot's role is above the category's permission overrides\n"
                    f"• The bot has **Manage Channels** permission" +
                    (f" in {category.mention}" if category else ""),
                    ephemeral=True
                )
                return

            # Create join to create channel
            try:
                jtc_channel = await ctx.guild.create_voice_channel(
                    name="Join to Create",
                    category=category,
                    reason="VoiceMaster: Join to Create channel"
                )
            except disnake.Forbidden:
                # Clean up the interface channel we just created
                try:
                    await interface_channel.delete()
                except:
                    pass
                await ctx.send(
                    f"❌ Failed to create voice channel. Please ensure:\n"
                    f"• The bot's role is above the category's permission overrides\n"
                    f"• The bot has **Manage Channels** permission" +
                    (f" in {category.mention}" if category else ""),
                    ephemeral=True
                )
                return

            # Save configuration
            config["interface_channel"] = interface_channel.id
            config["join_to_create_channel"] = jtc_channel.id
            if category:
                config["category"] = category.id

            interface_channels = config.setdefault("interface_channels", [])
            if interface_channel.id not in interface_channels:
                interface_channels.append(interface_channel.id)

            join_to_create_channels = config.setdefault("join_to_create_channels", [])
            if jtc_channel.id not in join_to_create_channels:
                join_to_create_channels.append(jtc_channel.id)

            categories = config.setdefault("categories", {})
            if category:
                categories[str(jtc_channel.id)] = category.id
            self.save_config()

            # Send interface embed
            embed = disnake.Embed(
                title="🎙️ VoiceMaster Control Panel",
                description=(
                    "**Welcome to VoiceMaster!**\n\n"
                    f"Join {jtc_channel.mention} to create your own temporary voice channel!\n\n"
                    "**Use the buttons below to control your channel:**\n"
                    "🔒 **Lock** - Prevent @everyone from joining\n"
                    "🔓 **Unlock** - Allow @everyone to join\n"
                    "👻 **Ghost** - Hide channel from @everyone\n"
                    "👁️ **Reveal** - Show channel to @everyone\n"
                    "✏️ **Rename** - Change channel name\n"
                    "👥 **Limit** - Set user limit\n"
                    "🎯 **Claim** - Claim ownership if owner left\n"
                    "✅ **Permit** - Allow specific users\n"
                    "⛔ **Reject** - Kick specific users\n"
                    "🔄 **Transfer** - Transfer ownership\n"
                ),
                color=disnake.Color.blue()
            )
            embed.set_footer(text="VoiceMaster by GalaxyBot")

            await interface_channel.send(embed=embed, view=VoiceMasterControlView())

            await ctx.send(
                f"✅ VoiceMaster setup complete!\n"
                f"Interface: {interface_channel.mention}\n"
                f"Join to Create: {jtc_channel.mention}",
                ephemeral=True
            )

        except Exception as e:
            await ctx.send(f"❌ Error setting up VoiceMaster: {e}", ephemeral=True)


def setup(bot: commands.Bot):
    """Setup function to load the cog."""
    bot.add_cog(VoiceMaster(bot))
