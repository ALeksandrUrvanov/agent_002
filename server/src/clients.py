"""Реестр зарегистрированных клиентов (Windows-агентов)."""

import secrets
import string
from datetime import datetime

import aiosqlite

from .db import get_connection, next_id
from .models import ClientRecord


def _generate_token(length: int = 32) -> str:
    alphabet = string.ascii_letters + string.digits
    return "agent_" + "".join(secrets.choice(alphabet) for _ in range(length))


def _row_to_client(row: aiosqlite.Row) -> ClientRecord:
    keys = row.keys() if hasattr(row, "keys") else []
    surname = row["surname"] if "surname" in keys else ""
    name = row["name"] if "name" in keys else ""
    return ClientRecord(
        client_id=row["client_id"],
        tg_user_id=row["tg_user_id"],
        tg_chat_id=row["tg_chat_id"],
        surname=surname or "",
        name=name or "",
        department=row["department"] or "",
        token=row["token"],
        status=row["status"],
        registered_at=datetime.fromisoformat(row["registered_at"]),
        last_seen=datetime.fromisoformat(row["last_seen"]) if row["last_seen"] else None,
    )


class Registry:
    def __init__(self, db_path: str):
        self._db_path = db_path

    async def get_by_token(self, token: str) -> ClientRecord | None:
        async with get_connection(self._db_path) as conn:
            cursor = await conn.execute("SELECT * FROM clients WHERE token = ?", (token,))
            row = await cursor.fetchone()
            return _row_to_client(row) if row else None

    async def get_by_tg_id(self, tg_user_id: int) -> ClientRecord | None:
        async with get_connection(self._db_path) as conn:
            cursor = await conn.execute(
                "SELECT * FROM clients WHERE tg_user_id = ?", (tg_user_id,)
            )
            row = await cursor.fetchone()
            return _row_to_client(row) if row else None

    async def get_by_client_id(self, client_id: str) -> ClientRecord | None:
        async with get_connection(self._db_path) as conn:
            cursor = await conn.execute(
                "SELECT * FROM clients WHERE client_id = ?", (client_id,)
            )
            row = await cursor.fetchone()
            return _row_to_client(row) if row else None

    async def add_client(
        self,
        tg_user_id: int,
        department: str = "",
        token_length: int = 32,
        surname: str = "",
        name: str = "",
    ) -> tuple[ClientRecord, str]:
        async with get_connection(self._db_path) as conn:
            cursor = await conn.execute("SELECT client_id FROM clients")
            rows = await cursor.fetchall()
            existing_ids = {r[0] for r in rows}
            client_id = next_id("cl", existing_ids, 3)
            token = _generate_token(token_length)
            now = datetime.utcnow().isoformat()
            await conn.execute(
                """INSERT INTO clients
                   (client_id, tg_user_id, tg_chat_id, surname, name, department, token, status, registered_at, last_seen)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (client_id, tg_user_id, None, surname or "", name or "", department or "", token, "offline", now, None),
            )
            await conn.commit()
        rec = ClientRecord(
            client_id=client_id,
            tg_user_id=tg_user_id,
            tg_chat_id=None,
            surname=surname or "",
            name=name or "",
            department=department or "",
            token=token,
            status="offline",
            registered_at=datetime.utcnow(),
            last_seen=None,
        )
        return rec, token

    async def update_status(
        self, client_id: str, status: str, last_seen: datetime | None = None
    ) -> None:
        if last_seen is not None:
            await self._run(
                "UPDATE clients SET status = ?, last_seen = ? WHERE client_id = ?",
                (status, last_seen.isoformat(), client_id),
            )
        else:
            await self._run(
                "UPDATE clients SET status = ? WHERE client_id = ?",
                (status, client_id),
            )

    async def _run(self, sql: str, params: tuple) -> None:
        async with get_connection(self._db_path) as conn:
            await conn.execute(sql, params)
            await conn.commit()

    async def list_clients(self) -> list[ClientRecord]:
        async with get_connection(self._db_path) as conn:
            cursor = await conn.execute("SELECT * FROM clients")
            rows = await cursor.fetchall()
            return [_row_to_client(r) for r in rows]