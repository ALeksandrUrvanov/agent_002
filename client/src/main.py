"""Точка входа клиента: подключение к серверу и обработка MCP-запросов."""

import asyncio
import logging
import os
import sys
from pathlib import Path

from .config import load_client_config
from .mcp_handler import MCPHandler
from .tools import build_registry, make_context
from .ws_client import WSClient


def _find_config_path() -> Path:
    """Найти config: --config путь, текущая директория, рядом с .exe."""
    args = sys.argv[1:]
    for i, a in enumerate(args):
        if a == "--config" and i + 1 < len(args):
            return Path(args[i + 1])
    cwd = Path.cwd()
    for name in ("config.yaml", "client_config.yaml", "config/client_config.yaml"):
        p = cwd / name
        if p.exists():
            return p
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        for name in ("config.yaml", "client_config.yaml"):
            p = exe_dir / name
            if p.exists():
                return p
    return cwd / "config" / "client_config.yaml"


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s:%(name)s:%(message)s")

    if "--install" in sys.argv:
        print("Для установки как службы Windows используйте NSSM:")
        print("  nssm install LombardAgent <путь к lombard_agent.exe>")
        print("  nssm set LombardAgent AppDirectory <директория с config.yaml>")
        print("  nssm start LombardAgent")
        sys.exit(0)

    config_path = _find_config_path()
    if not config_path.exists():
        print(f"Ошибка: конфиг не найден: {config_path}")
        print("Укажите путь: lombard_agent.exe --config path/to/config.yaml")
        sys.exit(1)

    config = load_client_config(config_path)

    for root in config.access.allowed_roots:
        if not os.path.exists(root):
            print(f"WARNING: Папка не существует: {root}")

    ctx = make_context(config)
    registry = build_registry(ctx)
    mcp_handler = MCPHandler(registry)
    ws_client = WSClient(config.server, mcp_handler)

    print("Lombard Agent v1.0.0")
    print(f"Подключаюсь к серверу: {config.server.ws_url}")
    print(f"Разрешённые папки: {config.access.allowed_roots}")
    print()

    asyncio.run(ws_client.run_forever())


if __name__ == "__main__":
    main()
