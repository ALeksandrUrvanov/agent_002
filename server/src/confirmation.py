"""Ожидающие подтверждения (TTL)."""

import json
from datetime import datetime, timedelta

from .db import get_connection, next_id_counter
from .models import PendingAction


def _row_to_pending(row) -> PendingAction:
    args = json.loads(row["tool_args"]) if row["tool_args"] else {}
    return PendingAction(
        action_id=row["action_id"],
        client_id=row["client_id"],
        tg_user_id=row["tg_user_id"],
        tool_name=row["tool_name"],
        tool_args=args,
        preview_text=row["preview_text"],
        status=row["status"],
        created_at=datetime.fromisoformat(row["created_at"]),
        expires_at=datetime.fromisoformat(row["expires_at"]),
        tg_message_id=row["tg_message_id"],
    )


class ConfirmationManager:
    def __init__(self, db_path: str, ttl_minutes: int = 10):
        self._db_path = db_path
        self._ttl_minutes = ttl_minutes

    async def create(
        self,
        client_id: str,
        tg_user_id: int,
        tool_name: str,
        tool_args: dict,
        preview_text: str,
    ) -> PendingAction:
        now = datetime.utcnow()
        expires = now + timedelta(minutes=self._ttl_minutes)
        args_json = json.dumps(tool_args, ensure_ascii=False, sort_keys=True)
        async with get_connection(self._db_path) as conn:
            # Идемпотентность: если уже есть такое же pending-действие, переиспользуем его.
            cursor = await conn.execute(
                """SELECT * FROM pending_actions
                   WHERE client_id = ?
                     AND tg_user_id = ?
                     AND tool_name = ?
                     AND tool_args = ?
                     AND status = 'pending'
                     AND expires_at > ?
                   ORDER BY created_at DESC
                   LIMIT 1""",
                (client_id, tg_user_id, tool_name, args_json, now.isoformat()),
            )
            existing_row = await cursor.fetchone()
            if existing_row:
                return _row_to_pending(existing_row)
            action_id = await next_id_counter(conn, "pa", width=3)
            await conn.execute(
                """INSERT INTO pending_actions
                   (action_id, client_id, tg_user_id, tool_name, tool_args, preview_text, status, created_at, expires_at, tg_message_id)
                   VALUES (?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?)""",
                (
                    action_id,
                    client_id,
                    tg_user_id,
                    tool_name,
                    args_json,
                    preview_text,
                    now.isoformat(),
                    expires.isoformat(),
                    None,
                ),
            )
            await conn.commit()
        return PendingAction(
            action_id=action_id,
            client_id=client_id,
            tg_user_id=tg_user_id,
            tool_name=tool_name,
            tool_args=tool_args,
            preview_text=preview_text,
            status="pending",
            created_at=now,
            expires_at=expires,
            tg_message_id=None,
        )

    async def get(self, action_id: str) -> PendingAction | None:
        async with get_connection(self._db_path) as conn:
            cursor = await conn.execute(
                "SELECT * FROM pending_actions WHERE action_id = ?", (action_id,)
            )
            row = await cursor.fetchone()
            return _row_to_pending(row) if row else None

    async def confirm(self, action_id: str, tg_user_id: int) -> PendingAction | None:
        pa = await self.get(action_id)
        if not pa or pa.status != "pending" or pa.tg_user_id != tg_user_id:
            return None
        if datetime.utcnow() > pa.expires_at:
            async with get_connection(self._db_path) as conn:
                await conn.execute(
                    "UPDATE pending_actions SET status = 'expired' WHERE action_id = ?",
                    (action_id,),
                )
                await conn.commit()
            return None
        async with get_connection(self._db_path) as conn:
            await conn.execute(
                "UPDATE pending_actions SET status = 'confirmed' WHERE action_id = ?",
                (action_id,),
            )
            await conn.commit()
        pa.status = "confirmed"
        return pa

    async def cancel(self, action_id: str, tg_user_id: int) -> PendingAction | None:
        pa = await self.get(action_id)
        if not pa or pa.status != "pending" or pa.tg_user_id != tg_user_id:
            return None
        async with get_connection(self._db_path) as conn:
            await conn.execute(
                "UPDATE pending_actions SET status = 'cancelled' WHERE action_id = ?",
                (action_id,),
            )
            await conn.commit()
        pa.status = "cancelled"
        return pa

    async def cleanup_expired(self) -> None:
        now = datetime.utcnow().isoformat()
        async with get_connection(self._db_path) as conn:
            await conn.execute(
                "UPDATE pending_actions SET status = 'expired' WHERE status = 'pending' AND expires_at < ?",
                (now,),
            )
            await conn.commit()

    async def set_tg_message_id(self, action_id: str, message_id: int) -> None:
        async with get_connection(self._db_path) as conn:
            await conn.execute(
                "UPDATE pending_actions SET tg_message_id = ? WHERE action_id = ?",
                (message_id, action_id),
            )
            await conn.commit()
