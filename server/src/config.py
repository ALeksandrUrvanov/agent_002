"""Загрузка и валидация конфига сервера."""

import os
import re
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field


def _substitute_env(value: Any) -> Any:
    """Подстановка ${VAR} из окружения."""
    if isinstance(value, str):
        pattern = re.compile(r"\$\{([^}]+)}")
        return pattern.sub(lambda m: os.environ.get(m.group(1), ""), value)
    if isinstance(value, dict):
        return {k: _substitute_env(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_substitute_env(item) for item in value]
    return value


class ServerSection(BaseModel):
    host: str = "0.0.0.0"
    port: int = 8080
    ws_path: str = "/ws/agent"


class OpenRouterSection(BaseModel):
    base_url: str = "https://openrouter.ai/api/v1"
    api_key: str = ""
    model: str = "google/gemini-3.1-pro-preview"


class LocalLLMSection(BaseModel):
    base_url: str = "http://host.docker.internal:8001/v1"
    api_key: str = "sk-no-key-required"
    model: str = "qwen3.5-35b-a3b"
    # Qwen (vLLM и др.): см. AGENT_CONNECT.md — chat_template_kwargs.enable_thinking
    enable_thinking: bool = False


class LLMSection(BaseModel):
    provider: str = "openrouter"
    temperature: float = 0.2
    # Если provider=local: после неудачи локального Qwen один проход через OpenRouter (нужен ключ).
    fallback_to_openrouter: bool = False
    openrouter: OpenRouterSection = Field(default_factory=OpenRouterSection)
    local: LocalLLMSection = Field(default_factory=LocalLLMSection)


class TelegramSection(BaseModel):
    bot_token: str = ""
    admin_ids: list[int] = Field(default_factory=list)


class SecuritySection(BaseModel):
    token_length: int = 32
    pending_action_ttl_minutes: int = 1440
    max_requests_per_minute: int = 20


class SchedulerSection(BaseModel):
    check_interval_seconds: int = 60
    # Секунды после начала минуты next_run, с которых разрешён запуск (0 — сразу при наступлении времени).
    start_offset_seconds: float = 0.0
    # Окно джиттера: next_run считается «наступившим», если не позже now + grace (сек).
    due_grace_seconds: float = 2.0
    allowed_tools_in_schedule: list[str] = Field(
        default_factory=lambda: [
            "list_folder",
            "find_files",
            "find_folders",
            "search_in_files",
            "read_file",
            "create_folder",
            "write_note",
            "move_file",
            "move_files",
            "move_folder",
            "move_folders",
            "copy_file",
            "copy_files",
            "copy_folder",
            "copy_folders",
            "rename_path",
            "edit_file",
            "delete_file",
            "delete_files",
            "delete_folder",
            "delete_folders",
            "delete_paths",
            "stat_path",
            "get_file_info",
            "list_scheduled_tasks",
        ]
    )


class AuditSection(BaseModel):
    log_file: str = "/app/db/audit.jsonl"
    log_level: str = "info"
    retention_days: int = 90


class StorageSection(BaseModel):
    db_file: str = "/app/db/agent.db"


class ToolsSection(BaseModel):
    """Общие инструменты для всех + дополнительные по отделам."""
    common: list[str] = Field(
        default_factory=lambda: [
            "list_folder", "find_files", "find_folders", "search_in_files", "read_file",
            "create_folder", "get_file_info", "list_scheduled_tasks", "write_note",
            "stat_path", "edit_file",
            "move_file", "move_files", "move_folder", "move_folders",
            "copy_file", "copy_files", "copy_folder", "copy_folders", "rename_path",
            "delete_file", "delete_files", "delete_folder",
            "delete_folders",
            "delete_paths",
            "schedule_task", "schedule_once", "update_task", "cancel_task",
        ]
    )
    by_department: dict[str, list[str]] = Field(default_factory=dict)


class ServerConfig(BaseModel):
    timezone: str = "Europe/Moscow"
    server: ServerSection = Field(default_factory=ServerSection)
    llm: LLMSection = Field(default_factory=LLMSection)
    telegram: TelegramSection = Field(default_factory=TelegramSection)
    security: SecuritySection = Field(default_factory=SecuritySection)
    scheduler: SchedulerSection = Field(default_factory=SchedulerSection)
    audit: AuditSection = Field(default_factory=AuditSection)
    storage: StorageSection = Field(default_factory=StorageSection)
    tools: ToolsSection = Field(default_factory=ToolsSection)


_config_instance: ServerConfig | None = None


def load_config(config_path: str | Path) -> ServerConfig:
    """Загрузить конфиг из YAML с подстановкой ${VAR}."""
    global _config_instance
    if _config_instance is not None:
        return _config_instance

    path = Path(config_path)
    if not path.exists():
        raise FileNotFoundError(f"Config file not found: {config_path}")

    with open(path, encoding="utf-8") as f:
        raw = yaml.safe_load(f) or {}

    raw = _substitute_env(raw)
    _config_instance = ServerConfig(
        timezone=raw.get("timezone", "Europe/Moscow"),
        server=raw.get("server", {}),
        llm=raw.get("llm", {}),
        telegram=raw.get("telegram", {}),
        security=raw.get("security", {}),
        scheduler=raw.get("scheduler", {}),
        audit=raw.get("audit", {}),
        storage=raw.get("storage", {}),
        tools=raw.get("tools", {}),
    )

    llm = _config_instance.llm
    if llm.provider == "openrouter" and not llm.openrouter.api_key:
        raise ValueError("OPENROUTER_API_KEY must be set when llm.provider is 'openrouter'")
    if llm.provider == "local" and llm.fallback_to_openrouter and not llm.openrouter.api_key:
        raise ValueError(
            "OPENROUTER_API_KEY must be set when llm.provider is 'local' and llm.fallback_to_openrouter is true"
        )
    if not _config_instance.telegram.bot_token:
        raise ValueError("TG_BOT_TOKEN must be set in telegram.bot_token or environment")

    return _config_instance


def get_config() -> ServerConfig | None:
    """Возвращает текущий конфиг или None."""
    return _config_instance


def get_tool_names_for_department(config: ServerConfig, department: str) -> list[str]:
    """Список имён инструментов для отдела: common + by_department[отдел]. Пустой common = все инструменты не заданы (вызовующий подставит полный список)."""
    common = list(config.tools.common) if config.tools.common else []
    dept_key = (department or "").strip()
    extra = list(config.tools.by_department.get(dept_key, [])) if config.tools.by_department else []
    seen = set()
    out = []
    for name in common + extra:
        if name and name not in seen:
            seen.add(name)
            out.append(name)
    return out
