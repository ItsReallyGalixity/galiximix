import inspect
import shlex
from typing import Any

import disnake
from disnake.ext import commands


class _ContextResponse:
    def __init__(self, ctx: commands.Context):
        self.ctx = ctx
        self._done = False

    def is_done(self) -> bool:
        return self._done

    async def defer(self, *args, **kwargs):
        self._done = True

    async def send_message(self, *args, **kwargs):
        self._done = True
        kwargs.pop("ephemeral", None)
        return await self.ctx.send(*args, **kwargs)

    async def edit_message(self, *args, **kwargs):
        self._done = True
        return await self.ctx.send(*args, **kwargs)

    async def send_modal(self, *args, **kwargs):
        self._done = True
        return await self.ctx.send("❌ This action opens a Discord modal and must be used with the slash command or panel button.", delete_after=10)


class _ContextFollowup:
    def __init__(self, ctx: commands.Context):
        self.ctx = ctx

    async def send(self, *args, **kwargs):
        kwargs.pop("ephemeral", None)
        return await self.ctx.send(*args, **kwargs)


class PrefixInteractionAdapter:
    """Small adapter so slash-command callbacks can run from prefix commands."""

    def __init__(self, ctx: commands.Context):
        self._ctx = ctx
        self.response = _ContextResponse(ctx)
        self.followup = _ContextFollowup(ctx)
        self.author = ctx.author
        self.user = ctx.author
        self.guild = ctx.guild
        self.channel = ctx.channel
        self.bot = ctx.bot
        self.client = ctx.bot
        self.message = ctx.message

    async def send(self, *args, **kwargs):
        kwargs.pop("ephemeral", None)
        return await self._ctx.send(*args, **kwargs)

    async def edit_original_response(self, *args, **kwargs):
        return await self._ctx.send(*args, **kwargs)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._ctx, name)


class SlashPrefixBridge(commands.Cog):
    """Registers prefix aliases for slash commands that do not have one."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot


def _usage_for(command_name: str, params: list[inspect.Parameter]) -> str:
    parts = []
    for param in params:
        if param.default is inspect._empty:
            parts.append(f"<{param.name}>")
        else:
            parts.append(f"[{param.name}]")
    suffix = " " + " ".join(parts) if parts else ""
    return f"!{command_name}{suffix}"


async def _convert_token(ctx: commands.Context, param: inspect.Parameter, token: str):
    annotation = param.annotation if param.annotation is not inspect._empty else str
    return await commands.run_converters(ctx, annotation, token, param)


async def _parse_arguments(ctx: commands.Context, slash_command, raw_args: str):
    signature = inspect.signature(slash_command.callback)
    params = [
        param
        for param in signature.parameters.values()
        if param.name not in {"self", "ctx", "interaction"}
    ]
    tokens = shlex.split(raw_args)
    position = 0
    args = []
    kwargs = {}

    for param in params:
        is_rest = param.kind is inspect.Parameter.KEYWORD_ONLY
        has_default = param.default is not inspect._empty

        if is_rest:
            remainder = raw_args.strip()
            if position:
                consumed = " ".join(tokens[:position])
                if raw_args.startswith(consumed):
                    remainder = raw_args[len(consumed):].strip()
            if not remainder and not has_default:
                raise commands.MissingRequiredArgument(param)
            kwargs[param.name] = remainder if remainder else param.default
            position = len(tokens)
            continue

        if position >= len(tokens):
            if has_default:
                args.append(param.default)
                continue
            raise commands.MissingRequiredArgument(param)

        args.append(await _convert_token(ctx, param, tokens[position]))
        position += 1

    if position < len(tokens):
        extras = " ".join(tokens[position:])
        raise commands.TooManyArguments(f"Too many arguments: {extras}")

    return args, kwargs, params


async def _run_slash_checks(ctx: commands.Context, adapter: PrefixInteractionAdapter, slash_command) -> bool:
    for check in getattr(slash_command, "checks", []):
        result = check(adapter)
        if inspect.isawaitable(result):
            result = await result
        if not result:
            return False
    return True


def _make_prefix_callback(slash_command):
    async def bridged(ctx: commands.Context, *, raw_args: str = ""):
        adapter = PrefixInteractionAdapter(ctx)
        if not await _run_slash_checks(ctx, adapter, slash_command):
            return

        try:
            args, kwargs, params = await _parse_arguments(ctx, slash_command, raw_args)
        except commands.CommandError as exc:
            usage = _usage_for(slash_command.name, [
                param
                for param in inspect.signature(slash_command.callback).parameters.values()
                if param.name not in {"self", "ctx", "interaction"}
            ])
            await ctx.send(f"❌ {exc}\nUsage: `{usage}`", delete_after=10)
            return

        callback = slash_command.callback
        cog = getattr(slash_command, "cog", None)
        if cog is not None:
            await callback(cog, adapter, *args, **kwargs)
        else:
            await callback(adapter, *args, **kwargs)

    bridged.__name__ = f"{slash_command.name}_prefix_bridge"
    return bridged


def setup(bot: commands.Bot):
    bot.add_cog(SlashPrefixBridge(bot))

    created = 0
    for slash_command in sorted(bot.slash_commands, key=lambda command: command.name):
        if bot.get_command(slash_command.name):
            continue
        if getattr(slash_command, "children", None):
            continue

        description = getattr(slash_command, "description", None) or "Prefix alias for slash command."
        prefix_command = commands.Command(
            _make_prefix_callback(slash_command),
            name=slash_command.name,
            help=description,
            description=description,
        )
        bot.add_command(prefix_command)
        created += 1

    print(f"[OK] SlashPrefixBridge loaded - created {created} prefix aliases")
