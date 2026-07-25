"""Клиент LLM: локальный Qwen (OpenAI-совместимый) и/или OpenRouter."""

import asyncio
import logging
from typing import Any

from openai import AsyncOpenAI

from .config import get_config

logger = logging.getLogger(__name__)

MAX_RETRIES = 5
RETRY_DELAY_SEC = 2.0


def _is_retryable(err: Exception) -> bool:
    s = str(err).lower()
    if "timeout" in s or "429" in s or "rate" in s:
        return True
    if "503" in s or "502" in s or "500" in s or "connection" in s:
        return True
    if "failed_precondition" in s or "location is not supported" in s or "user location is not supported" in s:
        return True
    return False


class LLMClient:
    """Вызовы к LLM: primary local Qwen или OpenRouter; опционально fallback на OpenRouter."""

    def __init__(self, config: Any | None = None):
        cfg = config or get_config()
        if not cfg:
            raise ValueError("LLM config not available")
        self._config = cfg
        self._provider = cfg.llm.provider
        self._fallback_openrouter = bool(
            getattr(cfg.llm, "fallback_to_openrouter", False) and self._provider == "local"
        )
        self._local_enable_thinking = bool(getattr(cfg.llm.local, "enable_thinking", False))

        if self._provider == "openrouter":
            self._primary = self._make_openrouter_client(cfg)
            self._primary_model = cfg.llm.openrouter.model
            self._fallback = None
            self._fallback_model = None
        elif self._provider == "local":
            self._primary = self._make_local_client(cfg)
            self._primary_model = cfg.llm.local.model
            if self._fallback_openrouter:
                self._fallback = self._make_openrouter_client(cfg)
                self._fallback_model = cfg.llm.openrouter.model
            else:
                self._fallback = None
                self._fallback_model = None
        else:
            raise ValueError(f"Unsupported llm.provider: {self._provider!r}")

    @staticmethod
    def _make_openrouter_client(cfg: Any) -> AsyncOpenAI:
        return AsyncOpenAI(
            base_url=cfg.llm.openrouter.base_url,
            api_key=cfg.llm.openrouter.api_key or " ",
            default_headers={
                "HTTP-Referer": "http://lombard_agent",
                "X-Title": "Lombard Agent",
            },
        )

    @staticmethod
    def _make_local_client(cfg: Any) -> AsyncOpenAI:
        return AsyncOpenAI(
            base_url=cfg.llm.local.base_url,
            api_key=cfg.llm.local.api_key or " ",
        )

    @staticmethod
    def _base_kwargs(
            messages: list[dict[str, Any]],
        tools: list[dict] | None,
        temperature: float,
        max_tokens: int,
    ) -> dict[str, Any]:
        kwargs: dict[str, Any] = {
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "top_p": 0.8,
        }
        if tools:
            kwargs["tools"] = tools
            kwargs["tool_choice"] = "auto"
        return kwargs

    async def _chat_with_client(
        self,
        client: AsyncOpenAI,
        model: str,
        messages: list[dict[str, Any]],
        tools: list[dict] | None,
        temperature: float,
        max_tokens: int,
        *,
        qwen_extras: bool,
    ) -> Any:
        kwargs = self._base_kwargs(messages, tools, temperature, max_tokens)
        kwargs["model"] = model
        if qwen_extras:
            kwargs["extra_body"] = {
                "chat_template_kwargs": {"enable_thinking": self._local_enable_thinking},
            }
        return await client.chat.completions.create(**kwargs)

    async def _retry_loop(
        self,
        label: str,
        client: AsyncOpenAI,
        model: str,
        messages: list[dict[str, Any]],
        tools: list[dict] | None,
        temperature: float,
        max_tokens: int,
        *,
        qwen_extras: bool,
    ) -> Any:
        last_err: Exception | None = None
        for attempt in range(MAX_RETRIES):
            try:
                return await self._chat_with_client(
                    client,
                    model,
                    messages,
                    tools,
                    temperature,
                    max_tokens,
                    qwen_extras=qwen_extras,
                )
            except Exception as e:
                last_err = e
                if attempt < MAX_RETRIES - 1 and _is_retryable(e):
                    logger.warning(
                        "LLM %s attempt %s/%s failed: %s; retry in %.1fs",
                        label,
                        attempt + 1,
                        MAX_RETRIES,
                        e,
                        RETRY_DELAY_SEC,
                    )
                    await asyncio.sleep(RETRY_DELAY_SEC)
                    continue
                break
        assert last_err is not None
        raise last_err

    async def chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict] | None = None,
        temperature: float | None = None,
        max_tokens: int = 4096,
    ) -> Any:
        effective_temperature = (
            float(temperature)
            if temperature is not None
            else float(getattr(self._config.llm, "temperature", 0.2))
        )

        if self._provider == "openrouter":
            return await self._retry_loop(
                "openrouter",
                self._primary,
                self._primary_model,
                messages,
                tools,
                effective_temperature,
                max_tokens,
                qwen_extras=False,
            )

        # local primary
        try:
            return await self._retry_loop(
                "local",
                self._primary,
                self._primary_model,
                messages,
                tools,
                effective_temperature,
                max_tokens,
                qwen_extras=True,
            )
        except Exception as e:
            if not self._fallback or self._fallback is None:
                raise
            logger.warning(
                "LLM local Qwen failed after retries; falling back to OpenRouter (%s): %s",
                self._fallback_model,
                e,
            )
            return await self._retry_loop(
                "openrouter_fallback",
                self._fallback,
                self._fallback_model,
                messages,
                tools,
                effective_temperature,
                max_tokens,
                qwen_extras=False,
            )
