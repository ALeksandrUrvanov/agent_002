"""Базовый класс серверного описания инструмента (схема + метаданные для LLM и роутера)."""

from __future__ import annotations

import copy
from typing import ClassVar, Literal

from pydantic import BaseModel


class ToolArgs(BaseModel):
    """Базовая модель аргументов инструмента."""

    model_config = {"extra": "ignore"}


class ServerTool:
    """Метаданные инструмента на стороне сервера: схема для LLM и флаги маршрутизации."""

    name: ClassVar[str]
    description: ClassVar[str]
    args_model: ClassVar[type[ToolArgs]]

    # Нужно ли подтверждение пользователя через Telegram
    requires_confirmation: ClassVar[bool] = False

    # "client"    — выполняется на Windows-клиенте через WS
    # "server"    — выполняется на сервере (планировщик)
    # "composite" — серверная оркестрация нескольких клиентских вызовов (delete_paths)
    execution_target: ClassVar[Literal["client", "server", "composite"]] = "client"

    @classmethod
    def openai_schema(cls) -> dict:
        """Схема инструмента в формате OpenAI function-calling."""
        schema = _clean_schema(cls.args_model.model_json_schema())
        return {
            "type": "function",
            "function": {
                "name": cls.name,
                "description": cls.description,
                "parameters": schema,
            },
        }


# ---------------------------------------------------------------------------
# Helpers для чистки Pydantic v2 JSON Schema под формат OpenAI
# ---------------------------------------------------------------------------

_STRIP_KEYS = frozenset({"title", "default"})


def _clean_prop(prop: dict) -> dict:
    """Убрать служебные ключи и упростить anyOf[T, null] → T."""
    prop = {k: v for k, v in prop.items() if k not in _STRIP_KEYS}

    if "anyOf" in prop:
        non_null = [s for s in prop["anyOf"] if s != {"type": "null"}]
        if len(non_null) == 1:
            description = prop.get("description")
            prop = _clean_prop(dict(non_null[0]))
            if description:
                prop["description"] = description
            return prop

    if "items" in prop:
        prop["items"] = _clean_prop(prop["items"])
    if "properties" in prop:
        prop["properties"] = {k: _clean_prop(v) for k, v in prop["properties"].items()}
    return prop


def _clean_schema(schema: dict) -> dict:
    """Подготовить Pydantic JSON Schema для OpenAI: убрать $defs, title, упростить nullable."""
    schema = copy.deepcopy(schema)
    schema.pop("$defs", None)
    schema.pop("title", None)
    if "properties" in schema:
        schema["properties"] = {k: _clean_prop(v) for k, v in schema["properties"].items()}
    return schema
