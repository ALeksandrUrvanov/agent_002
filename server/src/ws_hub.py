"""WS Hub: подключения клиентов, маршрутизация MCP-запросов."""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime
from typing import TYPE_CHECKING, Any

from fastapi import FastAPI, WebSocket, WebSocketDisconnect

from .config import get_config
from .models import MCPRequest, MCPResponse

if TYPE_CHECKING:
    from .audit import AuditLogger
    from .clients import Registry

logger = logging.getLogger(__name__)


class ClientOfflineError(Exception):
    """Клиент не подключён."""


class WSHub:
    """Хаб WS-подключений клиентов."""

    def __init__(self, registry: Registry, audit: AuditLogger | None = None):
        self._registry = registry
        self._audit = audit
        self._connections: dict[str, Any] = {}
        self._client_timezones: dict[str, str] = {}
        self._pending_responses: dict[str, asyncio.Future] = {}
        self._ping_tasks: dict[str, asyncio.Task] = {}
        self._last_pong: dict[str, float] = {}
        self._on_client_connected: Any = None
        config = get_config()
        self._ws_path = (config.server.ws_path if config else "/ws/agent").strip() or "/ws/agent"

    def set_on_client_connected(self, callback) -> None:
        """Callback(client_id, tg_user_id) вызывается после успешной аутентификации клиента."""
        self._on_client_connected = callback

    def setup_routes(self, app: FastAPI) -> None:
        """Регистрация WS endpoint."""
        @app.websocket(self._ws_path)
        async def ws_endpoint(websocket: WebSocket):
            await self._handle_connection(websocket)

    async def _handle_connection(self, websocket: WebSocket) -> None:
        """Обработка WS-подключения."""
        await websocket.accept()
        client_id: str | None = None
        try:
            raw = await asyncio.wait_for(websocket.receive_text(), timeout=30.0)
            msg = json.loads(raw)
            msg_type = msg.get("type")
            payload = msg.get("payload") or {}
            if msg_type != "auth":
                await websocket.send_json({"type": "auth_fail", "payload": {"reason": "expected auth"}})
                return
            token = payload.get("token", "")
            record = await self._registry.get_by_token(token)
            if not record:
                await websocket.send_json({"type": "auth_fail", "payload": {"reason": "invalid token"}})
                return
            client_id = record.client_id
            tz = (payload.get("timezone") or "").strip() or None
            if tz:
                self._client_timezones[client_id] = tz
            self._connections[client_id] = websocket
            await self._registry.update_status(client_id, "online", datetime.utcnow())
            await websocket.send_json({"type": "auth_ok", "payload": {"client_id": client_id}})
            if self._audit is not None:
                try:
                    await self._audit.log(
                        "CLIENT_CONNECTED",
                        client_id,
                        record.tg_user_id,
                        details=f"client_id={client_id}",
                    )
                except (OSError, RuntimeError, ValueError, TypeError, KeyError) as e:
                    logger.warning("Audit CLIENT_CONNECTED failed for %s: %s", client_id, e)

            self._last_pong[client_id] = asyncio.get_event_loop().time()
            ping_task = asyncio.create_task(self._ping_loop(client_id, websocket))
            self._ping_tasks[client_id] = ping_task
            if self._on_client_connected is not None:
                asyncio.create_task(self._on_client_connected(client_id, record.tg_user_id))

            while True:
                raw = await websocket.receive_text()
                data = json.loads(raw)
                msg_type = data.get("type")
                payload = data.get("payload") or {}
                if msg_type == "pong":
                    self._last_pong[client_id] = asyncio.get_event_loop().time()
                    continue
                if msg_type == "mcp_response":
                    req_id = payload.get("id")
                    if req_id and req_id in self._pending_responses:
                        fut = self._pending_responses.get(req_id)
                        if fut is not None and not fut.done():
                            try:
                                resp = MCPResponse(
                                    jsonrpc=payload.get("jsonrpc", "2.0"),
                                    id=payload.get("id", ""),
                                    result=payload.get("result"),
                                    error=payload.get("error"),
                                )
                                fut.set_result(resp)
                            except (ValueError, TypeError, KeyError) as e:
                                fut.set_exception(e)
                        if req_id in self._pending_responses:
                            del self._pending_responses[req_id]
        except WebSocketDisconnect:
            pass
        except asyncio.TimeoutError:
            logger.warning("Auth timeout for connection")
        except (OSError, ConnectionError, RuntimeError, ValueError, json.JSONDecodeError) as e:
            logger.exception("WS connection error: %s", e)
        finally:
            if client_id:
                if client_id in self._connections:
                    del self._connections[client_id]
                self._last_pong.pop(client_id, None)
                task = self._ping_tasks.pop(client_id, None)
                if task and not task.done():
                    task.cancel()
                if self._registry is not None:
                    await self._registry.update_status(client_id, "offline", datetime.utcnow())
                rec = await self._registry.get_by_client_id(client_id) if self._registry else None
                if self._audit is not None and rec is not None:
                    try:
                        await self._audit.log("CLIENT_DISCONNECTED", client_id, rec.tg_user_id)
                    except (OSError, RuntimeError, ValueError, TypeError, KeyError) as e:
                        logger.warning("Audit CLIENT_DISCONNECTED failed for %s: %s", client_id, e)
            try:
                await websocket.close()
            except (OSError, RuntimeError):
                pass

    async def _ping_loop(self, client_id: str, websocket: WebSocket) -> None:
        """Ping каждые 30 сек; pong-таймаут определяется по _last_pong — без перехвата сообщений."""
        ping_interval = 30.0
        pong_timeout = 10.0
        try:
            while client_id in self._connections:
                await asyncio.sleep(ping_interval)
                if client_id not in self._connections:
                    break
                try:
                    await websocket.send_json({"type": "ping", "payload": {}})
                except (OSError, ConnectionError, RuntimeError):
                    break
                await asyncio.sleep(pong_timeout)
                if client_id not in self._connections:
                    break
                elapsed = asyncio.get_event_loop().time() - self._last_pong.get(client_id, 0)
                if elapsed > ping_interval + pong_timeout:
                    logger.warning("No pong from client %s, closing", client_id)
                    self._connections.pop(client_id, None)
                    try:
                        await websocket.close()
                    except (OSError, RuntimeError):
                        pass
                    break
        except asyncio.CancelledError:
            pass
        except (OSError, ConnectionError, RuntimeError) as e:
            logger.warning("Ping loop error for %s: %s", client_id, e)

    async def send_mcp_request(self, client_id: str, mcp_request: MCPRequest) -> MCPResponse:
        """Отправить MCP-запрос клиенту, ждать ответ (timeout 60 сек)."""
        ws = self._connections.get(client_id)
        if not ws:
            raise ClientOfflineError(f"Client {client_id} is offline")
        req_id = mcp_request.id
        future: asyncio.Future[MCPResponse] = asyncio.get_event_loop().create_future()
        self._pending_responses[req_id] = future
        try:
            await ws.send_json({
                "type": "mcp_request",
                "payload": mcp_request.model_dump(mode="json"),
            })
            return await asyncio.wait_for(future, timeout=60.0)
        finally:
            if req_id in self._pending_responses:
                del self._pending_responses[req_id]

    def is_online(self, client_id: str) -> bool:
        """Проверить, подключён ли клиент."""
        return client_id in self._connections

    def online_count(self) -> int:
        """Количество подключённых клиентов."""
        return len(self._connections)

    def get_client_timezone(self, client_id: str) -> str | None:
        """Часовой пояс клиента (из auth payload) или None."""
        return self._client_timezones.get(client_id)


