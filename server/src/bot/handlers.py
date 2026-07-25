"""Обработчики команд и сообщений TG-бота."""

import asyncio
import json
import logging
import time
from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from aiogram.exceptions import TelegramBadRequest, TelegramNetworkError
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from aiogram.types import BotCommandScopeChat

_MSK = ZoneInfo("Europe/Moscow")


def _to_local(dt: datetime, tz_name: str | None) -> datetime:
    """Конвертировать naive UTC datetime в локальное время клиента."""
    try:
        tz = ZoneInfo(tz_name) if tz_name else _MSK
    except ZoneInfoNotFoundError:
        tz = _MSK
    return dt.replace(tzinfo=timezone.utc).astimezone(tz)

from ..orchestration.cron_humanize import cron_dow_is_weekdays
from ..orchestration.renderers import format_size
from .deps import BotDeps
from .menu import get_commands, get_menu_keyboard, instruction_text, tools_text

logger = logging.getLogger(__name__)

MAX_MESSAGES_PER_MINUTE = 20
TELEGRAM_MESSAGE_MAX_LENGTH = 4096
TELEGRAM_REQUEST_TIMEOUT_SEC = 90
MAX_CHUNKS_PER_REPLY = 12


def _is_admin(deps: BotDeps, user_id: int) -> bool:
    return user_id in (deps.config.telegram.admin_ids or [])


def _check_rate_limit(deps: BotDeps, user_id: int) -> bool:
    now = time.time()
    deps.rate_limit[user_id] = [t for t in deps.rate_limit[user_id] if now - t < 60]
    if len(deps.rate_limit[user_id]) >= MAX_MESSAGES_PER_MINUTE:
        return False
    deps.rate_limit[user_id].append(now)
    return True


async def _send_long_message(deps: BotDeps, message: Message, text: str) -> None:
    chunks = [
        text[i : i + TELEGRAM_MESSAGE_MAX_LENGTH]
        for i in range(0, len(text), TELEGRAM_MESSAGE_MAX_LENGTH)
    ]
    if len(chunks) > MAX_CHUNKS_PER_REPLY:
        chunks = chunks[:MAX_CHUNKS_PER_REPLY]
        chunks[-1] += "\n\n... ответ сокращён. Уточните запрос для более точного результата."

    for chunk in chunks:
        sent = False
        for attempt in range(3):
            try:
                await message.answer(chunk, request_timeout=TELEGRAM_REQUEST_TIMEOUT_SEC)
                sent = True
                break
            except TelegramNetworkError as e:
                logger.warning("send chunk timeout attempt %d/3: %s", attempt + 1, e)
                await asyncio.sleep(1.5 * (attempt + 1))
            except (OSError, RuntimeError, ValueError) as e:
                logger.warning("send chunk error attempt %d/3: %s", attempt + 1, e)
                await asyncio.sleep(1.0 * (attempt + 1))
        if not sent:
            logger.error("Failed to send chunk after retries")
            break


async def _safe_answer_message(
    message: Message,
    text: str,
    *,
    reply_markup: InlineKeyboardMarkup | None = None,
) -> None:
    """Надежная отправка короткого сообщения в Telegram с ретраями."""
    for attempt in range(3):
        try:
            if reply_markup is None:
                await message.answer(text, request_timeout=TELEGRAM_REQUEST_TIMEOUT_SEC)
            else:
                await message.answer(
                    text,
                    reply_markup=reply_markup,
                    request_timeout=TELEGRAM_REQUEST_TIMEOUT_SEC,
                )
            return
        except TelegramNetworkError as e:
            logger.warning("send message timeout attempt %d/3: %s", attempt + 1, e)
            await asyncio.sleep(1.2 * (attempt + 1))
        except (OSError, RuntimeError, ValueError) as e:
            logger.warning("send message error attempt %d/3: %s", attempt + 1, e)
            await asyncio.sleep(1.0 * (attempt + 1))
    logger.error("Failed to send message after retries")


