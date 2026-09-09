import disnake
from disnake.ext import commands
import json
import os
import sys
import aiohttp

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from utils.permissions import has_admin_permissions, is_bot_owner

LINKS_PATH = os.path.join("Global", "globalchat_links.json")


def _load_links() -> dict:
    if not os.path.exists(LINKS_PATH):
        return {}
    try:
        with open(LINKS_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _save_links(data: dict) -> None:
    os.makedirs("Global", exist_ok=True)
    with open(LINKS_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


class GlobalChat(commands.Cog):
    """Cross-server global chat bridge — relays messages between linked channels via webhooks."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.links: dict = _load_links()
        # IDs of webhook-sent messages to skip in on_message (loop prevention)
        self._relayed_ids: set[int] = set()

    def _save(self) -> None:
        _save_links(self.links)

    # ── Slash command group ───────────────────────────────────────────────────

    @commands.slash_command(name="globalchat", description="Manage the cross-server global chat bridge.")
    async def globalchat(self, ctx: disnake.ApplicationCommandInteraction):
        pass

    @globalchat.sub_command(name="link", description="Link this channel to the global chat network. (Admin only)")
    async def gc_link(self, ctx: disnake.ApplicationCommandInteraction):
        if not has_admin_permissions(ctx.author):
            return await ctx.send("You need admin permissions to link a channel.", ephemeral=True)

        ch_id = str(ctx.channel_id)
        if ch_id in self.links:
            return await ctx.send("This channel is already linked to the global chat network.", ephemeral=True)

        await ctx.response.defer(ephemeral=True)

        try:
            webhook = await ctx.channel.create_webhook(name="Global Chat Bridge")
        except disnake.Forbidden:
            return await ctx.edit_original_response(
                content="I need the **Manage Webhooks** permission in this channel to set up the bridge."
            )

        self.links[ch_id] = {
            "guild_id": str(ctx.guild_id),
            "guild_name": ctx.guild.name,
            "channel_name": ctx.channel.name,
            "webhook_url": webhook.url,
        }
        self._save()

        await ctx.edit_original_response(
            content=(
                f"Channel linked! Messages here will now be relayed to all other linked channels.\n"
                f"**{len(self.links)}** channel(s) are currently in the global chat network."
            )
        )

    @globalchat.sub_command(name="unlink", description="Remove this channel from the global chat network. (Admin only)")
    async def gc_unlink(self, ctx: disnake.ApplicationCommandInteraction):
        if not has_admin_permissions(ctx.author):
            return await ctx.send("You need admin permissions to unlink a channel.", ephemeral=True)

        ch_id = str(ctx.channel_id)
        if ch_id not in self.links:
            return await ctx.send("This channel is not linked to the global chat network.", ephemeral=True)

        entry = self.links.pop(ch_id)
        self._save()

        # Best-effort webhook cleanup
        try:
            async with aiohttp.ClientSession() as session:
                await session.delete(entry["webhook_url"])
        except Exception:
            pass

        await ctx.send("This channel has been removed from the global chat network.", ephemeral=True)

    @globalchat.sub_command(name="list", description="Show all channels currently in the global chat network. (Admin only)")
    async def gc_list(self, ctx: disnake.ApplicationCommandInteraction):
        if not has_admin_permissions(ctx.author) and not is_bot_owner(ctx.author):
            return await ctx.send("You need admin permissions to view linked channels.", ephemeral=True)

        if not self.links:
            return await ctx.send("No channels are currently linked to the global chat network.", ephemeral=True)

        lines = [
            f"• **{info['guild_name']}** — #{info['channel_name']} (channel `{ch_id}`)"
            for ch_id, info in self.links.items()
        ]
        embed = disnake.Embed(
            title="Global Chat Network",
            description="\n".join(lines),
            color=disnake.Color.blurple(),
        )
        embed.set_footer(text=f"{len(self.links)} linked channel(s)")
        await ctx.send(embed=embed, ephemeral=True)

    # ── Message relay ─────────────────────────────────────────────────────────

    @commands.Cog.listener()
    async def on_message(self, message: disnake.Message):
        # Skip bots, DMs, and channels not in the network
        if message.author.bot:
            return
        if not message.guild:
            return
        if str(message.channel.id) not in self.links:
            return
        # Skip messages that we already sent via webhook (loop guard)
        if message.id in self._relayed_ids:
            return

        origin = self.links[str(message.channel.id)]
        content = message.content or ""

        # Append attachment URLs so images/files come through
        if message.attachments:
            attachment_text = "\n".join(a.url for a in message.attachments)
            content = f"{content}\n{attachment_text}".strip() if content else attachment_text

        # Nothing to relay
        if not content and not message.embeds:
            return

        # Show the origin server in the username so readers know where it came from
        display_name = f"{message.author.display_name} [{origin['guild_name']}]"
        avatar_url = message.author.display_avatar.url

        dead_channels: list[str] = []

        async with aiohttp.ClientSession() as session:
            for ch_id, info in list(self.links.items()):
                if ch_id == str(message.channel.id):
                    continue

                payload: dict = {
                    "username": display_name[:80],
                    "avatar_url": avatar_url,
                    "allowed_mentions": {"parse": []},
                }
                if content:
                    payload["content"] = content[:2000]

                try:
                    # ?wait=true makes Discord return the created message so we can grab its ID
                    async with session.post(
                        info["webhook_url"] + "?wait=true",
                        json=payload,
                    ) as resp:
                        if resp.status == 404:
                            # Webhook was deleted — remove from network
                            dead_channels.append(ch_id)
                        elif resp.status == 200:
                            data = await resp.json()
                            self._relayed_ids.add(int(data["id"]))
                            # Prevent unbounded growth
                            if len(self._relayed_ids) > 2000:
                                self._relayed_ids = set(list(self._relayed_ids)[-1000:])
                except Exception:
                    pass

        if dead_channels:
            for ch_id in dead_channels:
                self.links.pop(ch_id, None)
            self._save()


def setup(bot: commands.Bot):
    bot.add_cog(GlobalChat(bot))
