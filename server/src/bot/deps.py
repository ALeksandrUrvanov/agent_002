"""Зависимости бота для обработчиков."""

from collections import defaultdict
from typing import Any

from aiogram import Bot


class BotDeps:
    """Ссылки на серверные компоненты."""

    __slots__ = (
        "bot",
        "config",
        "orchestrator",
        "registry",
        "applications",
        "tool_router",
        "ws_hub",
        "audit",
        "awaiting_application",
        "rate_limit",
    )

    def __init__(
        self,
        bot: Bot,
        config: Any,
        orchestrator: Any,
        registry: Any,
        applications: Any,
        tool_router: Any,
        ws_hub: Any,
        audit: Any,
    ):
        self.bot = bot
        self.config = config
        self.orchestrator = orchestrator
        self.registry = registry
        self.applications = applications
        self.tool_router = tool_router
        self.ws_hub = ws_hub
        self.audit = audit
        self.awaiting_application: set[int] = set()
        self.rate_limit: dict[int, list[float]] = defaultdict(list)