async def _safe_callback_answer(callback: CallbackQuery, text: str | None = None, show_alert: bool = False) -> None:
    """Безопасный ответ на callback query (игнор просроченных callback)."""
    for attempt in range(2):
        try:
            if text is None:
                await callback.answer()
            else:
                await callback.answer(text, show_alert=show_alert)
            return
        except TelegramBadRequest as e:
            msg = str(e).casefold()
            if "query is too old" in msg or "query id is invalid" in msg:
                logger.debug("Ignore stale callback answer: %s", e)
                return
            raise
        except TelegramNetworkError as e:
            # Callback answer не критичен для бизнес-логики: при сетевом таймауте
            # не роняем обработчик update.
            logger.warning("callback answer network error attempt %d/2: %s", attempt + 1, e)
            if attempt == 1:
                return
            await asyncio.sleep(0.4)
        except (OSError, RuntimeError, ValueError) as e:
            logger.warning("callback answer error attempt %d/2: %s", attempt + 1, e)
            if attempt == 1:
                return
            await asyncio.sleep(0.3)


REGISTRATION_PROMPT = (
    "Для регистрации отправьте данные в трёх строках:\n"
    "1) Фамилия\n2) Имя\n3) Отдел\n\n"
    "Пример:\nИванов\nИван\nОтдел продаж"
)


async def handle_start(message: Message, deps: BotDeps) -> None:
    user_id = message.from_user.id if message.from_user else 0
    chat_id = message.chat.id if message.chat else 0
    is_admin = _is_admin(deps, user_id)
    try:
        await deps.bot.set_my_commands(
            commands=get_commands(is_admin),
            scope=BotCommandScopeChat(chat_id=chat_id),
        )
    except (OSError, RuntimeError, ValueError) as e:
        logger.warning("set_my_commands: %s", e)
    record = await deps.registry.get_by_tg_id(user_id)
    if record:
        await _safe_answer_message(
            message,
            f"Вы уже зарегистрированы, как {record.display_name}. "
            "Можете писать запросы к файлам на вашем ПК."
        )
        await _safe_answer_message(message, "Меню:", reply_markup=get_menu_keyboard(is_admin))
        return
    deps.awaiting_application.add(user_id)
    await _safe_answer_message(message, "Добро пожаловать! " + REGISTRATION_PROMPT)


async def handle_help(message: Message, deps: BotDeps) -> None:
    await message.answer(instruction_text())


async def handle_instrumenty(message: Message, deps: BotDeps) -> None:
    await message.answer(tools_text())


async def handle_status(message: Message, deps: BotDeps) -> None:
    user_id = message.from_user.id if message.from_user else 0
    text = await _get_menu_response(deps, user_id, "status")
    await message.answer(text or "Недоступно")


async def handle_files(message: Message, deps: BotDeps) -> None:
    user_id = message.from_user.id if message.from_user else 0
    text = await _get_menu_response(deps, user_id, "files")
    if text:
        await _send_long_message(deps, message, text)


async def handle_tasks(message: Message, deps: BotDeps) -> None:
    user_id = message.from_user.id if message.from_user else 0
    text = await _get_menu_response(deps, user_id, "tasks")
    if text:
        await _send_long_message(deps, message, text)


async def handle_clear(message: Message, deps: BotDeps) -> None:
    user_id = message.from_user.id if message.from_user else 0
    await deps.orchestrator.clear_history(user_id)
    await message.answer("История очищена.")


async def handle_menu(message: Message, deps: BotDeps) -> None:
    """Показать меню кнопками (разное для пользователя и админа)."""
    user_id = message.from_user.id if message.from_user else 0
    is_admin = _is_admin(deps, user_id)
    await message.answer("Меню:", reply_markup=get_menu_keyboard(is_admin))


def _fmt_dt_short(value: str) -> str:
    """Преобразовать ISO datetime в короткий формат для Telegram."""
    try:
        dt = datetime.fromisoformat(value)
        return dt.strftime("%d.%m.%Y %H:%M")
    except (TypeError, ValueError):
        return value


