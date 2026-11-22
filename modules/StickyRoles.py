"""
Sticky Roles — role persistence across leave/rejoin.

When a member leaves (or is kicked/banned), their roles + nickname are saved.
When they come back, the roles that still exist and that the bot is allowed to
grant are re-applied automatically. Nothing is stored for bots.

Config: modules/StickyRolesConfig.json
  { "guilds": { "<gid>": {
      "enabled": true,
      "blacklist": ["<role_id>", ...],        # never saved or restored
      "members": { "<uid>": { "roles": [...], "nick": "...", "left_at": "ISO" } }
  } } }
"""

import os
import json
import asyncio
from datetime import datetime, timedelta, timezone

import disnake
from disnake.ext import commands

try:
    from utils.permissions import is_bot_owner
except Exception:  # pragma: no cover
    def is_bot_owner(_user):
        return False

CONFIG_PATH = os.path.join(os.path.dirname(__file__), "StickyRolesConfig.json")
_PRUNE_AFTER_DAYS = 120
_MAX_MEMBERS_PER_GUILD = 50000


def _load():
    if not os.path.exists(CONFIG_PATH):
        return {"guilds": {}}
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            data = {}
        data.setdefault("guilds", {})
        return data
    except Exception:
        return {"guilds": {}}


def _save(data):
    tmp = CONFIG_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp, CONFIG_PATH)


def _gconf(data, gid):
    g = data["guilds"].setdefault(str(gid), {})
    g.setdefault("enabled", True)
    g.setdefault("blacklist", [])
    g.setdefault("members", {})
    return g


def _is_admin(ctx) -> bool:
    if is_bot_owner(getattr(ctx, "author", None)):
        return True
    a = getattr(ctx, "author", None)
    return isinstance(a, disnake.Member) and (
        a.guild_permissions.manage_guild or a.guild_permissions.administrator
    )


