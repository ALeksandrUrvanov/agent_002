# Lombard Agent

Telegram-бот-агент: LLM управляет файлами на Windows-ПК пользователя через WebSocket и MCP-инструменты.

## Stack

- **Server:** Python 3.12, FastAPI, Uvicorn, aiogram 3, OpenAI SDK (OpenRouter), SQLite, PyYAML, python-docx
- **Client:** Python, WebSocket client, PyInstaller (сборка `.exe`)
- **LLM (default):** `google/gemini-3-flash-preview` via OpenRouter
- **Infra:** Docker (server), reverse WebSocket `client → server`

## Pipeline

1. Пользователь пишет боту в Telegram.
2. LLM выбирает MCP-инструмент (список/поиск/чтение/правка файлов и т.д.).
3. Сервер вызывает инструмент на подключённом Windows-клиенте по WebSocket.
4. Опасные операции требуют подтверждения в Telegram.

## Run

```bash
# server
cd server && pip install -r requirements.txt
export TG_BOT_TOKEN=... OPENROUTER_API_KEY=...
python -m src.main   # :8080

# client (Windows)
cd client && pip install -r requirements.txt
python -m src.main --config config/client_config.yaml
```

Docker: `docker build -t lombard-agent .` и `docker run --env-file .env -p 8080:8080 lombard-agent`.

## Config

| Variable | Required | Notes |
|----------|----------|-------|
| `TG_BOT_TOKEN` | yes | Telegram bot |
| `OPENROUTER_API_KEY` | yes* | если выбран OpenRouter |
| `LOMBARD_DEBUG_PATHS` | no | debug путей на клиенте |

Конфиг сервера: `server/config/server_config.yaml`. Клиент: `client/config/client_config.yaml` (`ws_url`, `token`, `allowed_roots`).

## Notes

- В репозитории нет секретов и пользовательских данных.
