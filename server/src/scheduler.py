"""Планировщик: cron и разовые задачи."""

import asyncio
import json
import logging
import re
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from croniter import croniter

from .config import get_config
from .db import get_connection, next_id_counter
from .models import ScheduledTask

logger = logging.getLogger(__name__)


def _row_to_task(row) -> ScheduledTask:
    tools = json.loads(row["allowed_tools"]) if row["allowed_tools"] else []
    return ScheduledTask(
        task_id=row["task_id"],
        client_id=row["client_id"],
        tg_user_id=row["tg_user_id"],
        task_type=row["task_type"],
        cron_expr=row["cron_expr"],
        run_at=datetime.fromisoformat(row["run_at"]) if row["run_at"] else None,
        action_prompt=row["action_prompt"],
        allowed_tools=tools,
        status=row["status"],
        created_at=datetime.fromisoformat(row["created_at"]),
        last_run=datetime.fromisoformat(row["last_run"]) if row["last_run"] else None,
        next_run=datetime.fromisoformat(row["next_run"]) if row["next_run"] else None,
    )


class Scheduler:
    def __init__(self, db_path: str, audit: Any = None):
        self._db_path = db_path
        self._audit = audit
        self.tasks: dict[str, ScheduledTask] = {}
        self._lock = asyncio.Lock()
        self._orchestrator: Any = None
        self._ws_hub: Any = None
        self._confirmation: Any = None
        self._telegram_bot: Any = None
        self._running = False
        self._running_task_ids: set[str] = set()
        config = get_config()
        self._check_interval = (config.scheduler.check_interval_seconds if config else 60)
        # Секундный тик внутри минуты — опрос due-задач.
        self._tick_seconds = 1.0
        sch = config.scheduler if config else None
        # Раньше было 1 с: первый запуск только с :SS=01. При 0 — как только часы перешли на нужную минуту.
        self._start_offset_seconds = float(sch.start_offset_seconds if sch else 0.0)
        self._due_delta_seconds = float(sch.due_grace_seconds if sch else 2.0)
        self._default_timezone = (config.timezone if config else "Europe/Moscow").strip() or "Europe/Moscow"
        self._allowed_tools = list(config.scheduler.allowed_tools_in_schedule) if config else [
            "list_folder", "find_files", "find_folders", "search_in_files", "read_file",
            "create_folder", "write_note", "move_file", "move_folder", "copy_file", "copy_folder", "rename_path",
            "edit_file", "delete_file", "delete_files", "delete_folder", "delete_folders", "delete_paths", "stat_path", "get_file_info", "list_scheduled_tasks",
        ]

    def set_orchestrator(self, orchestrator: Any) -> None:
        self._orchestrator = orchestrator

    def set_ws_hub(self, ws_hub: Any) -> None:
        self._ws_hub = ws_hub

    def set_confirmation(self, confirmation: Any) -> None:
        self._confirmation = confirmation

    def set_telegram_bot(self, bot: Any) -> None:
        self._telegram_bot = bot

    async def load(self) -> None:
        async with self._lock:
            self.tasks = {}
            async with get_connection(self._db_path) as conn:
                cursor = await conn.execute("SELECT * FROM scheduled_tasks")
                rows = await cursor.fetchall()
                for r in rows:
                    t = _row_to_task(r)
                    t.run_at = self._to_utc_naive(t.run_at) if t.run_at else None
                    t.last_run = self._to_utc_naive(t.last_run) if t.last_run else None
                    t.next_run = self._to_utc_naive(t.next_run) if t.next_run else None
                    self.tasks[t.task_id] = t

    @staticmethod
    def _to_utc_naive(dt: datetime) -> datetime:
        if dt.tzinfo is None:
            return dt
        return dt.astimezone(UTC).replace(tzinfo=None)

    def _client_timezone(self, client_id: str) -> ZoneInfo:
        tz_name = self._default_timezone
        if self._ws_hub:
            ws_tz = self._ws_hub.get_client_timezone(client_id)
            if ws_tz:
                tz_name = ws_tz
        try:
            return ZoneInfo(tz_name)
        except ZoneInfoNotFoundError:
            return ZoneInfo("Europe/Moscow")

    @staticmethod
    def _utc_now_naive() -> datetime:
        return datetime.now(UTC).replace(tzinfo=None)

    def _utc_to_client(self, client_id: str, dt: datetime | None) -> datetime | None:
        if dt is None:
            return None
        dt_utc = self._to_utc_naive(dt).replace(tzinfo=UTC)
        return dt_utc.astimezone(self._client_timezone(client_id))

    def format_for_client(self, client_id: str, dt: datetime | None) -> str | None:
        local = self._utc_to_client(client_id, dt)
        return local.isoformat() if local else None

    def _parse_run_at_to_utc_naive(self, client_id: str, run_at: datetime | str) -> datetime:
        if isinstance(run_at, datetime):
            dt = run_at
        elif isinstance(run_at, str):
            value = run_at.strip()
            if not value:
                raise ValueError("run_at is empty")
            has_utc_suffix = value.endswith("Z") or value.endswith("+00:00")
            dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
            # LLM нередко добавляет суффикс Z даже для локального времени пользователя.
            # Для schedule_once ожидаем локальное время клиента, поэтому UTC-суффикс
            # в таком случае считаем артефактом и интерпретируем wall-clock как локальный.
            if has_utc_suffix:
                dt = dt.replace(tzinfo=None)
        else:
            raise ValueError("run_at must be datetime or ISO string")
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=self._client_timezone(client_id))
        # Нормализуем разовые задачи к началу минуты, чтобы "через N минут"
        # всегда планировалось на HH:MM:00 без случайных секунд.
        dt = dt.replace(second=0, microsecond=0)
        return dt.astimezone(UTC).replace(tzinfo=None)

    async def _save_task(self, task: ScheduledTask) -> None:
        """Сохранить/обновить одну задачу в БД (INSERT OR REPLACE)."""
        async with get_connection(self._db_path) as conn:
            await conn.execute(
                """INSERT OR REPLACE INTO scheduled_tasks
                   (task_id, client_id, tg_user_id, task_type, cron_expr, run_at, action_prompt, allowed_tools, status, created_at, last_run, next_run)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    task.task_id,
                    task.client_id,
                    task.tg_user_id,
                    task.task_type,
                    task.cron_expr,
                    task.run_at.isoformat() if task.run_at else None,
                    task.action_prompt,
                    json.dumps(task.allowed_tools, ensure_ascii=False),
                    task.status,
                    task.created_at.isoformat(),
                    task.last_run.isoformat() if task.last_run else None,
                    task.next_run.isoformat() if task.next_run else None,
                ),
            )
            await conn.commit()

    async def create_cron_task(
        self,
        client_id: str,
        tg_user_id: int,
        cron_expr: str,
        action_prompt: str,
    ) -> ScheduledTask:
        try:
            client_tz = self._client_timezone(client_id)
            local_now = datetime.now(client_tz).replace(tzinfo=None)
            it = croniter(cron_expr, local_now)
            next_local = it.get_next(datetime)
            next_run = next_local.replace(tzinfo=client_tz).astimezone(UTC).replace(tzinfo=None)
        except (ValueError, KeyError) as e:
            raise ValueError(f"Неверное cron-выражение: {e!s}")
        async with self._lock:
            async with get_connection(self._db_path) as conn:
                task_id = await next_id_counter(conn, "task", width=3)
                await conn.commit()
            now = self._utc_now_naive()
            task = ScheduledTask(
                task_id=task_id,
                client_id=client_id,
                tg_user_id=tg_user_id,
                task_type="cron",
                cron_expr=cron_expr,
                run_at=None,
                action_prompt=action_prompt,
                allowed_tools=list(self._allowed_tools),
                status="active",
                created_at=now,
                last_run=None,
                next_run=next_run,
            )
            self.tasks[task_id] = task
            await self._save_task(task)
        if self._audit:
            await self._audit.log("TASK_SCHEDULED", client_id, tg_user_id, tool_name="schedule_task", details=task_id)
        return task

    async def create_once_task(
        self,
        client_id: str,
        tg_user_id: int,
        run_at: datetime | str,
        action_prompt: str,
    ) -> ScheduledTask:
        run_at_utc = self._parse_run_at_to_utc_naive(client_id, run_at)
        async with self._lock:
            async with get_connection(self._db_path) as conn:
                task_id = await next_id_counter(conn, "task", width=3)
                await conn.commit()
            now = self._utc_now_naive()
            task = ScheduledTask(
                task_id=task_id,
                client_id=client_id,
                tg_user_id=tg_user_id,
                task_type="once",
                cron_expr=None,
                run_at=run_at_utc,
                action_prompt=action_prompt,
                allowed_tools=list(self._allowed_tools),
                status="active",
                created_at=now,
                last_run=None,
                next_run=run_at_utc,
            )
            self.tasks[task_id] = task
            await self._save_task(task)
        if self._audit:
            await self._audit.log("TASK_SCHEDULED", client_id, tg_user_id, tool_name="schedule_once", details=task_id)
        return task

    async def update_task(self, task_id: str, **kwargs: Any) -> ScheduledTask:
        client_id = kwargs.pop("client_id", None)
        tg_user_id = kwargs.pop("tg_user_id", None)
        async with self._lock:
            task = self._resolve_task_for_actor(
                task_id,
                client_id=client_id,
                tg_user_id=tg_user_id,
                active_only=True,
            )
            if not task:
                raise ValueError(f"Задача не найдена: {task_id}")
            if task.status != "active":
                raise ValueError(f"Задача не активна: {task_id}")
            if "cron_expr" in kwargs:
                task.cron_expr = kwargs["cron_expr"]
                try:
                    client_tz = self._client_timezone(task.client_id)
                    local_now = datetime.now(client_tz).replace(tzinfo=None)
                    it = croniter(task.cron_expr, local_now)
                    next_local = it.get_next(datetime)
                    task.next_run = next_local.replace(tzinfo=client_tz).astimezone(UTC).replace(tzinfo=None)
                except (ValueError, KeyError):
                    pass
            if "run_at" in kwargs:
                task.run_at = self._parse_run_at_to_utc_naive(task.client_id, kwargs["run_at"])
                task.next_run = task.run_at
            if "action_prompt" in kwargs:
                task.action_prompt = kwargs["action_prompt"]
            await self._save_task(task)
        return task

    async def cancel_task(
        self,
        task_id: str,
        *,
        client_id: str | None = None,
        tg_user_id: int | None = None,
    ) -> ScheduledTask:
        async with self._lock:
            task = self._resolve_task_for_actor(
                task_id,
                client_id=client_id,
                tg_user_id=tg_user_id,
                active_only=True,
            )
            if not task:
                raise ValueError(f"Задача не найдена: {task_id}")
            task.status = "cancelled"
            await self._save_task(task)
        if self._audit:
            await self._audit.log("TASK_CANCELLED", task.client_id, task.tg_user_id, details=task_id)
        return task

    def list_tasks(
        self,
        client_id: str | None = None,
        *,
        include_inactive: bool = False,
        limit: int | None = None,
    ) -> list[ScheduledTask]:
        out = list(self.tasks.values()) if include_inactive else [t for t in self.tasks.values() if t.status == "active"]
        if client_id:
            out = [t for t in out if t.client_id == client_id]
        if include_inactive:
            # Сначала активные (по ближайшему запуску), затем история (по времени последнего запуска/создания).
            def _sort_key(t: ScheduledTask) -> tuple[int, datetime]:
                if t.status == "active":
                    return 0, t.next_run or datetime.max
                return 1, -(t.last_run or t.created_at).timestamp()  # type: ignore[arg-type]
            out = sorted(out, key=_sort_key)
        else:
            out = sorted(out, key=lambda t: t.next_run or datetime.max)
        if isinstance(limit, int) and limit > 0:
            out = out[:limit]
        return out

    def get_task(self, task_id: str) -> ScheduledTask | None:
        return self._resolve_task_for_actor(task_id)

    def get_task_for_actor(
        self,
        task_id: str,
        *,
        client_id: str | None = None,
        tg_user_id: int | None = None,
        active_only: bool = False,
    ) -> ScheduledTask | None:
        return self._resolve_task_for_actor(
            task_id,
            client_id=client_id,
            tg_user_id=tg_user_id,
            active_only=active_only,
        )

    @staticmethod
    def _resolve_task_id_candidates(task_id: str) -> list[str]:
        raw = str(task_id or "").strip()
        if not raw:
            return []
        candidates: list[str] = [raw]
        if raw.isdigit():
            candidates.append(f"task_{int(raw):03d}")
        m = re.search(r"(\d+)", raw)
        if m:
            candidates.append(f"task_{int(m.group(1)):03d}")
        # Сохраняем порядок, убираем дубли.
        out: list[str] = []
        seen: set[str] = set()
        for c in candidates:
            if c not in seen:
                seen.add(c)
                out.append(c)
        return out

    def _resolve_task_for_actor(
        self,
        task_id: str,
        *,
        client_id: str | None = None,
        tg_user_id: int | None = None,
        active_only: bool = False,
    ) -> ScheduledTask | None:
        raw = str(task_id or "").strip()
        # Для локальной нумерации (1, 2, 3...) приоритет у списка задач текущего клиента.
        if raw.isdigit() and (client_id is not None or tg_user_id is not None):
            idx = int(raw)
            if idx >= 1:
                scoped = self.list_tasks(client_id=client_id, include_inactive=not active_only)
                if tg_user_id is not None:
                    scoped = [t for t in scoped if t.tg_user_id == tg_user_id]
                if idx <= len(scoped):
                    return scoped[idx - 1]
        for candidate in self._resolve_task_id_candidates(task_id):
            task = self.tasks.get(candidate)
            if not task:
                continue
            if client_id is not None and task.client_id != client_id:
                continue
            if tg_user_id is not None and task.tg_user_id != tg_user_id:
                continue
            if active_only and task.status != "active":
                continue
            return task
        return None

    async def _send_telegram(self, chat_id: int, text: str) -> None:
        if not self._telegram_bot:
            return
        try:
            await self._telegram_bot.send_message(chat_id=chat_id, text=text)
        except (OSError, ConnectionError, RuntimeError) as e:
            logger.warning("Scheduler send_telegram: %s", e)

    async def execute_task(self, task: ScheduledTask) -> None:
        now = self._utc_now_naive()
        async with self._lock:
            task.last_run = now
            task.next_run = None
            await self._save_task(task)
        if self._ws_hub and not self._ws_hub.is_online(task.client_id):
            await self._send_telegram(
                task.tg_user_id,
                f"Задача «{task.action_prompt[:50]}...» не выполнена: компьютер не подключён.",
            )
            return
        if not self._orchestrator:
            return
        try:
            effective_allowed_tools = sorted(set(task.allowed_tools or []).union(self._allowed_tools))
            result = await self._orchestrator.handle_message(
                task.tg_user_id,
                task.action_prompt,
                allowed_tools=effective_allowed_tools,
            )
        except (ValueError, RuntimeError, OSError, ConnectionError, TypeError) as e:
            logger.exception("Scheduler execute_task: %s", e)
            await self._send_telegram(task.tg_user_id, f"Задача не выполнена: {e!s}")
            return
        # Recovery: если задача "споткнулась" о неактуальный список файлов/пустой финал,
        # делаем один дополнительный прогон с обязательным пересканом актуальных файлов.
        if self._should_retry_with_refresh(result):
            recovery_prompt = self._build_recovery_prompt(task.action_prompt)
            try:
                result = await self._orchestrator.handle_message(
                    task.tg_user_id,
                    recovery_prompt,
                    allowed_tools=effective_allowed_tools,
                )
            except (ValueError, RuntimeError, OSError, ConnectionError, TypeError) as e:
                logger.exception("Scheduler recovery execute_task: %s", e)
        partial = bool(isinstance(result, dict) and result.get("type") == "partial_failure")
        failed = self._result_is_failure(result) and not partial
        if isinstance(result, dict):
            if partial:
                message = str(result.get("message", "") or "").strip()
                tools = result.get("applied_tools") or []
                tools_text = ", ".join(tools) if isinstance(tools, list) and tools else "инструменты не указаны"
                text = (
                    "Задача выполнена частично: действия применены, но финализация ответа модели завершилась ошибкой.\n\n"
                    f"{message}\n\n"
                    f"Успешно применены: {tools_text}"
                )
            else:
                text = str(result.get("preview", str(result)))
        else:
            text = result if isinstance(result, str) else str(result)
        if failed:
            await self._send_telegram(
                task.tg_user_id,
                f"Автозадача не выполнена:\n\n{text[:3500]}",
            )
        elif partial:
            await self._send_telegram(
                task.tg_user_id,
                f"Автозадача выполнена частично:\n\n{text[:3500]}",
            )
        else:
            await self._send_telegram(
                task.tg_user_id,
                f"Автозадача выполнена:\n\n{text[:3500]}",
            )
        async with self._lock:
            if task.task_type == "cron":
                try:
                    client_tz = self._client_timezone(task.client_id)
                    local_now = now.replace(tzinfo=UTC).astimezone(client_tz).replace(tzinfo=None)
                    it = croniter(task.cron_expr, local_now)
                    next_local = it.get_next(datetime)
                    task.next_run = next_local.replace(tzinfo=client_tz).astimezone(UTC).replace(tzinfo=None)
                except (ValueError, KeyError):
                    task.next_run = None
            else:
                if failed:
                    task.status = "failed"
                elif partial:
                    task.status = "completed_with_warnings"
                else:
                    task.status = "completed"
                task.next_run = None
            await self._save_task(task)
        if self._audit:
            if failed:
                event = "TASK_FAILED"
            elif partial:
                event = "TASK_PARTIAL"
            else:
                event = "TASK_EXECUTED"
            await self._audit.log(event, task.client_id, task.tg_user_id, details=task.task_id)

    @staticmethod
    def _build_recovery_prompt(action_prompt: str) -> str:
        return (
            f"{action_prompt}\n\n"
            "Важное правило выполнения: перед чтением файлов заново получи актуальный список файлов "
            "в целевой папке (find_files/list_folder), не используй устаревшие списки из прошлого шага. "
            "Если какой-то файл уже удалён или недоступен, пропусти его и продолжай обработку остальных. "
            "В конце обязательно сформируй итоговый отчёт по доступным данным."
        )

    @staticmethod
    def _should_retry_with_refresh(result: Any) -> bool:
        text = ""
        if isinstance(result, dict):
            text = str(result.get("message") or result.get("preview") or result)
        else:
            text = str(result or "")
        lower = text.casefold()
        return (
            "не удалось сформировать ответ" in lower
            or "file not found" in lower
            or "not found" in lower
            or "не найден" in lower
        )

    @staticmethod
    def _result_is_failure(result: Any) -> bool:
        if isinstance(result, dict):
            if result.get("error"):
                return True
            preview = str(result.get("preview", "") or "").strip()
            if preview.startswith("Ошибка"):
                return True
            return False
        text = str(result or "").strip()
        if not text:
            return True
        lower = text.casefold()
        failure_markers = (
            "не удалось выполнить запрос",
            "не удалось выполнить действие",
            "ошибка",
            "пустой ответ от модели",
            "не удалось сформировать ответ",
            "слишком сложный запрос",
            "path is outside allowed roots",
            "unknown tool",
            "not found",
            "access denied",
            "доступ запрещ",
        )
        return any(marker in lower for marker in failure_markers)

    async def run_loop(self) -> None:
        self._running = True
        # Раньше опрос выравнивался по границе минуты + внутренний цикл `now < minute_end`:
        # последний тик приходился на :59, а при :00 цикл завершался без опроса, затем sleep до
        # следующей минуты пропускал целую минуту — задачи на HH:MM:00 стартовали на минуту позже.
        while self._running:
            try:
                await self._poll_due_tasks()
            except Exception:
                logger.exception("Scheduler _poll_due_tasks")
            await asyncio.sleep(self._tick_seconds)

    async def _poll_due_tasks(self) -> None:
        if self._confirmation:
            await self._confirmation.cleanup_expired()
        now = self._utc_now_naive()
        due_until = now + timedelta(seconds=self._due_delta_seconds)
        for task in list(self.tasks.values()):
            if task.status != "active" or not task.next_run:
                continue
            if task.task_id in self._running_task_ids:
                continue
            # При start_offset_seconds>0 — не раньше чем через N с после начала минуты next_run.
            task_minute_start = task.next_run.replace(second=0, microsecond=0)
            earliest_allowed = max(
                task.next_run,
                task_minute_start + timedelta(seconds=self._start_offset_seconds),
            )
            if now >= earliest_allowed and task.next_run <= due_until:
                self._running_task_ids.add(task.task_id)
                asyncio.create_task(self._execute_task_guarded(task.task_id))

    async def _execute_task_guarded(self, task_id: str) -> None:
        try:
            task = self.tasks.get(task_id)
            if task and task.status == "active":
                await self.execute_task(task)
        finally:
            self._running_task_ids.discard(task_id)