class StickyRoles(commands.Cog):
    """Members keep their roles when they leave and get them back on rejoin."""

    def __init__(self, bot):
        self.bot = bot
        self._lock = asyncio.Lock()
        self._data = _load()

    async def _persist(self):
        async with self._lock:
            await asyncio.to_thread(_save, self._data)

    def _prune(self, g):
        cutoff = datetime.now(timezone.utc) - timedelta(days=_PRUNE_AFTER_DAYS)
        members = g.get("members", {})
        for uid in [
            uid for uid, rec in members.items()
            if _parse_ts(rec.get("left_at")) and _parse_ts(rec.get("left_at")) < cutoff
        ]:
            members.pop(uid, None)

    # ── listeners ───────────────────────────────────────────────────────────
    @commands.Cog.listener()
    async def on_member_remove(self, member: disnake.Member):
        if member.bot or member.guild is None:
            return
        g = _gconf(self._data, member.guild.id)
        if not g.get("enabled", True):
            return
        bl = {str(x) for x in g.get("blacklist", [])}
        role_ids = [
            str(r.id) for r in member.roles
            if not r.is_default() and not r.managed and str(r.id) not in bl
        ]
        g["members"][str(member.id)] = {
            "roles": role_ids,
            "nick": member.nick,
            "left_at": datetime.now(timezone.utc).isoformat(),
        }
        if len(g["members"]) > _MAX_MEMBERS_PER_GUILD:
            self._prune(g)
        await self._persist()

    @commands.Cog.listener()
    async def on_member_join(self, member: disnake.Member):
        if member.bot or member.guild is None:
            return
        guild = member.guild
        g = self._data["guilds"].get(str(guild.id))
        if not g or not g.get("enabled", True):
            return
        rec = g.get("members", {}).get(str(member.id))
        if not rec:
            return
        me = guild.me
        if not me or not me.guild_permissions.manage_roles:
            return
        bl = {str(x) for x in g.get("blacklist", [])}
        want = []
        for rid in rec.get("roles", []):
            role = guild.get_role(int(rid)) if str(rid).isdigit() else None
            if (role and not role.managed and not role.is_default()
                    and role < me.top_role and str(role.id) not in bl):
                want.append(role)
        try:
            if want:
                await member.add_roles(*want, reason="Sticky Roles: restored on rejoin", atomic=False)
            nick = rec.get("nick")
            if nick and me.guild_permissions.manage_nicknames and member != guild.owner:
                try:
                    await member.edit(nick=nick[:32], reason="Sticky Roles: restored on rejoin")
                except Exception:
                    pass
        except (disnake.Forbidden, disnake.HTTPException):
            pass
        except Exception:
            pass

    # ── commands ────────────────────────────────────────────────────────────
    @commands.group(name="stickyroles", aliases=["stickyrole", "sticky"], invoke_without_command=True)
    @commands.guild_only()
    async def stickyroles(self, ctx):
        g = _gconf(self._data, ctx.guild.id)
        bl = ", ".join(f"<@&{r}>" for r in g.get("blacklist", [])) or "none"
        await ctx.send(
            f"**Sticky Roles** — `{'on' if g.get('enabled', True) else 'off'}`\n"
            f"Remembered members: `{len(g.get('members', {}))}`\n"
            f"Blacklisted roles (never saved/restored): {bl}\n"
            f"`{ctx.prefix}stickyroles on|off` · `blacklist add|remove @role` · "
            f"`restore @user` · `forget @user`"
        )

    @stickyroles.command(name="on")
    @commands.guild_only()
    async def _on(self, ctx):
        if not _is_admin(ctx):
            return await ctx.send("You need Manage Server for that.")
        _gconf(self._data, ctx.guild.id)["enabled"] = True
        await self._persist()
        await ctx.send("✅ Sticky Roles **enabled** — members keep their roles across leave/rejoin.", delete_after=10)

    @stickyroles.command(name="off")
    @commands.guild_only()
    async def _off(self, ctx):
        if not _is_admin(ctx):
            return await ctx.send("You need Manage Server for that.")
        _gconf(self._data, ctx.guild.id)["enabled"] = False
        await self._persist()
        await ctx.send("❌ Sticky Roles **disabled** (saved data is kept).", delete_after=10)

    @stickyroles.command(name="blacklist")
    @commands.guild_only()
    async def _blacklist(self, ctx, action: str = None, role: disnake.Role = None):
        if not _is_admin(ctx):
            return await ctx.send("You need Manage Server for that.")
        g = _gconf(self._data, ctx.guild.id)
        if action in ("add", "remove") and role:
            bl = [str(r) for r in g.get("blacklist", [])]
            if action == "add":
                if str(role.id) not in bl:
                    bl.append(str(role.id))
            else:
                bl = [r for r in bl if r != str(role.id)]
            g["blacklist"] = bl
            await self._persist()
            return await ctx.send(f"✅ {role.mention} {'added to' if action == 'add' else 'removed from'} the blacklist.", delete_after=10)
        await ctx.send(f"Usage: `{ctx.prefix}stickyroles blacklist add|remove @role`")

    @stickyroles.command(name="forget")
    @commands.guild_only()
    async def _forget(self, ctx, member: disnake.User):
        if not _is_admin(ctx):
            return await ctx.send("You need Manage Server for that.")
        g = _gconf(self._data, ctx.guild.id)
        if g["members"].pop(str(member.id), None) is not None:
            await self._persist()
            return await ctx.send(f"✅ Forgot saved roles for {member.mention}.", delete_after=10)
        await ctx.send("No saved roles for that user.")

    @stickyroles.command(name="restore")
    @commands.guild_only()
    async def _restore(self, ctx, member: disnake.Member):
        if not _is_admin(ctx):
            return await ctx.send("You need Manage Server for that.")
        g = self._data["guilds"].get(str(ctx.guild.id)) or {}
        rec = g.get("members", {}).get(str(member.id))
        if not rec:
            return await ctx.send("No saved roles for that member.")
        me = ctx.guild.me
        want = [
            r for rid in rec.get("roles", [])
            if (r := ctx.guild.get_role(int(rid)) if str(rid).isdigit() else None)
            and not r.managed and not r.is_default() and r < me.top_role
        ]
        if not want:
            return await ctx.send("Nothing to restore (roles are gone or above my highest role).")
        try:
            await member.add_roles(*want, reason=f"Sticky Roles: manual restore by {ctx.author}")
            await ctx.send(f"✅ Restored {len(want)} role(s) to {member.mention}.", delete_after=10)
        except Exception as e:
            await ctx.send(f"❌ Failed: {e}", delete_after=10)


def _parse_ts(s):
    try:
        ts = datetime.fromisoformat(s)
        return ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def setup(bot):
    bot.add_cog(StickyRoles(bot))