def _schedule_prefix(task_type: str, cron_expr: str) -> str:
    t = (task_type or "").strip().lower()
    cron = (cron_expr or "").strip()
    if t == "once":
        return "Разово"
    if t == "cron":
        if cron:
            parts = cron.split()
            if len(parts) == 5:
                m, h, dom, mon, dow = parts
                if dom == "*" and mon == "*" and dow == "*":
                    return "Ежедневно"
                if cron_dow_is_weekdays(dow):
                    return "По будням"
                if dow != "*":
                    return "Еженедельно"
        return "Регулярно"
    return ""


async def _get_menu_response(deps: BotDeps, user_id: int, action: str) -> str | None:
    """Текст ответа для пункта меню. None если действие недоступно или ошибка."""
    if action == "status":
        record = await deps.registry.get_by_tg_id(user_id)
        if not record:
            return "Вы не зарегистрированы. Используйте /start"
        if deps.ws_hub.is_online(record.client_id):
            tz_name = deps.ws_hub.get_client_timezone(record.client_id)
            if record.last_seen:
                last = _to_local(record.last_seen, tz_name).strftime("%d.%m.%Y %H:%M")
            else:
                last = "—"
            return f"Ваш компьютер подключён (онлайн с {last})"
        return "Ваш компьютер не подключён"
    if action == "help":
        return instruction_text()
    if action == "instrumenty":
        return tools_text()
    if action == "clear":
        await deps.orchestrator.clear_history(user_id)
        return "История очищена."
    if action == "files":
        record = await deps.registry.get_by_tg_id(user_id)
        if not record:
            return "Вы не зарегистрированы. Используйте /start"
        if not deps.ws_hub.is_online(record.client_id):
            return "Компьютер не подключён"
        try:
            result = await deps.tool_router.execute(
                record.client_id, user_id, "list_folder", {"path": ""}
            )
            if "error" in result:
                return f"Ошибка: {result['error']}"
            content = result.get("content") or []
            raw_text = content[0].get("text", "") if content and isinstance(content[0], dict) else ""
            try:
                data = json.loads(raw_text)
                roots = data.get("items") or []
                if not roots:
                    return "Папки не найдены"
                lines = ["📂 Мои папки:\n"]
                for root in roots:
                    root_name = root.get("name", "?")
                    root_size = format_size(root.get("total_size", 0))
                    lines.append(f"📁 {root_name}  ({root_size})")
                    # Получаем содержимое первого уровня
                    try:
                        sub = await deps.tool_router.execute(
                            record.client_id, user_id, "list_folder", {"path": root_name, "depth": 1}
                        )
                        sub_content = sub.get("content") or []
                        sub_text = sub_content[0].get("text", "") if sub_content else ""
                        sub_items = json.loads(sub_text).get("items") or []
                        limit = 15
                        for item in sub_items[:limit]:
                            name = item.get("name", "?")
                            if item.get("type") == "dir":
                                count = item.get("items_count", 0)
                                sz = format_size(item.get("total_size", 0))
                                lines.append(f"  ├─ 📁 {name}  ({count} эл., {sz})")
                            else:
                                sz = format_size(item.get("size", 0))
                                lines.append(f"  ├─ 📄 {name}  ({sz})")
                        if len(sub_items) > limit:
                            lines.append(f"  └─ ... ещё {len(sub_items) - limit} объектов")
                    except (OSError, RuntimeError, ValueError, TypeError, KeyError, json.JSONDecodeError):
                        pass
                    lines.append("")
                return "\n".join(lines).rstrip()
            except (json.JSONDecodeError, TypeError):
                return raw_text or str(result)
        except (OSError, RuntimeError, ValueError, TypeError, KeyError) as e:
            logger.exception("menu files: %s", e)
            return f"Ошибка: {e!s}"
    if action == "tasks":
        record = await deps.registry.get_by_tg_id(user_id)
        if not record:
            return "Вы не зарегистрированы. Используйте /start"
        try:
            result = await deps.tool_router.execute(
                record.client_id, user_id, "list_scheduled_tasks", {"include_inactive": True, "limit": 30}
            )
            if "error" in result:
                return f"Ошибка: {result['error']}"
            content = result.get("content") or []
            raw_text = content[0].get("text", "") if content and isinstance(content[0], dict) else ""
            try:
                tasks = json.loads(raw_text)
                if not tasks:
                    return "Запланированных задач нет"
                def _sort_key(item: dict) -> tuple[int, str]:
                    value = str(item.get("next_run") or item.get("run_at") or "").strip()
                    if not value:
                        return (1, "9999-12-31T23:59:59")
                    try:
                        dt = datetime.fromisoformat(value)
                        return (0, dt.isoformat())
                    except (TypeError, ValueError):
                        return (1, value)

                tasks_sorted = sorted(tasks, key=_sort_key)
                active_tasks = [t for t in tasks_sorted if str(t.get("status", "")).strip().lower() == "active"]
                history_tasks = [t for t in tasks_sorted if str(t.get("status", "")).strip().lower() != "active"]

                lines = ["Задачи:"]
                if active_tasks:
                    lines.append("")
                    for idx, t in enumerate(active_tasks, start=1):
                        prompt = str(t.get("action_prompt", "") or "").strip()
                        status = str(t.get("status", "?") or "?")
                        task_type = str(t.get("task_type", "") or "")
                        cron_expr = str(t.get("cron_expr", "") or "").strip()
                        next_run_raw = t.get("next_run") or t.get("run_at") or "—"
                        next_run = _fmt_dt_short(next_run_raw) if isinstance(next_run_raw, str) else str(next_run_raw)
                        prefix = _schedule_prefix(task_type, cron_expr)
                        title = f"{prefix} {prompt}".strip() if prefix else prompt
                        lines.append(
                            f"{idx}. [{status}] {title}\n"
                            f"   Следующий запуск: {next_run}"
                        )
                else:
                    lines.append("\nАктивных задач нет.")

                if history_tasks:
                    lines.append("\nНедавние:")
                    for t in history_tasks[:10]:
                        prompt = str(t.get("action_prompt", "") or "").strip()
                        status = str(t.get("status", "?") or "?")
                        last_run_raw = t.get("last_run") or t.get("run_at") or "—"
                        last_run = _fmt_dt_short(last_run_raw) if isinstance(last_run_raw, str) else str(last_run_raw)
                        lines.append(f"- [{status}] {prompt}\n  Последний запуск: {last_run}")

                return "\n".join(lines)
            except (json.JSONDecodeError, TypeError):
                return raw_text or "Запланированных задач нет"
        except (OSError, RuntimeError, ValueError, TypeError, KeyError) as e:
            logger.exception("menu tasks: %s", e)
            return f"Ошибка: {e!s}"
    if action == "admin_clients":
        if not _is_admin(deps, user_id):
            return "Доступ запрещён"
        clients = await deps.registry.list_clients()
        lines = ["ID | Фамилия | Имя | Отдел | TG ID | Статус | Последний раз"]
        for c in clients:
            tz_name = deps.ws_hub.get_client_timezone(c.client_id)
            last = _to_local(c.last_seen, tz_name).strftime("%d.%m %H:%M") if c.last_seen else "—"
            dept = c.department or "—"
            lines.append(f"{c.client_id} | {c.surname} | {c.name} | {dept} | {c.tg_user_id} | {c.status} | {last}")
        return "\n".join(lines) or "Нет клиентов"
    if action == "admin_applications":
        if not _is_admin(deps, user_id):
            return "Доступ запрещён"
        pending = await deps.applications.list_pending()
        if not pending:
            return "Нет заявок на одобрение."
        lines = [f"Заявок на одобрение: {len(pending)}"]
        for a in pending:
            lines.append(f"{a.application_id}: {a.surname} {a.name}, {a.department} (TG {a.tg_user_id})")
        return "\n".join(lines)
    return None


