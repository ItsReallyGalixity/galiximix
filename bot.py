import disnake
import os
import json
import asyncio
import sys
import traceback
import logging
import requests
from pathlib import Path
from disnake.ext import commands
from dotenv import load_dotenv
from utils.permissions import BOT_OWNER_IDS, is_bot_owner

try:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

# disnake's voice websocket swallows reconnect failures without logging them
# anywhere by default (no handler is attached anywhere in the chain), which is
# why voice-connect problems show up as silent rejoin loops instead of an
# error. Surface them at INFO so the real exception/close-code is visible.
logging.basicConfig(
    level=logging.WARNING,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    stream=sys.stdout,
)
logging.getLogger("disnake.voice_client").setLevel(logging.DEBUG)
logging.getLogger("disnake.gateway").setLevel(logging.INFO)

_original_context_send = commands.Context.send


async def _context_send_compat(self, *args, **kwargs):
    kwargs.pop("ephemeral", None)
    return await _original_context_send(self, *args, **kwargs)


if not getattr(commands.Context.send, "_galiximix_compat", False):
    _context_send_compat._galiximix_compat = True
    commands.Context.send = _context_send_compat


def _install_owner_permission_override() -> None:
    """Let the bot owner bypass project admin/manage/server-owner command gates."""
    if getattr(commands, "_galiximix_owner_override", False):
        return

    original_has_permissions = commands.has_permissions
    original_has_guild_permissions = commands.has_guild_permissions
    original_default_member_permissions = commands.default_member_permissions

    def _command_user(ctx):
        return getattr(ctx, "author", None) or getattr(ctx, "user", None)

    def _wrap_check_factory(factory):
        def wrapped(*args, **kwargs):
            decorator = factory(*args, **kwargs)
            original_predicate = decorator.predicate

            async def predicate(ctx):
                if is_bot_owner(_command_user(ctx)):
                    return True
                return await disnake.utils.maybe_coroutine(original_predicate, ctx)

            return commands.check(predicate)

        return wrapped

    def default_member_permissions_override(**permissions):
        async def predicate(ctx):
            user = _command_user(ctx)
            if is_bot_owner(user):
                return True

            guild = getattr(ctx, "guild", None)
            if guild is None or not isinstance(user, disnake.Member):
                raise commands.NoPrivateMessage("This command cannot be used in private messages.")

            missing = [
                name for name, expected in permissions.items()
                if expected and not getattr(user.guild_permissions, name, False)
            ]
            if missing:
                raise commands.MissingPermissions(missing)
            return True

        return commands.check(predicate)

    commands.has_permissions = _wrap_check_factory(original_has_permissions)
    commands.has_guild_permissions = _wrap_check_factory(original_has_guild_permissions)
    commands.default_member_permissions = default_member_permissions_override
    commands._galiximix_owner_override = True
    commands._galiximix_original_default_member_permissions = original_default_member_permissions


_install_owner_permission_override()

# Load Environment — prefer the systemd-decrypted credential (private tmpfs,
# never written to disk); fall back to a local .env for manual/dev runs.
def _load_secrets_env():
    _cd = os.getenv('CREDENTIALS_DIRECTORY')
    if _cd:
        _c = Path(_cd) / 'galiximix-env'
        if _c.is_file():
            load_dotenv(_c, override=False)
            return
    load_dotenv(override=False)
_load_secrets_env()
TOKEN = os.getenv("DISCORD_TOKEN")
DEFAULT_PREFIX = os.getenv("PREFIX", "!")

# Intents
intents = disnake.Intents.default()
intents.message_content = True
intents.members = True
intents.voice_states = True
intents.guilds = True

def get_prefix(bot, message):
    if not message.guild:
        return DEFAULT_PREFIX
    path = Path("Servers/prefixes.json")
    if path.exists():
        with open(path, "r") as f:
            data = json.load(f)
        return data.get(str(message.guild.id), DEFAULT_PREFIX)
    return DEFAULT_PREFIX

