"""Сборка бота: роутер, меню, запуск."""

import asyncio
import logging
from functools import partial

from aiogram import Bot, Dispatcher, F, Router
from aiogram.filters import Command

from .deps import BotDeps
from .handlers import (
    handle_admin_applications,
    handle_admin_clients,
    handle_callback,
    handle_clear,
    handle_file,
    handle_files,
    handle_help,
    handle_instrumenty,
    handle_menu,
    handle_menu_callback,
    handle_start,
    handle_status,
    handle_tasks,
    handle_text,
)
from .menu import BOT_COMMANDS

logger = logging.getLogger(__name__)


class TGBot:
    """TG-бот: меню, обработчики, подтверждения."""

    def __init__(
        self,
        telegram_config,
        orchestrator,
        registry,
        applications,
        audit,
        tool_router,
        ws_hub,
    ):
        self._config = telegram_config
        self._bot = Bot(token=telegram_config.telegram.bot_token)
        self._deps = BotDeps(
            bot=self._bot,
            config=telegram_config,
            orchestrator=orchestrator,
            registry=registry,
            applications=applications,
            tool_router=tool_router,
            ws_hub=ws_hub,
            audit=audit,
        )
        self._dp = Dispatcher()
        self._router = Router()
        self._register_handlers()

    @property
    def bot(self) -> Bot:
        """Экземпляр aiogram Bot (для планировщика и др.)."""
        return self._bot

    def _register_handlers(self) -> None:
        deps = self._deps
        self._dp.include_router(self._router)

        self._router.message.register(
            partial(_run, handle_start, deps), Command("start")
        )
        self._router.message.register(
            partial(_run, handle_menu, deps), Command("menu")
        )
        self._router.message.register(
            partial(_run, handle_help, deps), Command("help")
        )
        self._router.message.register(
            partial(_run, handle_instrumenty, deps), Command("instrumenty")
        )
        self._router.message.register(
            partial(_run, handle_status, deps), Command("status")
        )
        self._router.message.register(
            partial(_run, handle_files, deps), Command("files")
        )
        self._router.message.register(
            partial(_run, handle_tasks, deps), Command("tasks")
        )
        self._router.message.register(
            partial(_run, handle_clear, deps), Command("clear")
        )
        self._router.message.register(
            partial(_run, handle_admin_clients, deps), Command("admin_clients")
        )
        self._router.message.register(
            partial(_run, handle_admin_applications, deps), Command("admin_applications")
        )
        self._router.callback_query.register(
            partial(_run_cb, handle_menu_callback, deps),
            F.data.startswith("menu:"),
        )
        self._router.callback_query.register(
            partial(_run_cb, handle_callback, deps),
            F.data.startswith("confirm:") | F.data.startswith("cancel:")
            | F.data.startswith("approve_app:") | F.data.startswith("reject_app:"),
        )
        self._router.message.register(
            partial(_run, handle_text, deps), F.text
        )
        self._router.message.register(
            partial(_run, handle_file, deps), F.document | F.photo
        )

    async def _set_commands(self) -> None:
        """Установить меню команд в TG."""
        try:
            await self._bot.set_my_commands(BOT_COMMANDS)
            logger.info("Меню команд установлено")
        except Exception as e:
            logger.warning("Не удалось установить меню команд: %s", e)

    async def start_polling(self) -> None:
        """Запуск polling и установка меню.

        При сбое сети/DNS (api.telegram.org) не падаем — ждём и повторяем, чтобы
        не завершать весь процесс (uvicorn, планировщик) из-за asyncio.gather.
        """
        backoff_sec = 5.0
        max_backoff_sec = 120.0
        while True:
            try:
                await self._set_commands()
                await self._dp.start_polling(self._bot)
                return
            except asyncio.CancelledError:
                raise
            except Exception as e:
                logger.warning(
                    "Telegram недоступен (%s: %s). Повтор через %.0f с.",
                    type(e).__name__,
                    e,
                    backoff_sec,
                )
                await asyncio.sleep(backoff_sec)
                backoff_sec = min(max_backoff_sec, backoff_sec * 1.5)


async def _run(handler, deps, message):
    await handler(message, deps)


async def _run_cb(handler, deps, callback):
    await handler(callback, deps)
