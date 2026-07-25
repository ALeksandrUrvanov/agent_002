"""Загрузка и валидация конфигурации клиента."""

import os
import re
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field


def _substitute_env(value: Any) -> Any:
    """Рекурсивно подставляет переменные окружения ${VAR} в строках."""
    if isinstance(value, str):
        pattern = re.compile(r"\$\{([^}]+)}")
        return pattern.sub(lambda m: os.environ.get(m.group(1), ""), value)
    if isinstance(value, dict):
        return {k: _substitute_env(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_substitute_env(item) for item in value]
    return value


class ServerSection(BaseModel):
    ws_url: str = ""
    token: str = ""
    timezone: str = "Europe/Moscow"
    reconnect_interval_seconds: int = 5
    ping_interval_seconds: int = 30


class AccessSection(BaseModel):
    allowed_roots: list[str] = Field(default_factory=list)
    denied_paths: list[str] = Field(default_factory=list)
    allowed_extensions: list[str] = Field(default_factory=list)
    max_file_size_mb: int = 50
    max_tree_depth: int = 10
    max_items_per_ls: int = 100
    max_text_extract_chars: int = 50000


class ClientConfig(BaseModel):
    """Конфигурация клиента (валидированная)."""

    server: ServerSection = Field(default_factory=ServerSection)
    access: AccessSection = Field(default_factory=AccessSection)


def load_client_config(config_path: str | Path) -> ClientConfig:
    """Загрузить конфиг клиента из YAML с подстановкой переменных окружения."""
    path = Path(config_path)
    if not path.exists():
        raise FileNotFoundError(f"Config file not found: {config_path}")

    with open(path, encoding="utf-8") as f:
        raw = yaml.safe_load(f) or {}

    raw = _substitute_env(raw)
    config = ClientConfig(
        server=raw.get("server", {}),
        access=raw.get("access", {}),
    )

    if not config.server.ws_url or not config.server.token:
        raise ValueError("server.ws_url and server.token must be set")
    if not config.access.allowed_roots:
        raise ValueError("access.allowed_roots must contain at least one path")

    return config