async def handle_menu_callback(callback: CallbackQuery, deps: BotDeps) -> None:
    """Обработка нажатия кнопки меню."""
    data = callback.data or ""
    if not data.startswith("menu:"):
        await _safe_callback_answer(callback)
        return
    user_id = callback.from_user.id if callback.from_user else 0
    action = data.removeprefix("menu:")
    text = await _get_menu_response(deps, user_id, action)
    if text is None:
        await _safe_callback_answer(callback, "Недоступно", show_alert=True)
        return
    if len(text) > TELEGRAM_MESSAGE_MAX_LENGTH:
        await _safe_callback_answer(callback)
        for i in range(0, len(text), TELEGRAM_MESSAGE_MAX_LENGTH):
            chunk = text[i : i + TELEGRAM_MESSAGE_MAX_LENGTH]
            await callback.message.answer(chunk)
    else:
        await _safe_callback_answer(callback)
        await callback.message.answer(text)


async def handle_admin_clients(message: Message, deps: BotDeps) -> None:
    user_id = message.from_user.id if message.from_user else 0
    text = await _get_menu_response(deps, user_id, "admin_clients")
    if text:
        await _send_long_message(deps, message, text)


async def handle_admin_applications(message: Message, deps: BotDeps) -> None:
    user_id = message.from_user.id if message.from_user else 0
    if not _is_admin(deps, user_id):
        await message.answer("Доступ запрещён")
        return
    pending = await deps.applications.list_pending()
    if not pending:
        await message.answer("Нет заявок на одобрение.")
        return

    # Telegram позволяет до ~100 кнопок, но разбиваем на страницы по 20 заявок
    page_size = 20
    for page_start in range(0, len(pending), page_size):
        chunk = pending[page_start: page_start + page_size]
        lines = [f"Заявки на одобрение ({len(pending)} шт.):\n"]
        rows = []
        for i, a in enumerate(chunk, start=page_start + 1):
            dept = a.department or "—"
            username_part = f" {a.tg_username}" if a.tg_username else ""
            lines.append(f"{i}. [{a.application_id}] {a.surname} {a.name} — {dept} (TG {a.tg_user_id}{username_part})")
            rows.append([
                InlineKeyboardButton(
                    text=f"✅ {i}. {a.surname} {a.name}"[:40],
                    callback_data=f"approve_app:{a.application_id}",
                ),
                InlineKeyboardButton(
                    text="❌",
                    callback_data=f"reject_app:{a.application_id}",
                ),
            ])
        await message.answer("\n".join(lines), reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))



