"""Единая SQLite: клиенты, заявки, подтверждения, задачи, история диалога."""

import json
import logging
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path

import aiosqlite

logger = logging.getLogger(__name__)

DEFAULT_DB_PATH = "/app/db/agent.db"


def next_id(prefix: str, existing: set[str], width: int = 3) -> str:
    """Генерация уникального ID по префиксу и списку существующих."""
    for i in range(1, 10000):
        candidate = f"{prefix}_{i:0{width}d}"
        if candidate not in existing:
            return candidate
    raise RuntimeError("Could not generate unique ID")


def get_db_path(db_file: str = "") -> str:
    return db_file.strip() or DEFAULT_DB_PATH


SCHEMA = """
CREATE TABLE IF NOT EXISTS counters (
    name TEXT PRIMARY KEY,
    value INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS clients (
    client_id TEXT PRIMARY KEY,
    tg_user_id INTEGER NOT NULL,
    tg_chat_id INTEGER,
    surname TEXT NOT NULL DEFAULT '',
    name TEXT NOT NULL DEFAULT '',
    department TEXT NOT NULL DEFAULT '',
    token TEXT NOT NULL,
    status TEXT NOT NULL,
    registered_at TEXT NOT NULL,
    last_seen TEXT
);

CREATE TABLE IF NOT EXISTS applications (
    application_id TEXT PRIMARY KEY,
    tg_user_id INTEGER NOT NULL,
    tg_username TEXT NOT NULL DEFAULT '',
    surname TEXT NOT NULL,
    name TEXT NOT NULL,
    department TEXT NOT NULL,
    created_at TEXT NOT NULL,
    status TEXT NOT NULL,
    client_id TEXT
);

CREATE TABLE IF NOT EXISTS pending_actions (
    action_id TEXT PRIMARY KEY,
    client_id TEXT NOT NULL,
    tg_user_id INTEGER NOT NULL,
    tool_name TEXT NOT NULL,
    tool_args TEXT NOT NULL,
    preview_text TEXT NOT NULL,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    tg_message_id INTEGER
);

CREATE TABLE IF NOT EXISTS scheduled_tasks (
    task_id TEXT PRIMARY KEY,
    client_id TEXT NOT NULL,
    tg_user_id INTEGER NOT NULL,
    task_type TEXT NOT NULL,
    cron_expr TEXT,
    run_at TEXT,
    action_prompt TEXT NOT NULL,
    allowed_tools TEXT NOT NULL,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    last_run TEXT,
    next_run TEXT
);

CREATE TABLE IF NOT EXISTS conversation (
    tg_user_id INTEGER PRIMARY KEY,
    messages TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""


@asynccontextmanager
async def get_connection(db_path: str):
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = await aiosqlite.connect(db_path)
    conn.row_factory = aiosqlite.Row
    try:
        yield conn
    finally:
        await conn.close()


async def next_id_counter(conn, prefix: str, width: int = 4) -> str:
    """Атомарный автоинкремент через таблицу counters."""
    await conn.execute(
        "INSERT INTO counters (name, value) VALUES (?, 1) "
        "ON CONFLICT(name) DO UPDATE SET value = value + 1",
        (prefix,),
    )
    cursor = await conn.execute("SELECT value FROM counters WHERE name = ?", (prefix,))
    row = await cursor.fetchone()
    return f"{prefix}_{row[0]:0{width}d}"


async def init_db(db_path: str) -> None:
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    async with aiosqlite.connect(db_path) as conn:
        await conn.executescript(SCHEMA)
        await conn.execute("PRAGMA journal_mode=WAL")
        # Миграции для существующих БД
        try:
            await conn.execute("ALTER TABLE applications ADD COLUMN tg_username TEXT NOT NULL DEFAULT ''")
            await conn.commit()
            logger.info("Migration: added tg_username to applications")
        except aiosqlite.OperationalError:
            pass  # Колонка уже существует
        # Инициализация счётчика заявок из текущего максимума
        cursor = await conn.execute(
            "SELECT MAX(CAST(REPLACE(application_id, 'app_', '') AS INTEGER)) FROM applications"
        )
        row = await cursor.fetchone()
        max_val = row[0] or 0
        await conn.execute(
            "INSERT INTO counters (name, value) VALUES ('app', ?) "
            "ON CONFLICT(name) DO UPDATE SET value = MAX(value, ?)",
            (max_val, max_val),
        )
        # Инициализация счётчика задач из текущего максимума
        cursor = await conn.execute(
            "SELECT MAX(CAST(REPLACE(task_id, 'task_', '') AS INTEGER)) FROM scheduled_tasks"
        )
        row = await cursor.fetchone()
        max_task_val = row[0] or 0
        await conn.execute(
            "INSERT INTO counters (name, value) VALUES ('task', ?) "
            "ON CONFLICT(name) DO UPDATE SET value = MAX(value, ?)",
            (max_task_val, max_task_val),
        )
        # Инициализация счётчика подтверждений из текущего максимума
        cursor = await conn.execute(
            "SELECT MAX(CAST(REPLACE(action_id, 'pa_', '') AS INTEGER)) FROM pending_actions"
        )
        row = await cursor.fetchone()
        max_pa_val = row[0] or 0
        await conn.execute(
            "INSERT INTO counters (name, value) VALUES ('pa', ?) "
            "ON CONFLICT(name) DO UPDATE SET value = MAX(value, ?)",
            (max_pa_val, max_pa_val),
        )
        await conn.commit()
    logger.info("DB initialized: %s", db_path)


async def load_conversation(db_path: str, tg_user_id: int) -> list:
    """Загрузить последние сообщения диалога."""
    async with get_connection(db_path) as conn:
        cursor = await conn.execute(
            "SELECT messages FROM conversation WHERE tg_user_id = ?", (tg_user_id,)
        )
        row = await cursor.fetchone()
    if not row or not row[0]:
        return []
    try:
        out = json.loads(row[0])
        return out if isinstance(out, list) else []
    except (TypeError, json.JSONDecodeError):
        return []


async def save_conversation(db_path: str, tg_user_id: int, messages: list, max_messages: int = 20) -> None:
    """Сохранить историю диалога (обрезать до max_messages)."""
    trimmed = messages[-max_messages:] if len(messages) > max_messages else messages
    now = datetime.utcnow().isoformat()
    data = json.dumps(trimmed, ensure_ascii=False)
    async with get_connection(db_path) as conn:
        await conn.execute(
            """INSERT INTO conversation (tg_user_id, messages, updated_at) VALUES (?, ?, ?)
               ON CONFLICT(tg_user_id) DO UPDATE SET messages = ?, updated_at = ?""",
            (tg_user_id, data, now, data, now),
        )
        await conn.commit()


async def delete_conversation(db_path: str, tg_user_id: int) -> None:
    async with get_connection(db_path) as conn:
        await conn.execute("DELETE FROM conversation WHERE tg_user_id = ?", (tg_user_id,))
        await conn.commit()
