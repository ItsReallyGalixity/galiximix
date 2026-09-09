from __future__ import annotations

import copy
from typing import Any, List

import disnake


class DiscordStyleModal(disnake.ui.Modal):
    """Let old discord.py-style modal classes run on disnake.

    The bot has many modals declared with class-level TextInput fields and
    `class Modal(ui.Modal, title="...")`. Disnake expects modal components to
    be passed into `Modal.__init__`, so this base collects those fields and
    passes them through in disnake's native format.
    """

    _modal_title: str | None = None

    def __init_subclass__(cls, title: str | None = None, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        if title is not None:
            cls._modal_title = title

    def __init__(self, *, title: str | None = None, components: Any = None, **kwargs: Any) -> None:
        modal_title = title or self._modal_title or self.__class__.__name__
        modal_components = components if components is not None else self._collect_text_inputs()
        super().__init__(title=modal_title, components=modal_components, **kwargs)

    def _collect_text_inputs(self) -> List[disnake.ui.TextInput]:
        inputs: List[disnake.ui.TextInput] = []
        seen = set()
        for cls in reversed(self.__class__.mro()):
            for name, value in cls.__dict__.items():
                if name.startswith("_") or id(value) in seen:
                    continue
                if isinstance(value, disnake.ui.TextInput):
                    seen.add(id(value))
                    field = copy.deepcopy(value)
                    field.custom_id = name
                    setattr(self, name, field)
                    inputs.append(field)
        return inputs

    def submitted_value(self, interaction: disnake.ModalInteraction, name: str, default: str = "") -> str:
        values = getattr(interaction, "text_values", {}) or {}
        if name in values:
            return str(values.get(name) or "").strip()
        field = getattr(self, name, None)
        custom_id = getattr(field, "custom_id", None)
        if custom_id in values:
            return str(values.get(custom_id) or "").strip()
        return str(getattr(field, "value", default) or default).strip()

    def _sync_submitted_values(self, interaction: disnake.ModalInteraction) -> None:
        values = getattr(interaction, "text_values", {}) or {}
        if not values:
            return

        for field in self._iter_text_inputs():
            custom_id = getattr(field, "custom_id", None)
            if custom_id in values:
                field.value = values[custom_id]

    def _iter_text_inputs(self) -> List[disnake.ui.TextInput]:
        fields: List[disnake.ui.TextInput] = []
        seen = set()
        for value in self.__dict__.values():
            if isinstance(value, disnake.ui.TextInput) and id(value) not in seen:
                fields.append(value)
                seen.add(id(value))
        return fields

    async def callback(self, interaction: disnake.ModalInteraction) -> None:
        self._sync_submitted_values(interaction)
        submit = getattr(self, "on_submit", None)
        if submit is not None:
            await submit(interaction)
