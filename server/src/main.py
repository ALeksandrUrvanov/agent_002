"""Точка входа сервера: FastAPI, WS Hub, TG-бот, планировщик."""

import asyncio
import logging
import os
from pathlib import Path

import uvicorn
from fastapi import FastAPI

from .applications import ApplicationStore
from .audit import AuditLogger
from .config import load_config
from .confirmation import ConfirmationManager
from .db import get_db_path, init_db
from .llm_client import LLMClient
from .orchestrator import AgentOrchestrator
from .clients import Registry
from .scheduler import Scheduler
from .bot import TGBot
from .tool_router import ToolRouter
from .ws_hub import WSHub

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


async def main() -> None:
    config_path = os.environ.get("CONFIG_PATH") or str(
        Path(__file__).resolve().parent.parent / "config" / "server_config.yaml"
    )
    config = load_config(config_path)

    db_path = get_db_path(config.storage.db_file)
    await init_db(db_path)

    registry = Registry(db_path)
    audit = AuditLogger(config.audit.log_file, registry=registry)
    retention = getattr(config.audit, "retention_days", 90)
    audit.cleanup_old_entries(max_age_days=retention)
    applications = ApplicationStore(db_path)

    llm = LLMClient(config)
    ws_hub = WSHub(registry, audit)
    confirmation = ConfirmationManager(db_path, config.security.pending_action_ttl_minutes)

    scheduler = Scheduler(db_path, audit)
    await scheduler.load()

    tool_router = ToolRouter(ws_hub, confirmation, scheduler, audit)
    orchestrator = AgentOrchestrator(llm, tool_router, registry, audit, ws_hub, db_path)

    ws_hub.set_on_client_connected(orchestrator.scan_roots_on_connect)
    scheduler.set_orchestrator(orchestrator)
    scheduler.set_ws_hub(ws_hub)
    scheduler.set_confirmation(confirmation)

    tg_bot = TGBot(config, orchestrator, registry, applications, audit, tool_router, ws_hub)
    scheduler.set_telegram_bot(tg_bot.bot)

    app = FastAPI(title="Lombard Agent Server")

    ws_hub.setup_routes(app)

    @app.get("/health")
    async def health() -> dict:
        clients = await registry.list_clients()
        return {
            "status": "ok",
            "clients_online": ws_hub.online_count(),
            "clients_total": len(clients),
            "llm_provider": config.llm.provider,
        }

    server = uvicorn.Server(
        uvicorn.Config(app, host=config.server.host, port=config.server.port)
    )

    logger.info("Starting server on %s:%s", config.server.host, config.server.port)
    await asyncio.gather(
        server.serve(),
        tg_bot.start_polling(),
        scheduler.run_loop(),
    )


if __name__ == "__main__":
    asyncio.run(main())