async def handle_text(message: Message, deps: BotDeps) -> None:
    user_id = message.from_user.id if message.from_user else 0
    text = (message.text or "").strip()
    if not text:
        return

    if user_id in deps.awaiting_application:
        deps.awaiting_application.discard(user_id)
        lines = [ln.strip() for ln in text.split("\n") if ln.strip()][:3]
        surname = lines[0] if len(lines) > 0 else ""
        name = lines[1] if len(lines) > 1 else ""
        department = lines[2] if len(lines) > 2 else ""
        if not surname or not name:
            await message.answer("Укажите фамилию, имя и отдел (каждое с новой строки). " + REGISTRATION_PROMPT)
            deps.awaiting_application.add(user_id)
            return
        try:
            tg_username = f"@{message.from_user.username}" if message.from_user and message.from_user.username else ""
            app = await deps.applications.add(user_id, tg_username, surname, name, department)
            username_part = f" {tg_username}" if tg_username else ""
            admin_text = (
                f"Новая заявка {app.application_id}\n"
                f"Фамилия: {app.surname}\nИмя: {app.name}\nОтдел: {app.department}\n"
                f"TG: {user_id}{username_part}"
            )
            keyboard = InlineKeyboardMarkup(inline_keyboard=[
                [
                    InlineKeyboardButton(text="Одобрить", callback_data=f"approve_app:{app.application_id}"),
                    InlineKeyboardButton(text="Отклонить", callback_data=f"reject_app:{app.application_id}"),
                ],
            ])
            admin_ids = deps.config.telegram.admin_ids or []
            for admin_id in admin_ids:
                try:
                    await deps.bot.send_message(admin_id, admin_text, reply_markup=keyboard)
                except (OSError, ConnectionError, RuntimeError) as e:
                    logger.warning("Notify admin %s: %s", admin_id, e)
            await message.answer(
                "Заявка отправлена. Ожидайте одобрения администратора. "
                "Вам придёт сообщение с токеном для настройки."
            )
        except (OSError, RuntimeError, ValueError, TypeError, KeyError) as e:
            logger.exception("application add: %s", e)
            await message.answer("Ошибка при отправке заявки. Попробуйте /start снова.")
        return

    if not _check_rate_limit(deps, user_id):
        await message.answer("Слишком много сообщений. Подождите минуту.")
        return

    record = await deps.registry.get_by_tg_id(user_id)
    if not record:
        await message.answer("Вы не зарегистрированы. Используйте /start")
        return

    try:
        try:
            await deps.bot.send_chat_action(message.chat.id, "typing")
        except TelegramNetworkError as e:
            # Не роняем обработку запроса, если временно недоступен Telegram API.
            logger.warning("send_chat_action network error: %s", e)
        except (OSError, RuntimeError, ValueError) as e:
            logger.warning("send_chat_action error: %s", e)
        result = await deps.orchestrator.handle_message(user_id, text)
    except (OSError, RuntimeError, ValueError, TypeError, KeyError) as e:
        logger.exception("handle_message: %s", e)
        await message.answer(f"Ошибка: {e!s}")
        return

    if isinstance(result, dict) and result.get("type") == "confirmation":
        preview = result.get("preview", "")
        action_id = result.get("action_id", "")
        keyboard = InlineKeyboardMarkup(inline_keyboard=[
            [
                InlineKeyboardButton(text="Подтвердить", callback_data=f"confirm:{action_id}"),
                InlineKeyboardButton(text="Отменить", callback_data=f"cancel:{action_id}"),
            ],
        ])
        sent = False
        for attempt in range(3):
            try:
                await message.answer(preview, reply_markup=keyboard, request_timeout=TELEGRAM_REQUEST_TIMEOUT_SEC)
                sent = True
                break
            except TelegramNetworkError as e:
                logger.warning("send confirmation timeout attempt %d/3: %s", attempt + 1, e)
                await asyncio.sleep(1.2 * (attempt + 1))
            except (OSError, RuntimeError, ValueError) as e:
                logger.warning("send confirmation error attempt %d/3: %s", attempt + 1, e)
                await asyncio.sleep(1.0 * (attempt + 1))
        if not sent:
            # Не роняем update: действие уже создано и будет переиспользовано при повторе команды.
            logger.error("Failed to send confirmation preview after retries")
        return

    if isinstance(result, str):
        await _send_long_message(deps, message, result)
    else:
        await message.answer(str(result))


