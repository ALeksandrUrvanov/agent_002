"""Реестр серверных описаний инструментов."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .base import ServerTool


class ServerToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, type[ServerTool]] = {}

    def register(self, tool_cls: type[ServerTool]) -> None:
        self._tools[tool_cls.name] = tool_cls

    def get(self, name: str) -> type[ServerTool] | None:
        return self._tools.get(name)

    def get_schemas(self, names: list[str] | None = None) -> list[dict]:
        """Схемы для OpenAI. names=None → все инструменты."""
        if names is None:
            return [cls.openai_schema() for cls in self._tools.values()]
        name_set = set(names)
        return [cls.openai_schema() for name, cls in self._tools.items() if name in name_set]

    def names(self) -> list[str]:
        return list(self._tools.keys())
