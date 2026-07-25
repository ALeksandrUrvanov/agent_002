"""Маршрутизатор tool calls: WS-клиент / scheduler / composite, подтверждения."""

import json
import logging
import re
from datetime import datetime
from typing import Any
from uuid import uuid4

from .models import MCPRequest
from .orchestration.cron_humanize import cron_dow_is_weekdays
from .orchestration.renderers import extract_tool_payload
from .tools import tool_registry
from .ws_hub import ClientOfflineError

logger = logging.getLogger(__name__)


class ToolRouter:
    """Вызов инструментов на клиенте (WS), сервере (scheduler) или композитно. Управление подтверждениями."""

    def __init__(self, ws_hub: Any, confirmation: Any, scheduler: Any, audit: Any):
        self._ws_hub = ws_hub
        self._confirmation = confirmation
        self._scheduler = scheduler
        self._audit = audit

    # ------------------------------------------------------------------
    # Публичный API
    # ------------------------------------------------------------------

    async def execute(
        self,
        client_id: str,
        tg_user_id: int,
        tool_name: str,
        tool_args: dict,
        *,
        skip_confirmation: bool = False,
    ) -> dict:
        """Выполнить инструмент или вернуть запрос подтверждения."""
        tool_args = dict(tool_args or {})

        tool = tool_registry.get(tool_name)
        if not tool:
            return {"error": f"Unknown tool: {tool_name}", "content": []}

        if tool.requires_confirmation and not skip_confirmation:
            preview = await self._build_preview(client_id, tool_name, tool_args)
            pa = await self._confirmation.create(client_id, tg_user_id, tool_name, tool_args, preview)
            if self._audit:
                await self._audit.log("CONFIRMATION_REQUESTED", client_id, tg_user_id,
                                      tool_name=tool_name, details=pa.action_id)
            return {"status": "confirmation_required", "action_id": pa.action_id, "preview": preview}

        result = await self._dispatch(client_id, tg_user_id, tool_name, tool_args)
        if self._audit:
            kind = "TOOL_CALL_SCHEDULED" if skip_confirmation and "error" not in result else "TOOL_CALL_SAFE"
            if skip_confirmation and "error" in result:
                kind = "TOOL_CALL_SCHEDULED_WARNING"
            await self._audit.log(kind, client_id, tg_user_id,
                                  tool_name=tool_name, tool_args=tool_args,
                                  result="success" if "error" not in result else "error",
                                  details=result.get("error"))
        return result

    async def execute_confirmed(self, action_id: str, tg_user_id: int) -> dict:
        """Выполнить действие после подтверждения пользователем."""
        pa = await self._confirmation.get(action_id)
        if not pa:
            return {"error": "Action not found", "content": []}
        if pa.tg_user_id != tg_user_id:
            if self._audit:
                await self._audit.log("TOOL_CALL_DENIED", pa.client_id, tg_user_id, details="wrong user")
            return {"error": "Access denied", "content": []}

        if pa.status != "pending":
            if pa.status == "confirmed":
                return {"content": [{"type": "text", "text": "Действие уже подтверждено и выполнено ранее."}], "tool_name": pa.tool_name}
            if pa.status == "cancelled":
                return {"content": [{"type": "text", "text": "Действие уже было отменено."}], "tool_name": pa.tool_name}
            if pa.status == "expired":
                return {"error": "Action expired", "content": []}
            return {"error": f"Action already {pa.status}", "content": []}

        if datetime.utcnow() > pa.expires_at:
            await self._confirmation.cancel(action_id, tg_user_id)
            if self._audit:
                await self._audit.log("CONFIRMATION_EXPIRED", pa.client_id, tg_user_id, tool_name=pa.tool_name)
            return {"error": "Action expired", "content": []}

        await self._confirmation.confirm(action_id, tg_user_id)
        result = await self._dispatch(pa.client_id, pa.tg_user_id, pa.tool_name, pa.tool_args)
        if isinstance(result, dict):
            result["tool_name"] = pa.tool_name
        if self._audit:
            await self._audit.log("TOOL_CALL_CONFIRMED", pa.client_id, tg_user_id,
                                  tool_name=pa.tool_name, tool_args=pa.tool_args,
                                  result="success" if "error" not in result else "error")
        return result

    async def cancel_action(self, action_id: str, tg_user_id: int) -> dict:
        """Отменить ожидающее действие."""
        pa = await self._confirmation.get(action_id)
        if not pa or pa.tg_user_id != tg_user_id:
            return {"error": "Action not found or access denied", "content": []}
        await self._confirmation.cancel(action_id, tg_user_id)
        if self._audit:
            await self._audit.log("CONFIRMATION_CANCELLED", pa.client_id, tg_user_id, tool_name=pa.tool_name)
        return {"content": [{"type": "text", "text": "Действие отменено"}]}

    # ------------------------------------------------------------------
    # Внутренняя маршрутизация
    # ------------------------------------------------------------------

    async def _dispatch(self, client_id: str, tg_user_id: int, tool_name: str, tool_args: dict) -> dict:
        """Направить вызов к нужному исполнителю по execution_target инструмента."""
        tool = tool_registry.get(tool_name)
        if not tool:
            return {"error": f"Unknown tool: {tool_name}", "content": []}
        if tool.execution_target == "composite":
            return await self._execute_delete_paths(client_id, tool_args)
        if tool.execution_target == "server":
            return await self._call_server(client_id, tg_user_id, tool_name, tool_args)
        return await self._call_client(client_id, tool_name, tool_args)

    @staticmethod
    def _mcp_request(tool_name: str, tool_args: dict) -> MCPRequest:
        return MCPRequest(
            jsonrpc="2.0",
            id=str(uuid4()),
            method="tools/call",
            params={"name": tool_name, "arguments": tool_args},
        )

    async def _call_client(self, client_id: str, tool_name: str, tool_args: dict) -> dict:
        """Вызов инструмента на Windows-клиенте по WS."""
        req = self._mcp_request(tool_name, tool_args)
        try:
            resp = await self._ws_hub.send_mcp_request(client_id, req)
        except ClientOfflineError as e:
            return {"error": str(e), "content": []}
        if resp.error:
            return {"error": resp.error.get("message", "Unknown error"), "content": []}
        result = resp.result or {"content": []}
        payload = extract_tool_payload(result)
        if isinstance(payload, dict) and payload.get("error") and "error" not in result:
            result["error"] = str(payload.get("error"))
        return result

    async def _call_server(self, client_id: str, tg_user_id: int, tool_name: str, tool_args: dict) -> dict:
        """Вызов инструмента планировщика на сервере."""
        if self._scheduler is None:
            return {"error": "Scheduler not available", "content": []}
        try:
            if tool_name == "list_scheduled_tasks":
                return await self._sched_list(client_id, tool_args)
            if tool_name == "schedule_task":
                return await self._sched_create_cron(client_id, tg_user_id, tool_args)
            if tool_name == "schedule_once":
                return await self._sched_create_once(client_id, tg_user_id, tool_args)
            if tool_name == "update_task":
                return await self._sched_update(client_id, tg_user_id, tool_args)
            if tool_name == "cancel_task":
                return await self._sched_cancel(client_id, tg_user_id, tool_args)
        except (ValueError, TypeError, RuntimeError, KeyError) as e:
            logger.exception("Server tool %s error: %s", tool_name, e)
            return {"error": str(e), "content": []}
        return {"error": f"Unknown server tool: {tool_name}", "content": []}

    async def _execute_delete_paths(self, client_id: str, tool_args: dict) -> dict:
        """Серверная оркестрация: определить тип каждого пути и удалить через соответствующий инструмент."""
        raw_paths = tool_args.get("paths", [])
        paths = [str(p) for p in raw_paths] if isinstance(raw_paths, list) else []
        if not paths:
            return {"error": "paths is empty", "content": []}
        if len(paths) > 30:
            return {"error": "Max 30 paths per request", "content": []}

        deleted_files: list[dict[str, Any]] = []
        deleted_folders: list[dict[str, Any]] = []
        errors: list[dict[str, Any]] = []

        for path in paths:
            stat = await self._call_client(client_id, "stat_path", {"path": path})
            stat_payload = extract_tool_payload(stat) or {}
            if stat_payload.get("exists") is False:
                errors.append({"path": path, "error": "Path not found"})
                continue
            kind = str(stat_payload.get("type", "") or "").strip().lower()
            if kind == "dir":
                one = await self._call_client(client_id, "delete_folder", {"path": path})
                payload = extract_tool_payload(one)
                if isinstance(payload, dict) and payload.get("deleted"):
                    deleted_folders.append(payload)
                else:
                    err = (payload or {}).get("error") if isinstance(payload, dict) else None
                    errors.append({"path": path, "error": str(err or one.get("error") or "Unknown error")})
            elif kind == "file":
                one = await self._call_client(client_id, "delete_file", {"path": path})
                payload = extract_tool_payload(one)
                if isinstance(payload, dict) and payload.get("deleted"):
                    deleted_files.append(payload)
                else:
                    err = (payload or {}).get("error") if isinstance(payload, dict) else None
                    errors.append({"path": path, "error": str(err or one.get("error") or "Unknown error")})
            else:
                errors.append({"path": path, "error": f"Unsupported path type: {kind or 'unknown'}"})

        return {"content": [{"type": "text", "text": json.dumps(
            {"deleted_files": deleted_files, "deleted_folders": deleted_folders, "errors": errors},
            ensure_ascii=False,
        )}]}

    # ------------------------------------------------------------------
    # Scheduler helpers
    # ------------------------------------------------------------------

    async def _sched_list(self, client_id: str, args: dict) -> dict:
        include_inactive = bool(args.get("include_inactive", False))
        limit_raw = args.get("limit")
        limit = int(limit_raw) if isinstance(limit_raw, (int, str)) and str(limit_raw).isdigit() else None
        tasks = self._scheduler.list_tasks(client_id, include_inactive=include_inactive, limit=limit)
        items = [
            {
                "task_number": idx,
                "task_type": t.task_type,
                "cron_expr": t.cron_expr,
                "run_at": self._scheduler.format_for_client(client_id, t.run_at),
                "action_prompt": t.action_prompt,
                "status": t.status,
                "next_run": self._scheduler.format_for_client(client_id, t.next_run),
                "last_run": self._scheduler.format_for_client(client_id, t.last_run),
            }
            for idx, t in enumerate(tasks, start=1)
        ]
        return {"content": [{"type": "text", "text": json.dumps(items, ensure_ascii=False)}]}

    async def _sched_create_cron(self, client_id: str, tg_user_id: int, args: dict) -> dict:
        cron_expr = self._cron_from_schedule_args(args)
        if not cron_expr:
            raise ValueError("Для schedule_task укажите cron_expr или пару weekdays + time")
        t = await self._scheduler.create_cron_task(client_id, tg_user_id, cron_expr, args["action_prompt"])
        return {"content": [{"type": "text", "text": f"Регулярная задача запланирована на {self._human_dt(self._scheduler.format_for_client(client_id, t.next_run))}."}]}

    async def _sched_create_once(self, client_id: str, tg_user_id: int, args: dict) -> dict:
        t = await self._scheduler.create_once_task(client_id, tg_user_id, args["run_at"], args["action_prompt"])
        return {"content": [{"type": "text", "text": f"Разовая задача запланирована на {self._human_dt(self._scheduler.format_for_client(client_id, t.run_at))}."}]}

    async def _sched_update(self, client_id: str, tg_user_id: int, args: dict) -> dict:
        update_payload = {k: v for k, v in args.items() if k != "task_id" and v is not None}
        derived_cron = self._cron_from_schedule_args(update_payload)
        if derived_cron:
            update_payload["cron_expr"] = derived_cron
        update_payload.pop("weekdays", None)
        update_payload.pop("time", None)
        t = await self._scheduler.update_task(args["task_id"], client_id=client_id, tg_user_id=tg_user_id, **update_payload)
        return {"content": [{"type": "text", "text": f"Задача обновлена. Следующий запуск: {self._human_dt(self._scheduler.format_for_client(client_id, t.next_run))}."}]}

    async def _sched_cancel(self, client_id: str, tg_user_id: int, args: dict) -> dict:
        await self._scheduler.cancel_task(args["task_id"], client_id=client_id, tg_user_id=tg_user_id)
        return {"content": [{"type": "text", "text": "Задача отменена."}]}

    # ------------------------------------------------------------------
    # Preview для подтверждений
    # ------------------------------------------------------------------

    async def _build_preview(self, client_id: str, tool_name: str, tool_args: dict) -> str:
        if tool_name == "schedule_task":
            cron = self._cron_from_schedule_args(tool_args)
            return f"Запланировать регулярную задачу ({self._human_cron(cron)}): {tool_args.get('action_prompt', '').strip()}"
        if tool_name == "schedule_once":
            return f"Запланировать разовую задачу на {self._human_dt(str(tool_args.get('run_at', '') or ''))}: {tool_args.get('action_prompt', '').strip()}"
        if tool_name == "update_task":
            parts = ["Изменить задачу:"]
            cron = self._cron_from_schedule_args(tool_args)
            if cron:
                parts.append(f"расписание -> {self._human_cron(str(cron))}")
            if tool_args.get("run_at"):
                parts.append(f"время -> {self._human_dt(str(tool_args['run_at']))}")
            if tool_args.get("action_prompt"):
                parts.append(f"действие -> {tool_args['action_prompt']}")
            return " ".join(parts)
        if tool_name == "delete_file":
            path = tool_args.get("path", "")
            r = await self._call_client(client_id, "get_file_info", {"path": path})
            payload = extract_tool_payload(r)
            if isinstance(payload, dict):
                return f"Удалить файл: {payload.get('path', path)}, размер {payload.get('size', '?')} байт"
            return f"Удалить файл: {path}"
        if tool_name == "delete_files":
            paths = tool_args.get("paths", [])
            preview = ", ".join(paths[:5]) + ("..." if len(paths) > 5 else "")
            return f"Удалить файлы ({len(paths)}): {preview}"
        if tool_name == "delete_folder":
            return f"Удалить папку рекурсивно (со всем содержимым): {tool_args.get('path', '')}"
        if tool_name == "delete_folders":
            paths = tool_args.get("paths", [])
            preview = ", ".join(paths[:5]) + ("..." if len(paths) > 5 else "")
            return f"Удалить папки ({len(paths)}): {preview}"
        if tool_name == "delete_paths":
            paths = tool_args.get("paths", [])
            preview = ", ".join(paths[:6]) + ("..." if len(paths) > 6 else "")
            return f"Удалить объекты ({len(paths)}): {preview}"
        if tool_name == "cancel_task":
            task_id = tool_args.get("task_id", "")
            if self._scheduler:
                t = self._scheduler.get_task_for_actor(task_id, client_id=client_id, tg_user_id=None, active_only=True)
                if t:
                    return f"Отменить задачу: {t.action_prompt}"
            return "Отменить задачу."
        if tool_name == "edit_file":
            return f"Редактировать файл: {tool_args.get('path', '')}"
        return f"Действие: {tool_name} с аргументами {tool_args}"

    # ------------------------------------------------------------------
    # Утилиты для планировщика
    # ------------------------------------------------------------------

    @staticmethod
    def _human_dt(value: str | None) -> str:
        if not value:
            return "не указано"
        try:
            return datetime.fromisoformat(value).strftime("%d.%m.%Y %H:%M")
        except (TypeError, ValueError):
            return str(value)

    @staticmethod
    def _human_cron(cron_expr: str | None) -> str:
        parts = str(cron_expr or "").strip().split()
        if len(parts) != 5:
            return "по расписанию"
        m, h, dom, mon, dow = parts
        if dom == "*" and mon == "*" and dow == "*" and h.isdigit() and m.isdigit():
            return f"ежедневно в {int(h):02d}:{int(m):02d}"
        if cron_dow_is_weekdays(dow) and h.isdigit() and m.isdigit():
            return f"по будням в {int(h):02d}:{int(m):02d}"
        if dow != "*" and h.isdigit() and m.isdigit():
            return f"еженедельно в {int(h):02d}:{int(m):02d}"
        return "по расписанию"

    @staticmethod
    def _normalize_weekday_token(token: str) -> str | None:
        value = (token or "").strip().casefold()
        if not value:
            return None
        if value in {"будни", "по будням", "workdays", "weekdays", "mon-fri"}:
            return "MON-FRI"
        if value in {"ежедневно", "каждый день", "daily", "everyday", "*"}:
            return "*"
        mapping = {
            "mon": "MON", "monday": "MON", "понедельник": "MON", "пн": "MON",
            "tue": "TUE", "tues": "TUE", "tuesday": "TUE", "вторник": "TUE", "вт": "TUE",
            "wed": "WED", "wednesday": "WED", "среда": "WED", "ср": "WED",
            "thu": "THU", "thur": "THU", "thurs": "THU", "thursday": "THU", "четверг": "THU", "чт": "THU",
            "fri": "FRI", "friday": "FRI", "пятница": "FRI", "пт": "FRI",
            "sat": "SAT", "saturday": "SAT", "суббота": "SAT", "сб": "SAT",
            "sun": "SUN", "sunday": "SUN", "воскресенье": "SUN", "вс": "SUN",
            "1": "MON", "2": "TUE", "3": "WED", "4": "THU", "5": "FRI", "6": "SAT", "7": "SUN",
        }
        return mapping.get(value)

    @staticmethod
    def _cron_from_schedule_args(tool_args: dict[str, Any]) -> str:
        cron = str(tool_args.get("cron_expr", "") or "").strip()
        if cron:
            return cron
        time_raw = str(tool_args.get("time", "") or "").strip()
        weekdays_raw = tool_args.get("weekdays")
        if not time_raw or weekdays_raw in (None, ""):
            return ""
        m = re.fullmatch(r"(\d{1,2}):(\d{2})", time_raw)
        if not m:
            raise ValueError("Неверный формат времени. Используйте HH:MM, например 12:40")
        hour, minute = int(m.group(1)), int(m.group(2))
        if not (0 <= hour <= 23 and 0 <= minute <= 59):
            raise ValueError("Неверное время. Часы 00-23, минуты 00-59")
        tokens = re.split(r"[,;\s]+", weekdays_raw.strip()) if isinstance(weekdays_raw, str) else [str(x).strip() for x in weekdays_raw]
        normalized = [ToolRouter._normalize_weekday_token(t) for t in tokens if t]
        normalized = [wd for wd in normalized if wd]
        if not normalized:
            raise ValueError("Не указаны дни недели")
        if "*" in normalized:
            return f"{minute} {hour} * * *"
        if "MON-FRI" in normalized:
            return f"{minute} {hour} * * MON-FRI"
        unique = list(dict.fromkeys(normalized))
        return f"{minute} {hour} * * {','.join(unique)}"

