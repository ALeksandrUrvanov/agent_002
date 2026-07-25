"""Аудит: JSONL + stdout, время МСК; хранение логов ограничено 3 месяцами."""

import json
import logging
import os
from datetime import datetime, timedelta
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

from .models import AuditEntry

logger = logging.getLogger(__name__)
MSK = ZoneInfo("Europe/Moscow")

EVENT_DESCR = {
    "CLIENT_CONNECTED": "подключился",
    "CLIENT_DISCONNECTED": "отключился",
    "CLIENT_REGISTERED": "зарегистрирован",
    "TOOL_CALL_SAFE": "вызов инструмента",
    "TOOL_CALL_SCHEDULED": "автозадача",
    "TOOL_CALL_CONFIRMED": "подтверждён вызов",
    "CONFIRMATION_REQUESTED": "ожидает подтверждения",
    "CONFIRMATION_EXPIRED": "подтверждение просрочено",
    "CONFIRMATION_CANCELLED": "подтверждение отменено",
    "TOOL_CALL_DENIED": "доступ запрещён",
    "TASK_SCHEDULED": "задача запланирована",
    "TASK_CANCELLED": "задача отменена",
    "TASK_EXECUTED": "задача выполнена",
    "ERROR": "ошибка",
}


class AuditLogger:
    def __init__(self, log_file: str, registry: Any = None):
        self.log_file = log_file
        self._registry = registry
        os.makedirs(os.path.dirname(log_file) or ".", exist_ok=True)

    async def log(
        self,
        event_type: str,
        client_id: str,
        tg_user_id: int,
        tool_name: str | None = None,
        tool_args: dict | None = None,
        target_path: str | None = None,
        result: str = "success",
        details: str | None = None,
    ) -> None:
        user_display = f"TG {tg_user_id}"
        surname = name = department = None
        if self._registry:
            rec = await self._registry.get_by_tg_id(tg_user_id)
            if rec:
                part = f"{rec.surname} {rec.name}".strip() or rec.display_name
                dept = (rec.department or "").strip()
                surname = rec.surname or None
                name = rec.name or None
                department = dept or None
                user_display = f"{part}, {dept}" if dept else (part or user_display)

        now_msk = datetime.now(MSK)
        entry = AuditEntry(
            request_id=str(uuid4()),
            timestamp=now_msk,
            event_type=event_type,
            client_id=client_id,
            tg_user_id=tg_user_id,
            user=user_display,
            surname=surname,
            name=name,
            department=department,
            tool_name=tool_name,
            tool_args=tool_args,
            target_path=target_path,
            result=result,
            details=details,
        )
        line = entry.model_dump(mode="json")
        json_line = json.dumps(line, ensure_ascii=False) + "\n"
        try:
            with open(self.log_file, "a", encoding="utf-8") as f:
                f.write(json_line)
        except OSError as e:
            logger.warning("Audit write failed: %s", e)

        descr = EVENT_DESCR.get(event_type, event_type)
        extra = f" {tool_name}" if tool_name else ""
        if details:
            extra += f" ({details})"
        logger.info(
            "[%s МСК] %s — %s%s",
            now_msk.strftime("%d.%m.%Y %H:%M:%S"),
            user_display,
            descr,
            extra,
        )

    def cleanup_old_entries(self, max_age_days: int = 90) -> None:
        """Удалить из лога записи старше max_age_days."""
        if not os.path.isfile(self.log_file):
            return
        cutoff = datetime.now(MSK) - timedelta(days=max_age_days)
        kept: list[str] = []
        try:
            with open(self.log_file, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        obj = json.loads(line)
                        ts = obj.get("timestamp")
                        if not ts:
                            continue
                        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
                        if dt.tzinfo is None:
                            dt = dt.replace(tzinfo=MSK)
                        if dt >= cutoff:
                            kept.append(line + "\n")
                    except (json.JSONDecodeError, ValueError, TypeError):
                        continue
            tmp = self.log_file + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                f.writelines(kept)
            os.replace(tmp, self.log_file)
            if kept:
                logger.info("Audit: оставлено записей за последние %d дн.: %d", max_age_days, len(kept))
        except OSError as e:
            logger.warning("Audit cleanup failed: %s", e)
