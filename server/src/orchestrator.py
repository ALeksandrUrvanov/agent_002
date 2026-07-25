"""Оркестратор: LLM-цикл, вызов инструментов, история диалога."""

import asyncio
import json
import logging
import re
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from .config import get_config, get_tool_names_for_department
from .db import load_conversation, save_conversation, delete_conversation
from .orchestration.intents import (
    batch_source_kind_hint,
    batch_sources_hints,
    create_folder_path_hint,
    delete_source_hint,
    delete_sources_hints,
    effective_required_tools,
    find_target_hint,
    list_path_hint,
    rename_source_hint,
    transfer_destination_hint,
    transfer_source_hint,
    transfer_sources_hints,
    typed_files_category_hint,
)
from .orchestration.path_context import PathHintContext
from .orchestration.policies import (
    FS_MUTATION_TOOLS,
    FS_REFRESH_TOOLS,
    SCHEDULER_MUTATION_TOOL_NAMES,
    build_create_folder_system_message,
    build_file_policy,
    build_forced_scheduler_tool_prompt,
    build_forced_tool_prompt,
    build_refresh_system_message,
    build_verify_system_message,
    message_requests_scheduled_tasks_list,
    message_targets_scheduler_task_mutation,
    schedule_list_only_should_be_rejected,
    schedule_tool_enforcement_needed,
)
from .orchestration.renderers import (
    extract_tool_payload,
    humanize_confirmed_result,
    render_action_tool_answer,
    render_deterministic_tool_answer,
    render_scheduled_tasks_response,
)
from .tools import ALL_TOOL_SCHEMAS as TOOLS, SYSTEM_PROMPT, get_tools_by_names

logger = logging.getLogger(__name__)

MAX_ITERATIONS = 35
MAX_HISTORY_MESSAGES = 40
MAX_FORCED_TOOL_REASKS = 2
MAX_FORCED_SCHEDULE_REASKS = 2
_FORCED_PROMPT_MARKER = "Обязательное правило: для этого запроса сначала вызови инструмент:"


