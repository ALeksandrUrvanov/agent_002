"""Заявки на регистрацию."""

from datetime import datetime
from typing import Any

from .db import get_connection, next_id, next_id_counter
from .models import Application


def _row_to_application(row) -> Application:
    keys = row.keys() if hasattr(row, "keys") else []
    return Application(
        application_id=row["application_id"],
        tg_user_id=row["tg_user_id"],
        tg_username=row["tg_username"] if "tg_username" in keys else "",
        surname=row["surname"],
        name=row["name"],
        department=row["department"],
        created_at=datetime.fromisoformat(row["created_at"]),
        status=row["status"],
        client_id=row["client_id"],
    )


class ApplicationStore:
    def __init__(self, db_path: str):
        self._db_path = db_path

    async def add(self, tg_user_id: int, tg_username: str, surname: str, name: str, department: str) -> Application:
        now = datetime.utcnow().isoformat()
        async with get_connection(self._db_path) as conn:
            app_id = await next_id_counter(conn, "app", width=3)
            await conn.execute(
                """INSERT INTO applications
                   (application_id, tg_user_id, tg_username, surname, name, department, created_at, status, client_id)
                   VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?)""",
                (app_id, tg_user_id, tg_username.strip(), surname.strip(), name.strip(), department.strip(), now, None),
            )
            await conn.commit()
        return Application(
            application_id=app_id,
            tg_user_id=tg_user_id,
            tg_username=tg_username.strip(),
            surname=surname.strip(),
            name=name.strip(),
            department=department.strip(),
            created_at=datetime.utcnow(),
            status="pending",
            client_id=None,
        )

    async def get(self, application_id: str) -> Application | None:
        async with get_connection(self._db_path) as conn:
            cursor = await conn.execute(
                "SELECT * FROM applications WHERE application_id = ?", (application_id,)
            )
            row = await cursor.fetchone()
            return _row_to_application(row) if row else None

    async def list_pending(self) -> list[Application]:
        async with get_connection(self._db_path) as conn:
            cursor = await conn.execute(
                "SELECT * FROM applications WHERE status = 'pending'"
            )
            rows = await cursor.fetchall()
            return [_row_to_application(r) for r in rows]

    async def approve(
        self, application_id: str, registry, token_length: int = 32
    ) -> tuple[Any, str]:
        app = await self.get(application_id)
        if not app or app.status != "pending":
            raise ValueError("Application not found or not pending")
        rec, token = await registry.add_client(
            app.tg_user_id,
            department=app.department,
            token_length=token_length,
            surname=app.surname,
            name=app.name,
        )
        async with get_connection(self._db_path) as conn:
            await conn.execute(
                "UPDATE applications SET status = 'approved', client_id = ? WHERE application_id = ?",
                (rec.client_id, application_id),
            )
            await conn.commit()
        return rec, token

    async def reject(self, application_id: str) -> None:
        async with get_connection(self._db_path) as conn:
            await conn.execute(
                "UPDATE applications SET status = 'rejected' WHERE application_id = ? AND status = 'pending'",
                (application_id,),
            )
            await conn.commit()

    async def count_rejected_for_user(self, tg_user_id: int) -> int:
        """Количество отклонённых заявок пользователя."""
        async with get_connection(self._db_path) as conn:
            cursor = await conn.execute(
                "SELECT COUNT(*) AS cnt FROM applications WHERE tg_user_id = ? AND status = 'rejected'",
                (tg_user_id,),
            )
            row = await cursor.fetchone()
            return int(row["cnt"]) if row and "cnt" in row.keys() else 0
