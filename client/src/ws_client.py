"""WebSocket-клиент для подключения к серверу."""

import asyncio
import json
import logging
import signal
from typing import TYPE_CHECKING, Any, Protocol

from websockets.asyncio.client import connect

from .config import ServerSection

if TYPE_CHECKING:
    from .mcp_handler import MCPHandler

logger = logging.getLogger(__name__)


class _MCPHandlerProtocol(Protocol):
    def handle(self, request: dict[str, Any]) -> dict[str, Any]: ...


class WSClient:
    """Клиент WebSocket: подключение к серверу, auth, приём MCP-запросов."""

    def __init__(self, server_config: ServerSection, mcp_handler: _MCPHandlerProtocol):
        self._ws_url = server_config.ws_url
        self._token = server_config.token
        self._timezone = getattr(server_config, "timezone", "Europe/Moscow") or "Europe/Moscow"
        self._reconnect_interval = server_config.reconnect_interval_seconds
        self._ping_interval = server_config.ping_interval_seconds
        self._mcp_handler = mcp_handler
        self._ws = None  # ClientConnection
        self._connected = False
        self._shutdown = False

    async def connect(self) -> bool:
        """Подключиться к серверу, отправить auth, дождаться auth_ok/auth_fail."""
        try:
            self._ws = await connect(
                self._ws_url,
                ping_interval=None,
                close_timeout=5,
                open_timeout=15,
            )
            await self._ws.send(json.dumps({
                "type": "auth",
                "payload": {"token": self._token, "timezone": self._timezone},
            }))
            raw = await asyncio.wait_for(self._ws.recv(), timeout=15.0)
            msg = json.loads(raw)
            if msg.get("type") == "auth_ok":
                self._connected = True
                logger.info("Connected and authenticated")
                return True
            logger.warning("Auth failed: %s", msg.get("payload", {}))
            await self._ws.close()
            return False
        except (OSError, asyncio.TimeoutError, json.JSONDecodeError, ValueError) as e:
            logger.warning("Connect failed: %s", e)
            if self._ws:
                try:
                    await self._ws.close()
                except (OSError, RuntimeError):
                    pass
                self._ws = None
            return False

    async def _listen_loop(self) -> None:
        """Бесконечный цикл: читать сообщения, ping->pong, mcp_request->handler->mcp_response."""
        if not self._ws or not self._connected:
            return
        try:
            async for raw in self._ws:
                if self._shutdown:
                    break
                try:
                    data = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                msg_type = data.get("type")
                payload = data.get("payload") or {}
                if msg_type == "ping":
                    await self._ws.send(json.dumps({"type": "pong", "payload": {}}))
                    continue
                if msg_type == "mcp_request":
                    req_id = payload.get("id")
                    try:
                        result = await asyncio.to_thread(self._mcp_handler.handle, payload)
                        resp = {
                            "jsonrpc": "2.0",
                            "id": req_id,
                            "result": result,
                            "error": None,
                        }
                    except (ValueError, TypeError, RuntimeError, OSError, KeyError) as e:
                        logger.exception("MCP handle error: %s", e)
                        resp = {
                            "jsonrpc": "2.0",
                            "id": req_id,
                            "result": None,
                            "error": {"code": -1, "message": str(e)},
                        }
                    await self._ws.send(json.dumps({
                        "type": "mcp_response",
                        "payload": resp,
                    }))
        except (OSError, ConnectionError, RuntimeError) as e:
            logger.info("Connection closed or error: %s", e)
            self._connected = False

    async def run_forever(self) -> None:
        """Подключиться и слушать; при обрыве — переподключение с экспоненциальным backoff."""
        loop = asyncio.get_event_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            try:
                loop.add_signal_handler(sig, self._set_shutdown)
            except NotImplementedError:
                pass

        backoff = self._reconnect_interval
        max_backoff = 30
        try:
            while not self._shutdown:
                ok = await self.connect()
                if not ok:
                    logger.info("Reconnecting in %s s...", backoff)
                    await asyncio.sleep(backoff)
                    backoff = min(backoff * 2, max_backoff)
                    continue
                backoff = self._reconnect_interval
                await self._listen_loop()
                self._ws = None
                if self._shutdown:
                    break
                logger.info("Reconnecting in %s s...", backoff)
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, max_backoff)
        except KeyboardInterrupt:
            self._shutdown = True
            logger.info("Shutting down...")

    def _set_shutdown(self) -> None:
        self._shutdown = True