async def handle_callback(callback: CallbackQuery, deps: BotDeps) -> None:
    data = callback.data or ""
    user_id = callback.from_user.id if callback.from_user else 0

    if data.startswith("approve_app:"):
        app_id = data.removeprefix("approve_app:")
        if not _is_admin(deps, user_id):
            await _safe_callback_answer(callback, "Доступ запрещён", show_alert=True)
            return
        app = await deps.applications.get(app_id)
        if not app or app.status != "pending":
            await _safe_callback_answer(callback, "Заявка уже обработана", show_alert=True)
            return
        await _safe_callback_answer(callback)
        try:
            token_len = getattr(deps.config.security, "token_length", 32) or 32  # deps.config is now full ServerConfig
            rec, token = await deps.applications.approve(
                app_id, deps.registry, token_length=token_len
            )
            try:
                await deps.bot.send_message(
                    app.tg_user_id,
                    f"Заявка одобрена. Вы зарегистрированы как {rec.display_name}.\n\n"
                    f"Токен для клиента (вставьте в config.yaml):\n\n`{token}`",
                    parse_mode="Markdown",
                )
                await deps.bot.send_message(
                    app.tg_user_id, "Меню:", reply_markup=get_menu_keyboard(False)
                )
                try:
                    await deps.bot.set_my_commands(
                        commands=get_commands(False),
                        scope=BotCommandScopeChat(chat_id=app.tg_user_id),
                    )
                except (OSError, RuntimeError):
                    pass
            except (OSError, ConnectionError, RuntimeError) as e:
                logger.warning("Send token to applicant %s: %s", app.tg_user_id, e)
            if deps.audit:
                await deps.audit.log("CLIENT_REGISTERED", rec.client_id, app.tg_user_id)
            await callback.message.edit_text(
                callback.message.text + "\n\n[Одобрено. Токен отправлен клиенту.]",
                reply_markup=None,
            )
        except (OSError, RuntimeError, ValueError, TypeError, KeyError) as e:
            logger.exception("approve_app: %s", e)
            await _safe_callback_answer(callback, f"Ошибка: {e!s}", show_alert=True)
        return

    if data.startswith("reject_app:"):
        app_id = data.removeprefix("reject_app:")
        if not _is_admin(deps, user_id):
            await _safe_callback_answer(callback, "Доступ запрещён", show_alert=True)
            return
        await _safe_callback_answer(callback)
        app = await deps.applications.get(app_id)
        await deps.applications.reject(app_id)
        if app:
            rejected_count = await deps.applications.count_rejected_for_user(app.tg_user_id)
            if rejected_count >= 2:
                reject_text = (
                    "Ваша заявка на регистрацию повторно отклонена администратором.\n"
                    "Пожалуйста, свяжитесь с администратором: @aleksandr_urvanov"
                )
            else:
                reject_text = (
                    "Ваша заявка на регистрацию отклонена администратором.\n"
                    "Проверьте корректность данных и отправьте /start снова."
                )
            try:
                await deps.bot.send_message(
                    app.tg_user_id,
                    reject_text,
                )
            except (OSError, ConnectionError, RuntimeError) as e:
                logger.warning("Notify applicant about rejection %s: %s", app.tg_user_id, e)
        try:
            await callback.message.edit_text(
                callback.message.text + "\n\n[Отклонено.]",
                reply_markup=None,
            )
        except (OSError, RuntimeError):
            pass
        return

    if data.startswith("confirm:"):
        action_id = data.removeprefix("confirm:")
        confirmed = True
    elif data.startswith("cancel:"):
        action_id = data.removeprefix("cancel:")
        confirmed = False
    else:
        await _safe_callback_answer(callback)
        return

    # Подтверждаем callback сразу, чтобы не ловить timeout при долгой обработке.
    await _safe_callback_answer(callback)
    try:
        result = await deps.orchestrator.handle_confirmation(user_id, action_id, confirmed)
    except (OSError, RuntimeError, ValueError, TypeError, KeyError) as e:
        logger.exception("handle_confirmation: %s", e)
        result = f"Ошибка: {e!s}"

    try:
        await callback.message.edit_text(result, reply_markup=None)
    except TelegramBadRequest as e:
        # Если текст/markup уже такой же, не считаем это ошибкой.
        if "message is not modified" in str(e).casefold():
            return
        await callback.message.answer(result)
    except (OSError, RuntimeError):
        await callback.message.answer(result)


async def handle_file(message: Message, deps: BotDeps) -> None:
    await message.answer(
        "Я работаю с файлами на ВАШЕМ компьютере. "
        "Укажите путь к файлу, например: «прочитай Work/report.xlsx»"
    )
