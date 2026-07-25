"""MCP-обработчик: маршрутизация запросов к реестру инструментов."""

import json
import logging
from typing import Any

from pydantic import ValidationError

from .tools.registry import ToolRegistry

logger = logging.getLogger(__name__)


class MCPHandler:
    def __init__(self, registry: ToolRegistry) -> None:
        self._registry = registry

    def handle(self, request: dict[str, Any]) -> dict[str, Any]:
        params = request.get("params") or {}
        name = params.get("name") or request.get("name")
        raw_args = params.get("arguments") or {}

        if not name:
            return {"content": [{"type": "text", "text": "Missing tool name"}]}

        tool = self._registry.get(name)
        if not tool:
            return {"content": [{"type": "text", "text": f"Unknown tool: {name}"}]}

        args = dict(raw_args) if isinstance(raw_args, dict) else {}
        # Нормализация: некоторые модели передают 'name' вместо 'path'
        if "name" in args and "path" not in args:
            args["path"] = args.pop("name")

        try:
            validated = tool.args_model(**args)
        except ValidationError as e:
            return {"content": [{"type": "text", "text": f"Invalid arguments: {e}"}]}

        try:
            result = tool.execute(**validated.model_dump())
        except Exception as e:
            logger.exception("Tool %s error: %s", name, e)
            return {"content": [{"type": "text", "text": f"Error: {e!s}"}]}

        if isinstance(result, dict) and "content" in result:
            return result
        return {"content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}]}
