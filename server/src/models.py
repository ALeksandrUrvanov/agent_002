"""Модели данных сервера."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field, computed_field


class ClientRecord(BaseModel):
    client_id: str
    tg_user_id: int
    tg_chat_id: int | None = None
    surname: str = ""
    name: str = ""
    department: str = ""
    token: str
    status: str
    registered_at: datetime
    last_seen: datetime | None = None

    @computed_field
    @property
    def display_name(self) -> str:
        return f"{self.surname} {self.name}".strip() or f"User_{self.tg_user_id}"


class Application(BaseModel):
    """Заявка на регистрацию (ожидает одобрения админом)."""

    application_id: str
    tg_user_id: int
    tg_username: str = ""
    surname: str
    name: str
    department: str
    created_at: datetime
    status: str
    client_id: str | None = None


class PendingAction(BaseModel):
    """Ожидающее подтверждения действие."""

    action_id: str
    client_id: str
    tg_user_id: int
    tool_name: str
    tool_args: dict
    preview_text: str
    status: str
    created_at: datetime
    expires_at: datetime
    tg_message_id: int | None = None


class ScheduledTask(BaseModel):
    """Запланированная задача."""

    task_id: str
    client_id: str
    tg_user_id: int
    task_type: str
    cron_expr: str | None = None
    run_at: datetime | None = None
    action_prompt: str
    allowed_tools: list[str]
    status: str
    created_at: datetime
    last_run: datetime | None = None
    next_run: datetime | None = None


class AuditEntry(BaseModel):
    timestamp: datetime
    event_type: str
    client_id: str
    tg_user_id: int
    user: str | None = None
    surname: str | None = None
    name: str | None = None
    department: str | None = None
    tool_name: str | None = None
    tool_args: dict | None = None
    target_path: str | None = None
    result: str = "success"
    details: str | None = None
    request_id: str = ""


class MCPRequest(BaseModel):
    """Запрос MCP (JSON-RPC 2.0)."""

    jsonrpc: str = "2.0"
    id: str
    method: str
    params: dict


class MCPResponse(BaseModel):
    """Ответ MCP (JSON-RPC 2.0)."""

    jsonrpc: str = "2.0"
    id: str
    result: dict | None = None
    error: dict | None = None


class WSMessage(BaseModel):
    """Сообщение по WebSocket."""

    type: str
    payload: dict = Field(default_factory=dict)