class Galiximix(commands.Bot):
    def __init__(self):
        super().__init__(
            command_prefix=get_prefix,
            intents=intents,
            help_command=None,
            case_insensitive=True,
            owner_ids=BOT_OWNER_IDS
        )

    async def on_ready(self):
        print(f"Logged in as {self.user} (ID: {self.user.id})")
        print(f"Serving {len(self.guilds)} guilds.")
        loaded_cogs = ", ".join(sorted(self.cogs)) or "none"
        print(f"Loaded cogs ({len(self.cogs)}): {loaded_cogs}")

    async def on_command_error(self, ctx, error):
        # No cog had a bare `@commands.has_permissions(...)`/argument-parsing
        # failure handled anywhere before this — those errors were either
        # silently swallowed or dumped raw to console. Centralizing it here
        # means every cog gets a real, auto-cleaning reply for the common
        # cases without needing its own try/except. Self-written business
        # logic errors inside command bodies (`return await ctx.send("❌...")`)
        # are untouched by this — those are handled per-cog.
        error = getattr(error, "original", error)

        if isinstance(error, commands.CommandNotFound):
            return  # not every prefix-looking message is meant as a command
        if isinstance(error, commands.MissingPermissions):
            msg = f"❌ You need `{', '.join(error.missing_permissions)}` permission for that."
        elif isinstance(error, commands.BotMissingPermissions):
            msg = f"❌ I need `{', '.join(error.missing_permissions)}` permission to do that."
        elif isinstance(error, commands.MissingRequiredArgument):
            msg = f"❌ Missing argument: `{error.param.name}`."
        elif isinstance(error, commands.BadArgument):
            msg = f"❌ {error}"
        elif isinstance(error, commands.CommandOnCooldown):
            msg = f"⏳ That's on cooldown — try again in {error.retry_after:.1f}s."
        elif isinstance(error, commands.NoPrivateMessage):
            msg = "❌ That command only works in a server."
        elif isinstance(error, commands.DisabledCommand):
            msg = "❌ That command is currently disabled."
        elif isinstance(error, commands.CheckFailure):
            msg = "❌ You can't use that command here."
        else:
            print(f"Unhandled command error in {ctx.command}: {error!r}", file=sys.stderr)
            traceback.print_exception(type(error), error, error.__traceback__)
            msg = "❌ Something went wrong running that command."

        try:
            await ctx.send(msg, delete_after=10)
        except disnake.HTTPException:
            pass

    async def on_slash_command_error(self, inter: disnake.ApplicationCommandInteraction, error):
        # Slash commands raise through a separate event from prefix commands
        # in disnake — same idea, mirrored for interactions.
        error = getattr(error, "original", error)

        if isinstance(error, commands.MissingPermissions):
            msg = f"❌ You need `{', '.join(error.missing_permissions)}` permission for that."
        elif isinstance(error, commands.BotMissingPermissions):
            msg = f"❌ I need `{', '.join(error.missing_permissions)}` permission to do that."
        elif isinstance(error, commands.CommandOnCooldown):
            msg = f"⏳ That's on cooldown — try again in {error.retry_after:.1f}s."
        elif isinstance(error, commands.NoPrivateMessage):
            msg = "❌ That command only works in a server."
        elif isinstance(error, commands.CheckFailure):
            msg = "❌ You can't use that command here."
        else:
            print(f"Unhandled slash command error in {inter.application_command}: {error!r}", file=sys.stderr)
            traceback.print_exception(type(error), error, error.__traceback__)
            msg = "❌ Something went wrong running that command."

        try:
            if inter.response.is_done():
                await inter.followup.send(msg, ephemeral=True, delete_after=10)
            else:
                await inter.response.send_message(msg, ephemeral=True, delete_after=10)
        except disnake.HTTPException:
            pass

bot = Galiximix()
LOADED_EXTENSIONS = []
FAILED_EXTENSIONS = []

# Hybrid DevTeam Command
@bot.slash_command(name="devteam", description="View the developers of Galixamix.")
async def devteam(ctx):
    path = Path("dev-team.json")
    if path.exists():
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        embed = disnake.Embed.from_dict(data)
        await ctx.send(embed=embed)
    else:
        await ctx.send("Dev team info file missing.")

def _self_enable_intents(token: str, label: str = "bot") -> None:
    """
    Automatically enables privileged gateway intents via the Discord API.
    Works for bots under 100 servers without manual portal approval.
    """
    # Flag bits for privileged intents
    # Limited variants (< 100 servers) + full variants
    GUILD_MEMBERS         = (1 << 14) | (1 << 15)   # members + members_limited
    MESSAGE_CONTENT       = (1 << 18) | (1 << 19)   # content + content_limited
    TARGET_FLAGS = GUILD_MEMBERS | MESSAGE_CONTENT

    headers = {"Authorization": f"Bot {token}"}
    try:
        r = requests.get("https://discord.com/api/v10/applications/@me", headers=headers, timeout=8)
        if not r.ok:
            print(f"[intents:{label}] Could not fetch application info: {r.status_code}")
            return
        current_flags = r.json().get("flags", 0)
        new_flags = current_flags | TARGET_FLAGS
        if new_flags == current_flags:
            print(f"[intents:{label}] Privileged intents already enabled.")
            return
        patch = requests.patch(
            "https://discord.com/api/v10/applications/@me",
            headers=headers,
            json={"flags": new_flags},
            timeout=8,
        )
        if patch.ok:
            print(f"[intents:{label}] Privileged intents enabled successfully.")
        else:
            print(f"[intents:{label}] API returned {patch.status_code} — you may need to enable intents manually in the dev portal.")
    except Exception as e:
        print(f"[intents:{label}] Error: {e}")


# Auto-loader for modules
if __name__ == "__main__":
    # Enable privileged intents BEFORE loading extensions so the helper bot
    # in tts.py doesn't crash on startup with PrivilegedIntentsRequired.
    _self_enable_intents(TOKEN, label="main-bot")
    HELPER_TOKEN = os.getenv("HELPER_BOT_TOKEN")
    if HELPER_TOKEN:
        _self_enable_intents(HELPER_TOKEN, label="helper-bot")

    module_path = Path("modules")
    print("Loading extensions...")
    for file in sorted(module_path.glob("*.py"), key=lambda path: path.stem.lower()):
        if file.name == "__init__.py":
            continue
        extension = f"modules.{file.stem}"
        try:
            bot.load_extension(extension)
        except Exception as exc:
            FAILED_EXTENSIONS.append(extension)
            print(f"[FAILED] {extension}: {type(exc).__name__}: {exc}")
            traceback.print_exc()
        else:
            LOADED_EXTENSIONS.append(extension)
            print(f"[OK] LOADED {extension}")

    print(f"Extension load summary: {len(LOADED_EXTENSIONS)} loaded, {len(FAILED_EXTENSIONS)} failed.")
    if FAILED_EXTENSIONS:
        print("Failed extensions: " + ", ".join(FAILED_EXTENSIONS))
    prefix_commands = sorted(command.qualified_name for command in bot.walk_commands() if not command.hidden)
    slash_commands = sorted(command.qualified_name for command in bot.slash_commands)
    print(f"Registered commands: {len(prefix_commands)} prefix, {len(slash_commands)} slash.")
    bot.run(TOKEN)