class AgentOrchestrator:
    def __init__(
        self,
        llm: Any,
        tool_router: Any,
        registry: Any,
        audit: Any,
        ws_hub: Any,
        db_path: str = "",
    ):
        self._llm = llm
        self._tool_router = tool_router
        self._registry = registry
        self._audit = audit
        self._ws_hub = ws_hub
        self._db_path = db_path
        self.conversations: dict[int, list[dict[str, Any]]] = {}
        self._conv_locks: dict[int, asyncio.Lock] = {}
        self._fs_state_dirty: dict[int, bool] = {}
        self._path_ctx = PathHintContext()

    # ------------------------------------------------------------------
    # Публичный API
    # ------------------------------------------------------------------

    async def handle_message(
        self,
        tg_user_id: int,
        message_text: str,
        allowed_tools: list[str] | None = None,
    ) -> str | dict:
        """Обработать запрос пользователя: LLM-цикл с вызовом инструментов."""
        record = await self._registry.get_by_tg_id(tg_user_id)
        if not record:
            return "Вы не зарегистрированы. Используйте /start"

        if not self._ws_hub.is_online(record.client_id):
            return "Ваш компьютер сейчас недоступен. Проверьте, что он включён и клиент запущен."

        if not self._path_ctx.get_known_roots(tg_user_id):
            await self.scan_roots_on_connect(record.client_id, tg_user_id)

        tools = self._resolve_tools(record, allowed_tools)
        scheduler_tools_available = self._schema_function_names(tools) & SCHEDULER_MUTATION_TOOL_NAMES
        policy = build_file_policy(message_text, fs_dirty=bool(self._fs_state_dirty.get(tg_user_id)))
        required_tools = set(policy.required_tools)
        find_hint_kind, _find_hint_pattern = find_target_hint(message_text)
        direct_create_folder_answer = await self._try_server_driven_create_folder(
            record.client_id,
            tg_user_id,
            policy.file_intent,
            message_text,
            allowed_tools,
        )
        if direct_create_folder_answer is not None:
            return direct_create_folder_answer
        direct_list_answer = await self._try_server_driven_list_folder(
            record.client_id,
            tg_user_id,
            policy.file_intent,
            message_text,
            allowed_tools,
        )
        if direct_list_answer is not None:
            return direct_list_answer
        direct_batch_answer = await self._try_server_driven_batch_workflow(
            record.client_id,
            tg_user_id,
            policy.file_intent,
            message_text,
            allowed_tools,
        )
        if direct_batch_answer is not None:
            return direct_batch_answer
        direct_tasks_list = await self._try_server_driven_list_scheduled_tasks(
            record.client_id,
            tg_user_id,
            message_text,
            allowed_tools,
        )
        if direct_tasks_list is not None:
            return direct_tasks_list
        history = await self._get_history(tg_user_id)
        # Для чтения и проверки файла не опираемся на прошлый ответ модели: каждый раз нужен свежий read_file.
        if policy.file_intent in {"read", "verify"}:
            history = []
        user_content = self._build_user_content(tg_user_id, record.client_id, message_text)

        system_content = SYSTEM_PROMPT
        known_roots = self._path_ctx.get_known_roots(tg_user_id)
        if known_roots:
            roots_line = "Доступные корневые папки пользователя: " + ", ".join(f'"{r}"' for r in known_roots) + "."
            system_content = f"{SYSTEM_PROMPT}\n{roots_line}"
        if policy.fs_refresh_needed:
            # Один system в начале — Qwen/vLLM требует system только первым сообщением
            system_content = f"{system_content}\n\n{build_refresh_system_message()}"
        if policy.file_intent == "create_folder":
            system_content = f"{system_content}\n\n{build_create_folder_system_message()}"
        if policy.file_intent == "verify":
            system_content = f"{system_content}\n\n{build_verify_system_message()}"

        messages: list[dict[str, Any]] = [
            {"role": "system", "content": system_content},
            *history,
            {"role": "user", "content": user_content},
        ]

        called_tools: set[str] = set()
        refreshed_fs_snapshot = False
        forced_reasks = 0
        schedule_forced_reasks = 0
        executed_tools: list[tuple[str, dict[str, Any], dict[str, Any]]] = []

        for _iteration in range(MAX_ITERATIONS):
            req_tools = effective_required_tools(policy.file_intent, required_tools, executed_tools)
            try:
                response = await self._llm.chat(messages, tools=tools)
            except Exception as e:
                logger.exception("LLM error: %s", e)
                if self._audit:
                    await self._audit.log("ERROR", record.client_id, tg_user_id, details=str(e))
                return self._handle_llm_error(e, allowed_tools, executed_tools)

            msg = response.choices[0].message if response.choices else None
            if not msg:
                return "Пустой ответ от модели."

            tool_calls = getattr(msg, "tool_calls", None) or []

            if tool_calls:
                # Для файловых интентов первый вызов должен быть из required_tools (с допусками ниже).
                if policy.needs_file_tool and req_tools:
                    first_tool = str(tool_calls[0].function.name or "")
                    allowed_first = set(req_tools)
                    # read/verify: без расширения в имени сначала ищут файл — find_files допустим перед read_file.
                    if policy.file_intent in {"read", "verify"}:
                        allowed_first |= {"find_files", "find_folders"}
                    # Inventory с отчётом: create_folder до list/find; и перед write_note (после read_file), если модель
                    # создаёт папку отчёта — иначе жёсткий req_tools {read_file, write_note} отвергал create_folder.
                    if policy.file_intent == "inventory" and "write_note" in required_tools:
                        if not any(n == "write_note" for n, _, _ in executed_tools):
                            if "write_note" in req_tools:
                                allowed_first |= {"create_folder"}
                            elif (
                                not any(n in ("find_files", "find_folders", "list_folder") for n, _, _ in executed_tools)
                                and not any(n == "create_folder" for n, _, _ in executed_tools)
                            ):
                                allowed_first |= {"create_folder"}
                    if first_tool not in allowed_first:
                        if forced_reasks < MAX_FORCED_TOOL_REASKS:
                            forced_reasks += 1
                            messages = self._inject_forced_prompt(messages, msg, req_tools)
                            continue
                        return (
                            "Не удалось выполнить запрос надёжно: ожидался вызов одного из инструментов "
                            f"{', '.join(sorted(req_tools))}, модель выбрала «{first_tool}». "
                            "Попробуйте уточнить задачу или повторить позже."
                        )

                if (
                    schedule_list_only_should_be_rejected(message_text)
                    and scheduler_tools_available
                    and not self._scheduler_mutation_executed(executed_tools)
                ):
                    batch_names = {str(tc.function.name or "") for tc in tool_calls}
                    if batch_names and batch_names <= {"list_scheduled_tasks"}:
                        if schedule_forced_reasks < MAX_FORCED_SCHEDULE_REASKS:
                            schedule_forced_reasks += 1
                            messages.append(self._assistant_msg_with_tools(msg, tool_calls))
                            messages.append(
                                {
                                    "role": "user",
                                    "content": build_forced_scheduler_tool_prompt(scheduler_tools_available),
                                }
                            )
                            continue
                        return (
                            "Не удалось выполнить запрос про расписание: нужен вызов schedule_task, schedule_once, "
                            "update_task или cancel_task, а не только просмотр списка задач."
                        )

                messages.append(self._assistant_msg_with_tools(msg, tool_calls))
                called_tools.update(tc.function.name for tc in tool_calls)

                for tc in tool_calls:
                    name = tc.function.name
                    args = self._parse_args(tc.function.arguments)
                    args = self._path_ctx.apply_to_args(tg_user_id, name, args, message_text)
                    if policy.file_intent == "typed_files" and name == "find_files":
                        category_hint = typed_files_category_hint(message_text)
                        if category_hint:
                            args["pattern"] = category_hint
                            args.pop("ext", None)
                    if policy.file_intent == "create_folder" and name == "create_folder":
                        path_hint = create_folder_path_hint(message_text)
                        if path_hint:
                            args["path"] = path_hint
                    if policy.file_intent == "rename" and name in {"find_files", "find_folders"}:
                        source_hint = rename_source_hint(message_text)
                        if source_hint:
                            args["pattern"] = source_hint
                    if policy.file_intent in {"move", "copy"} and name in {"find_files", "find_folders"}:
                        source_hint = transfer_source_hint(message_text)
                        if source_hint:
                            normalized_source = source_hint.strip().replace("\\", "/")
                            source_basename = normalized_source.rsplit("/", 1)[-1].strip()
                            source_root = normalized_source.split("/", 1)[0].strip()
                            if source_basename:
                                args["pattern"] = source_basename
                            if "/" in normalized_source and source_root:
                                args["root"] = source_root
                    if policy.file_intent == "find" and _find_hint_pattern:
                        if find_hint_kind == "file" and name == "find_files":
                            args["pattern"] = _find_hint_pattern
                        if find_hint_kind == "folder" and name == "find_folders":
                            args["pattern"] = _find_hint_pattern
                    name, args = self._upgrade_to_batch_tool(name, args, req_tools, executed_tools, message_text)

                    if allowed_tools and name not in allowed_tools:
                        result: dict = {"error": f"Инструмент {name} недоступен в этом контексте", "content": []}
                    else:
                        result = await self._tool_router.execute(
                            record.client_id, tg_user_id, name, args,
                            skip_confirmation=allowed_tools is not None,
                        )
                    if name in {"find_files", "find_folders"}:
                        explicit_source_hint = ""
                        explicit_sources: list[str] = []
                        if policy.file_intent in {"move", "copy"}:
                            explicit_source_hint = transfer_source_hint(message_text)
                            explicit_sources = transfer_sources_hints(message_text)
                        elif policy.file_intent in {"delete_file", "delete_folder"}:
                            explicit_source_hint = delete_source_hint(message_text)
                            explicit_sources = delete_sources_hints(message_text)
                        if explicit_source_hint:
                            result = self._filter_single_explicit_source_locate_result(
                                result,
                                name,
                                explicit_source_hint,
                                explicit_sources,
                            )

                    if name in FS_MUTATION_TOOLS:
                        self._fs_state_dirty[tg_user_id] = True
                    if name in FS_REFRESH_TOOLS:
                        refreshed_fs_snapshot = True

                    executed_tools.append((name, result, args))
                    self._path_ctx.update_from_result(tg_user_id, name, result)
                    self._path_ctx.update_from_args(tg_user_id, args)

                    if result.get("status") == "confirmation_required":
                        return {
                            "type": "confirmation",
                            "action_id": result["action_id"],
                            "preview": result["preview"],
                        }
                    messages.append({"role": "tool", "tool_call_id": tc.id, "content": json.dumps(result, ensure_ascii=False)})
                    auto_action = await self._auto_complete_batch_transfer(
                        record.client_id,
                        tg_user_id,
                        policy.file_intent,
                        required_tools,
                        executed_tools,
                        message_text,
                        allowed_tools,
                    )
                    if auto_action:
                        await self._save_to_history(tg_user_id, message_text, auto_action)
                        if policy.fs_refresh_needed and refreshed_fs_snapshot:
                            self._fs_state_dirty[tg_user_id] = False
                        return auto_action.strip()
                    if policy.file_intent == "typed_files" and name == "find_files":
                        break
                    if policy.file_intent == "find" and _find_hint_pattern:
                        if (find_hint_kind == "file" and name == "find_files") or (
                            find_hint_kind == "folder" and name == "find_folders"
                        ):
                            break

                # Детерминированный ответ по завершённому action (без LLM-поворота)
                action_answer = render_action_tool_answer(executed_tools, policy.file_intent)
                if action_answer:
                    await self._save_to_history(tg_user_id, message_text, action_answer)
                    if policy.fs_refresh_needed and refreshed_fs_snapshot:
                        self._fs_state_dirty[tg_user_id] = False
                    return action_answer.strip()
                scheduler_answer = self._render_scheduler_answer(executed_tools)
                if scheduler_answer:
                    # Иначе «отмени задачу» обрывается на list_scheduled_tasks и до cancel_task не доходит.
                    if (
                        message_targets_scheduler_task_mutation(message_text)
                        and scheduler_tools_available
                        and not self._scheduler_mutation_executed(executed_tools)
                    ):
                        pass
                    else:
                        await self._save_to_history(tg_user_id, message_text, scheduler_answer)
                        return scheduler_answer.strip()
                if executed_tools and all(name == "list_folder" for name, _, _ in executed_tools):
                    # Не подставлять intent "list": для inventory/save и т.д. иначе обрываем цикл
                    # после первого list_folder (классификация + отчёт не доходит до read_file/write_note).
                    deterministic = render_deterministic_tool_answer(
                        executed_tools,
                        policy.file_intent,
                        preferred_path=self._path_ctx.preferred_root(tg_user_id, message_text),
                    )
                    if deterministic:
                        await self._save_to_history(tg_user_id, message_text, deterministic)
                        if policy.fs_refresh_needed and refreshed_fs_snapshot:
                            self._fs_state_dirty[tg_user_id] = False
                        return deterministic.strip()
                if policy.file_intent == "typed_files":
                    deterministic = render_deterministic_tool_answer(
                        executed_tools,
                        policy.file_intent,
                        preferred_path=self._path_ctx.preferred_root(tg_user_id, message_text),
                    )
                    if deterministic:
                        await self._save_to_history(tg_user_id, message_text, deterministic)
                        if policy.fs_refresh_needed and refreshed_fs_snapshot:
                            self._fs_state_dirty[tg_user_id] = False
                        return deterministic.strip()
                if policy.file_intent == "find" and _find_hint_pattern:
                    deterministic = render_deterministic_tool_answer(
                        executed_tools,
                        policy.file_intent,
                        preferred_path=self._path_ctx.preferred_root(tg_user_id, message_text),
                    )
                    if deterministic:
                        await self._save_to_history(tg_user_id, message_text, deterministic)
                        if policy.fs_refresh_needed and refreshed_fs_snapshot:
                            self._fs_state_dirty[tg_user_id] = False
                        return deterministic.strip()
                continue

            # Текстовый ответ LLM
            text = getattr(msg, "content", None) or ""
            if _FORCED_PROMPT_MARKER in text:
                text = (
                    "Не удалось корректно продолжить запрос: модель вернула служебный текст. "
                    "Повторите команду короче и с явным путем, например: "
                    "«Запланируй разовое удаление файла Downloads/имя.txt через 1 минуту»."
                )

            required_called = not req_tools or bool(called_tools.intersection(req_tools))
            if policy.needs_file_tool and not required_called:
                if forced_reasks < MAX_FORCED_TOOL_REASKS:
                    forced_reasks += 1
                    messages = self._inject_forced_prompt(messages, msg, req_tools)
                    continue
                if req_tools:
                    return (
                        f"Не удалось выполнить запрос надёжно: модель не вызвала обязательный инструмент "
                        f"({', '.join(sorted(req_tools))}). Попробуйте уточнить путь к файлу/папке."
                    )
                return "Не удалось выполнить запрос надёжно: не был вызван инструмент для работы с файлами."

            if (
                schedule_tool_enforcement_needed(message_text)
                and scheduler_tools_available
                and not self._scheduler_mutation_executed(executed_tools)
            ):
                if schedule_forced_reasks < MAX_FORCED_SCHEDULE_REASKS:
                    schedule_forced_reasks += 1
                    messages = self._inject_scheduler_tool_prompt(messages, msg, scheduler_tools_available)
                    continue
                return (
                    "Не удалось выполнить запрос про расписание: не был вызван инструмент планировщика "
                    f"({', '.join(sorted(scheduler_tools_available))}). "
                    "Повторите с явным временем и действием."
                )

            if not text and not tool_calls:
                text = "Не удалось сформировать ответ."

            preferred_path = self._path_ctx.preferred_root(tg_user_id, message_text)
            deterministic = render_deterministic_tool_answer(executed_tools, policy.file_intent, preferred_path=preferred_path)
            if deterministic:
                text = deterministic

            text = self._strip_markdown(text)
            await self._save_to_history(tg_user_id, message_text, text)
            if policy.fs_refresh_needed and refreshed_fs_snapshot:
                self._fs_state_dirty[tg_user_id] = False
            return text.strip()

        req_final = effective_required_tools(policy.file_intent, required_tools, executed_tools)
        logger.warning(
            "Orchestrator: достигнут лимит итераций (%s): intent=%s required_next=%s executed=%s",
            MAX_ITERATIONS,
            policy.file_intent,
            sorted(req_final) if req_final else [],
            [n for n, _, _ in executed_tools],
        )
        return "Слишком сложный запрос, попробуйте разбить на части."

    async def handle_confirmation(self, tg_user_id: int, action_id: str, confirmed: bool) -> str:
        """Обработать нажатие кнопки подтверждения."""
        if confirmed:
            result = await self._tool_router.execute_confirmed(action_id, tg_user_id)
            if result.get("error"):
                return f"Ошибка: {result['error']}"
            content = result.get("content") or []
            text = content[0].get("text", str(content)) if (isinstance(content, list) and content and isinstance(content[0], dict)) else str(content)
            return f"Готово. {humanize_confirmed_result(str(result.get('tool_name', '')), text)}"
        await self._tool_router.cancel_action(action_id, tg_user_id)
        return "Действие отменено."

    async def scan_roots_on_connect(self, client_id: str, tg_user_id: int) -> None:
        """Вызывается при подключении клиента: получает список корневых папок и кэширует их."""
        try:
            result = await self._tool_router.execute(
                client_id, tg_user_id, "list_folder", {"path": ""},
                skip_confirmation=True,
            )
            self._path_ctx.update_from_result(tg_user_id, "list_folder", result)
            roots = self._path_ctx.get_known_roots(tg_user_id)
            if roots:
                logger.info("Roots scanned for user %s: %s", tg_user_id, roots)
        except Exception as e:
            logger.warning("Root scan failed for client %s: %s", client_id, e)

    async def clear_history(self, tg_user_id: int) -> None:
        async with self._lock(tg_user_id):
            self.conversations.pop(tg_user_id, None)
            self._path_ctx.clear(tg_user_id)
            if self._db_path:
                await delete_conversation(self._db_path, tg_user_id)

    # ------------------------------------------------------------------
    # Вспомогательные методы
    # ------------------------------------------------------------------

    def _lock(self, tg_user_id: int) -> asyncio.Lock:
        if tg_user_id not in self._conv_locks:
            self._conv_locks[tg_user_id] = asyncio.Lock()
        return self._conv_locks[tg_user_id]

    async def _get_history(self, tg_user_id: int) -> list[dict]:
        async with self._lock(tg_user_id):
            if tg_user_id not in self.conversations:
                self.conversations[tg_user_id] = await load_conversation(self._db_path, tg_user_id)
            return self.conversations[tg_user_id]

    async def _save_to_history(self, tg_user_id: int, user_text: str, assistant_text: str) -> None:
        async with self._lock(tg_user_id):
            if tg_user_id not in self.conversations:
                self.conversations[tg_user_id] = await load_conversation(self._db_path, tg_user_id)
            history = self.conversations[tg_user_id]
            history.append({"role": "user", "content": user_text})
            history.append({"role": "assistant", "content": assistant_text})
            if len(history) > MAX_HISTORY_MESSAGES:
                self.conversations[tg_user_id] = history[-MAX_HISTORY_MESSAGES:]
            if self._db_path:
                await save_conversation(self._db_path, tg_user_id, self.conversations[tg_user_id], MAX_HISTORY_MESSAGES)

    @staticmethod
    def _resolve_tools(record: Any, allowed_tools: list[str] | None) -> list[dict]:
        if allowed_tools is not None:
            return get_tools_by_names(allowed_tools)
        cfg = get_config()
        tool_names = get_tool_names_for_department(cfg, record.department) if cfg else []
        return get_tools_by_names(tool_names) if tool_names else TOOLS

    def _build_user_content(self, tg_user_id: int, client_id: str, message_text: str) -> str:
        tz_name = self._ws_hub.get_client_timezone(client_id) if self._ws_hub else None
        if not tz_name:
            cfg = get_config()
            tz_name = (cfg.timezone if cfg else "Europe/Moscow").strip() or "Europe/Moscow"
        now_str = datetime.now(ZoneInfo(tz_name)).strftime("%d.%m.%Y, %H:%M")
        return f"Текущие дата и время: {now_str}.\n\n{message_text}"

    @staticmethod
    def _handle_llm_error(error: Exception, allowed_tools: list[str] | None, executed_tools: list) -> str | dict:
        error_text = f"Ошибка при обращении к модели: {error!s}"
        if allowed_tools is not None:
            applied = [n for n, res, _ in executed_tools if n in FS_MUTATION_TOOLS and isinstance(res, dict) and not res.get("error")]
            if applied:
                return {"type": "partial_failure", "message": error_text, "applied_tools": applied}
        return error_text

    @staticmethod
    def _parse_args(arguments: Any) -> dict:
        try:
            return json.loads(arguments) if isinstance(arguments, str) else (arguments or {})
        except json.JSONDecodeError:
            return {}

    async def _try_server_driven_create_folder(
        self,
        client_id: str,
        tg_user_id: int,
        file_intent: str,
        message_text: str,
        allowed_tools: list[str] | None,
    ) -> str | dict | None:
        if file_intent != "create_folder":
            return None
        if allowed_tools and "create_folder" not in allowed_tools:
            return None

        path_hint = create_folder_path_hint(message_text)
        if not path_hint:
            return None

        args = {"path": path_hint}
        args = self._path_ctx.apply_to_args(tg_user_id, "create_folder", args, message_text)
        result = await self._tool_router.execute(
            client_id,
            tg_user_id,
            "create_folder",
            args,
            skip_confirmation=allowed_tools is not None,
        )
        if result.get("status") == "confirmation_required":
            return {
                "type": "confirmation",
                "action_id": result["action_id"],
                "preview": result["preview"],
            }

        executed_tools = [("create_folder", result, args)]
        self._path_ctx.update_from_result(tg_user_id, "create_folder", result)
        self._path_ctx.update_from_args(tg_user_id, args)
        self._fs_state_dirty[tg_user_id] = True

        answer = render_action_tool_answer(executed_tools, file_intent)
        if not answer:
            payload = extract_tool_payload(result) or {}
            answer = str(payload.get("error") or result.get("error") or "Не удалось создать папку.")
        await self._save_to_history(tg_user_id, message_text, answer)
        return answer.strip()

    async def _try_server_driven_list_folder(
        self,
        client_id: str,
        tg_user_id: int,
        file_intent: str,
        message_text: str,
        allowed_tools: list[str] | None,
    ) -> str | dict | None:
        if file_intent != "list":
            return None
        if allowed_tools and "list_folder" not in allowed_tools:
            return None

        path_hint = list_path_hint(message_text)
        if not path_hint:
            return None

        args = {"path": path_hint}
        args = self._path_ctx.apply_to_args(tg_user_id, "list_folder", args, message_text)
        result = await self._tool_router.execute(
            client_id,
            tg_user_id,
            "list_folder",
            args,
            skip_confirmation=allowed_tools is not None,
        )
        if result.get("status") == "confirmation_required":
            return {
                "type": "confirmation",
                "action_id": result["action_id"],
                "preview": result["preview"],
            }

        executed_tools = [("list_folder", result, args)]
        self._path_ctx.update_from_result(tg_user_id, "list_folder", result)
        self._path_ctx.update_from_args(tg_user_id, args)
        self._fs_state_dirty[tg_user_id] = False

        answer = render_deterministic_tool_answer(
            executed_tools,
            "list",
            preferred_path=self._path_ctx.preferred_root(tg_user_id, message_text),
        )
        if not answer:
            payload = extract_tool_payload(result) or {}
            answer = str(payload.get("error") or result.get("error") or "Не удалось показать содержимое папки.")
        await self._save_to_history(tg_user_id, message_text, answer)
        return answer.strip()

    async def _try_server_driven_batch_workflow(
        self,
        client_id: str,
        tg_user_id: int,
        file_intent: str,
        message_text: str,
        allowed_tools: list[str] | None,
    ) -> str | dict | None:
        source_hints = batch_sources_hints(message_text, file_intent)
        if len(source_hints) <= 1:
            return None

        source_kind = batch_source_kind_hint(message_text, file_intent)
        if source_kind not in {"file", "folder"}:
            return None

        batch_tool = ""
        locate_tool = ""
        if file_intent == "copy":
            batch_tool = "copy_files" if source_kind == "file" else "copy_folders"
            locate_tool = "find_files" if source_kind == "file" else "find_folders"
        elif file_intent == "move":
            batch_tool = "move_files" if source_kind == "file" else "move_folders"
            locate_tool = "find_files" if source_kind == "file" else "find_folders"
        elif file_intent == "delete_file":
            batch_tool = "delete_files"
            locate_tool = "find_files"
        elif file_intent == "delete_folder":
            batch_tool = "delete_folders"
            locate_tool = "find_folders"
        else:
            return None

        if allowed_tools:
            needed_tools = {batch_tool, locate_tool}
            if not needed_tools.issubset(set(allowed_tools)):
                return None

        resolution = await self._resolve_batch_sources(
            client_id,
            tg_user_id,
            locate_tool,
            source_kind,
            source_hints,
            message_text,
            allowed_tools,
        )
        if resolution is None:
            return None

        if resolution["ambiguous"] or resolution["missing"]:
            answer = self._render_batch_resolution_issue(
                file_intent,
                source_kind,
                resolution["ambiguous"],
                resolution["missing"],
            )
            await self._save_to_history(tg_user_id, message_text, answer)
            return answer

        if file_intent in {"copy", "move"}:
            destination = self._normalize_batch_destination(
                tg_user_id,
                transfer_destination_hint(message_text),
                resolution["resolved"],
                message_text,
            )
            if not destination:
                return None
            args = {"sources": resolution["resolved"], "destination": destination}
        else:
            args = {"paths": resolution["resolved"]}

        args = self._path_ctx.apply_to_args(tg_user_id, batch_tool, args, message_text)
        result = await self._tool_router.execute(
            client_id,
            tg_user_id,
            batch_tool,
            args,
            skip_confirmation=allowed_tools is not None,
        )
        if result.get("status") == "confirmation_required":
            return {
                "type": "confirmation",
                "action_id": result["action_id"],
                "preview": result["preview"],
            }

        executed_tools = [(batch_tool, result, args)]
        self._path_ctx.update_from_result(tg_user_id, batch_tool, result)
        self._path_ctx.update_from_args(tg_user_id, args)
        if batch_tool in FS_MUTATION_TOOLS:
            self._fs_state_dirty[tg_user_id] = True

        answer = render_action_tool_answer(executed_tools, file_intent)
        if not answer:
            payload = extract_tool_payload(result) or {}
            answer = str(payload.get("error") or result.get("error") or "Не удалось выполнить batch-операцию.")
        await self._save_to_history(tg_user_id, message_text, answer)
        return answer.strip()

    async def _try_server_driven_list_scheduled_tasks(
        self,
        client_id: str,
        tg_user_id: int,
        message_text: str,
        allowed_tools: list[str] | None,
    ) -> str | dict | None:
        """Как /tasks: свежий list_scheduled_tasks без LLM (иначе в тексте смешиваются старые времена из истории)."""
        if not message_requests_scheduled_tasks_list(message_text):
            return None
        if allowed_tools is not None and "list_scheduled_tasks" not in allowed_tools:
            return None
        result = await self._tool_router.execute(
            client_id,
            tg_user_id,
            "list_scheduled_tasks",
            {"include_inactive": True, "limit": 30},
            skip_confirmation=allowed_tools is not None,
        )
        if result.get("status") == "confirmation_required":
            return {
                "type": "confirmation",
                "action_id": result["action_id"],
                "preview": result["preview"],
            }
        rendered = render_scheduled_tasks_response(result)
        if not rendered:
            err = result.get("error")
            if err:
                return f"Ошибка: {err}"
            return "Запланированных задач нет"
        await self._save_to_history(tg_user_id, message_text, rendered.strip())
        return rendered.strip()

    async def _resolve_batch_sources(
        self,
        client_id: str,
        tg_user_id: int,
        locate_tool: str,
        source_kind: str,
        source_hints: list[str],
        message_text: str,
        allowed_tools: list[str] | None,
    ) -> dict[str, Any] | None:
        if allowed_tools and locate_tool not in allowed_tools:
            return None

        resolved: list[str] = []
        ambiguous: list[tuple[str, list[str]]] = []
        missing: list[str] = []

        for raw_source in source_hints:
            source = self._normalize_batch_source(raw_source)
            if not source:
                continue
            locate_args = self._build_batch_locate_args(source)
            locate_args = self._path_ctx.apply_to_args(tg_user_id, locate_tool, locate_args, message_text)
            result = await self._tool_router.execute(
                client_id,
                tg_user_id,
                locate_tool,
                locate_args,
                skip_confirmation=allowed_tools is not None,
            )
            payload = extract_tool_payload(result) or {}
            found = payload.get("found") if isinstance(payload, dict) else None
            candidates = self._filter_batch_located_candidates(source, source_kind, found)
            if len(candidates) == 1:
                resolved.append(candidates[0])
            elif len(candidates) > 1:
                ambiguous.append((source, candidates[:10]))
            else:
                missing.append(source)

        return {
            "resolved": resolved,
            "ambiguous": ambiguous,
            "missing": missing,
        }

    @staticmethod
    def _normalize_batch_source(source: str) -> str:
        return str(source or "").strip().strip("\"'«»").replace("\\", "/").strip("/")

    @staticmethod
    def _build_batch_locate_args(source: str) -> dict[str, str]:
        normalized = str(source or "").strip().replace("\\", "/")
        basename = normalized.rsplit("/", 1)[-1].strip()
        args: dict[str, str] = {"pattern": basename}
        if "/" in normalized:
            root = normalized.split("/", 1)[0].strip()
            if root:
                args["root"] = root
        return args

    @staticmethod
    def _filter_batch_located_candidates(source: str, source_kind: str, found: Any) -> list[str]:
        if not isinstance(found, list):
            return []

        requested = AgentOrchestrator._normalize_batch_source(source).casefold()
        explicit_path = "/" in requested
        candidates: list[str] = []
        for item in found:
            if not isinstance(item, dict):
                continue
            rooted_path = str(item.get("rooted_path", "") or item.get("path", "") or "").strip()
            if rooted_path:
                candidates.append(rooted_path.replace("\\", "/").strip("/"))

        if not explicit_path:
            return list(dict.fromkeys(candidates))

        exact_matches: list[str] = []
        requested_without_ext = AgentOrchestrator._path_without_extension(requested) if source_kind == "file" else requested
        for candidate in candidates:
            candidate_norm = candidate.casefold()
            if candidate_norm == requested:
                exact_matches.append(candidate)
                continue
            if source_kind == "file" and AgentOrchestrator._path_without_extension(candidate_norm) == requested_without_ext:
                exact_matches.append(candidate)
        return list(dict.fromkeys(exact_matches))

    @staticmethod
    def _path_without_extension(path: str) -> str:
        normalized = str(path or "").strip().replace("\\", "/")
        dirname, _, basename = normalized.rpartition("/")
        stem, dot, ext = basename.rpartition(".")
        if dot and stem:
            return f"{dirname}/{stem}".strip("/") if dirname else stem
        return normalized

    @staticmethod
    def _render_batch_resolution_issue(
        file_intent: str,
        source_kind: str,
        ambiguous: list[tuple[str, list[str]]],
        missing: list[str],
    ) -> str:
        action_word = {
            "copy": "скопировать",
            "move": "переместить",
            "delete_file": "удалить",
            "delete_folder": "удалить",
        }.get(file_intent, "выполнить")
        object_word = "файла" if source_kind == "file" else "папки"
        lines: list[str] = []
        if ambiguous:
            lines.append(f"Не удалось однозначно {action_word} некоторые {object_word}:")
            for source, paths in ambiguous:
                lines.append(f"{source}: {'; '.join(paths)}")
        if missing:
            lines.append(f"Не найдены: {', '.join(missing)}.")
        lines.append(
            "Укажи полный путь для каждого спорного "
            + ("файла." if source_kind == "file" else "каталога.")
        )
        return "\n".join(lines)

    @staticmethod
    def _render_scheduler_answer(
        executed_tools: list[tuple[str, dict[str, Any], dict[str, Any]]],
    ) -> str | None:
        for name, result, _ in reversed(executed_tools):
            if name == "list_scheduled_tasks":
                rendered = render_scheduled_tasks_response(result)
                if rendered:
                    return rendered
        return None

    @staticmethod
    def _filter_single_explicit_source_locate_result(
        result: dict[str, Any],
        locate_tool: str,
        source_hint: str,
        explicit_sources: list[str],
    ) -> dict[str, Any]:
        normalized_source = AgentOrchestrator._normalize_batch_source(source_hint)
        if not normalized_source or "/" not in normalized_source or len(explicit_sources) > 1:
            return result

        payload = extract_tool_payload(result)
        if not isinstance(payload, dict):
            return result
        found = payload.get("found")
        if not isinstance(found, list):
            return result

        source_norm = normalized_source.casefold()
        source_without_ext = (
            AgentOrchestrator._path_without_extension(source_norm)
            if locate_tool == "find_files"
            else source_norm
        )
        filtered_found: list[dict[str, Any]] = []
        for item in found:
            if not isinstance(item, dict):
                continue
            rooted_path = str(item.get("rooted_path", "") or item.get("path", "") or "").strip()
            if not rooted_path:
                continue
            candidate_norm = rooted_path.replace("\\", "/").strip("/").casefold()
            if candidate_norm == source_norm:
                filtered_found.append(item)
                continue
            if locate_tool == "find_files" and AgentOrchestrator._path_without_extension(candidate_norm) == source_without_ext:
                filtered_found.append(item)

        new_payload = dict(payload)
        new_payload["found"] = filtered_found
        new_payload["count"] = len(filtered_found)
        new_result = dict(result)
        new_result["content"] = [{"type": "text", "text": json.dumps(new_payload, ensure_ascii=False)}]
        if len(filtered_found) == 1 and "error" in new_result:
            new_result.pop("error", None)
        return new_result

    @staticmethod
    def _upgrade_to_batch_tool(
        tool_name: str,
        args: dict[str, Any],
        req_tools: set[str],
        executed_tools: list[tuple[str, dict[str, Any], dict[str, Any]]],
        message_text: str,
    ) -> tuple[str, dict[str, Any]]:
        batch_mappings = {
            ("copy_file", "copy_files"): "find_files",
            ("move_file", "move_files"): "find_files",
            ("copy_folder", "copy_folders"): "find_folders",
            ("move_folder", "move_folders"): "find_folders",
        }
        for (single_tool, batch_tool), locate_tool in batch_mappings.items():
            if tool_name != single_tool:
                continue
            sources = AgentOrchestrator._collect_located_sources(executed_tools, locate_tool)
            if len(sources) <= 1:
                explicit_sources = transfer_sources_hints(message_text)
                if len(explicit_sources) > 1:
                    sources = explicit_sources
            if len(sources) > 1:
                destination = str(args.get("destination", "") or "").strip()
                return batch_tool, {"sources": sources, "destination": destination}
        return tool_name, args

    async def _auto_complete_batch_transfer(
        self,
        client_id: str,
        tg_user_id: int,
        file_intent: str,
        required_tools: set[str],
        executed_tools: list[tuple[str, dict[str, Any], dict[str, Any]]],
        message_text: str,
        allowed_tools: list[str] | None,
    ) -> str | None:
        if file_intent not in {"copy", "move"}:
            return None
        if any(name in {"copy_file", "copy_files", "copy_folder", "copy_folders", "move_file", "move_files", "move_folder", "move_folders"} for name, _, _ in executed_tools):
            return None

        explicit_sources = transfer_sources_hints(message_text)
        if len(explicit_sources) <= 1:
            return None

        next_req_tools = effective_required_tools(file_intent, required_tools, executed_tools)
        batch_tool = ""
        locate_tool = ""
        if "copy_files" in next_req_tools:
            batch_tool, locate_tool = "copy_files", "find_files"
        elif "move_files" in next_req_tools:
            batch_tool, locate_tool = "move_files", "find_files"
        elif "copy_folders" in next_req_tools:
            batch_tool, locate_tool = "copy_folders", "find_folders"
        elif "move_folders" in next_req_tools:
            batch_tool, locate_tool = "move_folders", "find_folders"
        else:
            return None

        sources = self._collect_located_sources(executed_tools, locate_tool)
        if not self._has_safe_batch_locate_match(executed_tools, locate_tool, len(explicit_sources)):
            return None
        if len(sources) != len(explicit_sources):
            return None

        destination = self._normalize_batch_destination(
            tg_user_id,
            transfer_destination_hint(message_text),
            sources,
            message_text,
        )
        if not destination:
            return None

        args = {"sources": sources, "destination": destination}
        args = self._path_ctx.apply_to_args(tg_user_id, batch_tool, args, message_text)
        if allowed_tools and batch_tool not in allowed_tools:
            return None

        result = await self._tool_router.execute(
            client_id,
            tg_user_id,
            batch_tool,
            args,
            skip_confirmation=allowed_tools is not None,
        )
        executed_tools.append((batch_tool, result, args))
        self._path_ctx.update_from_result(tg_user_id, batch_tool, result)
        self._path_ctx.update_from_args(tg_user_id, args)
        if batch_tool in FS_MUTATION_TOOLS:
            self._fs_state_dirty[tg_user_id] = True
        return render_action_tool_answer(executed_tools, file_intent)

    def _normalize_batch_destination(
        self,
        tg_user_id: int,
        destination_hint: str,
        sources: list[str],
        message_text: str,
    ) -> str:
        destination = (destination_hint or "").strip().replace("\\", "/")
        if not destination:
            return ""
        known_roots = set(self._path_ctx.get_known_roots(tg_user_id))
        root_segment = destination.split("/", 1)[0].strip()
        if "/" in destination or root_segment in known_roots:
            return destination

        explicit_root = self._path_ctx.preferred_root(tg_user_id, message_text).strip()
        if explicit_root:
            return f"{explicit_root}/{destination}"

        source_roots = {path.replace("\\", "/").split("/", 1)[0].strip() for path in sources if isinstance(path, str) and path.strip()}
        source_roots.discard("")
        if len(source_roots) == 1:
            return f"{next(iter(source_roots))}/{destination}"
        return ""

    @staticmethod
    def _has_safe_batch_locate_match(
        executed_tools: list[tuple[str, dict[str, Any], dict[str, Any]]],
        locate_tool: str,
        expected_count: int,
    ) -> bool:
        locate_call_count = 0
        for name, result, _ in executed_tools:
            if name != locate_tool or not isinstance(result, dict):
                continue
            content = result.get("content") or []
            if not (isinstance(content, list) and content and isinstance(content[0], dict)):
                return False
            raw_text = content[0].get("text", "")
            if not isinstance(raw_text, str) or not raw_text.strip():
                return False
            try:
                payload = json.loads(raw_text)
            except (TypeError, ValueError, json.JSONDecodeError):
                return False
            if not isinstance(payload, dict):
                return False
            found = payload.get("found")
            if not isinstance(found, list) or len(found) != 1:
                return False
            locate_call_count += 1
        return locate_call_count >= expected_count

    @staticmethod
    def _collect_located_sources(
        executed_tools: list[tuple[str, dict[str, Any], dict[str, Any]]],
        locate_tool: str,
    ) -> list[str]:
        seen: set[str] = set()
        sources: list[str] = []
        for name, result, _ in executed_tools:
            if name != locate_tool or not isinstance(result, dict):
                continue
            content = result.get("content") or []
            if not (isinstance(content, list) and content and isinstance(content[0], dict)):
                continue
            raw_text = content[0].get("text", "")
            if not isinstance(raw_text, str) or not raw_text.strip():
                continue
            try:
                payload = json.loads(raw_text)
            except (TypeError, ValueError, json.JSONDecodeError):
                continue
            if not isinstance(payload, dict):
                continue
            found = payload.get("found")
            if not isinstance(found, list):
                continue
            for item in found:
                if not isinstance(item, dict):
                    continue
                path = str(item.get("rooted_path", "") or item.get("path", "") or "").strip()
                if path and path not in seen:
                    seen.add(path)
                    sources.append(path)
        return sources

    @staticmethod
    def _assistant_msg_with_tools(msg: Any, tool_calls: list) -> dict:
        return {
            "role": "assistant",
            "content": msg.content or None,
            "tool_calls": [
                {
                    "id": tc.id,
                    "type": getattr(tc, "type", "function"),
                    "function": {"name": tc.function.name, "arguments": tc.function.arguments},
                }
                for tc in tool_calls
            ],
        }

    @staticmethod
    def _strip_markdown(text: str) -> str:
        """Убрать Markdown-разметку из текста LLM перед отправкой в Telegram."""
        # Bold: **text** → text
        text = re.sub(r'\*\*(.+?)\*\*', r'\1', text, flags=re.DOTALL)
        # Bullet list markers: "* " или "*   " в начале строки
        text = re.sub(r'^\*+\s+', '', text, flags=re.MULTILINE)
        # Оставшиеся одиночные * (italic)
        text = re.sub(r'\*', '', text)
        # Заголовки: # / ## / ### в начале строки
        text = re.sub(r'^#{1,6}\s+', '', text, flags=re.MULTILINE)
        # Backticks
        text = text.replace('`', '')
        return text

    @staticmethod
    def _inject_forced_prompt(messages: list, msg: Any, req_tools: set[str]) -> list:
        result = list(messages)
        assistant_text = (getattr(msg, "content", None) or "").strip()
        if assistant_text:
            result.append({"role": "assistant", "content": assistant_text})
        result.append({"role": "user", "content": build_forced_tool_prompt(req_tools)})
        return result

    @staticmethod
    def _inject_scheduler_tool_prompt(messages: list, msg: Any, tool_names: set[str]) -> list:
        result = list(messages)
        assistant_text = (getattr(msg, "content", None) or "").strip()
        if assistant_text:
            result.append({"role": "assistant", "content": assistant_text})
        result.append({"role": "user", "content": build_forced_scheduler_tool_prompt(tool_names)})
        return result

    @staticmethod
    def _schema_function_names(tool_schemas: list[dict[str, Any]]) -> set[str]:
        out: set[str] = set()
        for item in tool_schemas:
            if not isinstance(item, dict):
                continue
            fn = item.get("function")
            if isinstance(fn, dict):
                name = fn.get("name")
                if isinstance(name, str) and name.strip():
                    out.add(name.strip())
        return out

    @staticmethod
    def _scheduler_mutation_executed(executed_tools: list[tuple[str, dict[str, Any], dict[str, Any]]]) -> bool:
        return any(name in SCHEDULER_MUTATION_TOOL_NAMES for name, _, _ in executed_tools)
