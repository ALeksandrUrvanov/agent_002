"""Policy helpers for tool-first execution and filesystem refresh guards."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .intents import (
    detect_file_intent,
    inventory_requires_read,
    inventory_requires_write,
    needs_file_tool,
    required_tools_for_intent,
)

FS_REFRESH_TOOLS = {"list_folder", "find_files"}
FS_MUTATION_TOOLS = {
    "create_folder", "delete_file", "delete_files", "delete_folder", "delete_folders", "delete_paths",
    "move_file", "move_files", "move_folder", "move_folders",
    "copy_file", "copy_files", "copy_folder", "copy_folders", "rename_path",
    "write_note", "edit_file",
}

SCHEDULE_REQUEST_RE = re.compile(
    r"(запланир|расписан|через\s+\d+\s+мин|кажд(ый|ую|ые)|по\s+будням|ежедневно|разов(о|ая)|в\s+\d{1,2}:\d{2})",
    re.IGNORECASE,
)

# Отмена/удаление/правка задачи планировщика (не файлов на диске).
_SCHEDULE_CANCEL_OR_UPDATE_TASK_RE = re.compile(
    r"(?i)(отмени|удали|сними)(\s+мне)?(\s+активн\w*)?[\s\w,.]{0,30}\bзадач\w*"
    r"|\bзадач\w*\s+(удали|отмени|сними)\b"
    r"|(обнови|измени|перенеси|смени)[\s\w,.]{0,90}\bзадач\w*"
    r"|(отмени|удали)\s+(вторую|первую|третью|четв[её]ртую|последнюю|\d+)\s+задач",
)


def message_targets_scheduler_task_mutation(message_text: str) -> bool:
    """Просьба отменить/изменить именно scheduled task — не путать с удалением файлов."""
    raw = (message_text or "").strip()
    if not raw:
        return False
    return bool(_SCHEDULE_CANCEL_OR_UPDATE_TASK_RE.search(raw))


@dataclass(slots=True)
class FilePolicyState:
    needs_file_tool: bool
    file_intent: str
    required_tools: set[str]
    fs_refresh_needed: bool


def build_file_policy(message_text: str, fs_dirty: bool) -> FilePolicyState:
    # Scheduling requests are handled by schedule tools; don't force file tools first.
    if SCHEDULE_REQUEST_RE.search(message_text or ""):
        return FilePolicyState(
            needs_file_tool=False,
            file_intent="none",
            required_tools=set(),
            fs_refresh_needed=False,
        )
    # «Отмени задачу» содержит «удали» и раньше попадало под file/state и блокировало list_scheduled_tasks.
    if message_targets_scheduler_task_mutation(message_text):
        return FilePolicyState(
            needs_file_tool=False,
            file_intent="none",
            required_tools=set(),
            fs_refresh_needed=False,
        )
    needs = needs_file_tool(message_text)
    intent = detect_file_intent(message_text) if needs else "none"
    required = required_tools_for_intent(intent) if needs else set()
    if intent == "inventory" and inventory_requires_read(message_text):
        required = required.union({"read_file"})
    if intent == "inventory" and inventory_requires_write(message_text):
        required = required.union({"write_note"})
    refresh_needed = bool(fs_dirty) and intent in {"inventory", "list", "find", "file", "read", "state"}
    if refresh_needed:
        required = required.union(FS_REFRESH_TOOLS) if required else set(FS_REFRESH_TOOLS)
    return FilePolicyState(
        needs_file_tool=needs,
        file_intent=intent,
        required_tools=required,
        fs_refresh_needed=refresh_needed,
    )


def required_tools_hint(required_tools: set[str]) -> str:
    if required_tools:
        return ", ".join(sorted(required_tools))
    return "list_folder, find_files, find_folders, search_in_files, read_file, stat_path, get_file_info"


def build_forced_tool_prompt(required_tools: set[str]) -> str:
    hint = required_tools_hint(required_tools)
    return (
        f"Обязательное правило: для этого запроса сначала вызови инструмент: {hint}. "
        "После этого ответь строго по данным инструмента. "
        "Если нужно, можешь вызвать дополнительные инструменты, но обязательный инструмент должен быть вызван первым. "
        "Если путь неверный или файл недоступен — верни ошибку инструмента и не предполагай содержимое."
    )


def build_refresh_system_message() -> str:
    return (
        "Важное правило: состояние файлов недавно изменилось. Перед ответом обязательно получи "
        "свежий снимок файловой системы через list_folder или find_files и не опирайся на старые списки в истории."
    )


def build_verify_system_message() -> str:
    return (
        "Важное правило для проверки содержимого файла: после read_file ответь ОДНИМ коротким абзацем, без пересказа файла. "
        "Не пиши вводные фразы вроде 'Файл прочитан', 'В содержимом файла', 'Проверка:' и не повторяй вопрос пользователя. "
        "Формат ответа: только ОДНО короткое итоговое предложение без меток 'Подтверждено', "
        "'Не подтверждено' и 'Не могу проверить надёжно'. "
        "Если пользователь просит проверить, что строка, поле или данные удалены, считай это проверкой текущего отсутствия "
        "в содержимом файла, а не сравнением с предыдущей версией документа. Если искомых данных сейчас нет в тексте, "
        "сразу сообщай, что они не найдены в файле. Если данные есть — сразу сообщай, что они найдены в файле. "
        "Не рассуждай о том, были ли эти данные раньше и не требуй предыдущую версию файла. "
        "Опирайся только на текст из read_file. Если доказательства недостаточно или файл прочитан не целиком — "
        "честно сообщай, что проверить результат надёжно не удалось."
    )


def build_create_folder_system_message() -> str:
    return (
        "Важное правило для создания папки: если пользователь явно просит создать папку, сразу вызывай create_folder. "
        "Если в запросе указаны имя новой папки и родительская папка, передай один полный относительный путь, например "
        "'Downloads/Отчёты'. Не отвечай текстом вместо вызова инструмента."
    )


# Инструменты мутации расписания (не list_scheduled_tasks).
SCHEDULER_MUTATION_TOOL_NAMES: frozenset[str] = frozenset(
    ("schedule_task", "schedule_once", "update_task", "cancel_task")
)

# «Покажи задачи», /tasks — без принудительного schedule_task.
_SCHEDULE_ENFORCEMENT_SKIP_RE = re.compile(
    r"(?i)(^|[\s,;])(покажи|выведи|перечисли)\b"
    r"|список\s+(задач|расписан|текущ)"
    r"|\bкакие\s+задач"
    r"|что\s+запланирован"
    r"|текущ(ие|ая)\s+задач"
    r"|запланированн\w*\s+задач"
    r"|/tasks\b",
)

_SCHEDULE_ENFORCEMENT_POSITIVE_RE = re.compile(
    r"(?i)(запланируй(те)?\b"
    r"|создай(те)?\s+.{0,160}(задач|расписан)"
    r"|через\s+\d+\s+минут?\b"
    r"|через\s+\d+\s+(час|часа|часов|сек|секунд|секунды)\b"
    r"|по\s+будням[^\n]{0,100}\d{1,2}:\d{2}"
    r"|\d{1,2}:\d{2}[^\n]{0,100}по\s+будням"
    r"|ежедневно[^\n]{0,60}\d{1,2}:\d{2}"
    r"|(отмени|удали|измени|обнови)(те)?\s+.{0,120}задач"
    r"|\bразово\b"
    r"|разов(ая|ое|ый|ую)\s+.{0,120}(задач|запуск|выполн)"
    r"|однократн(о|ая|ый|ого|ому)\b"
    r"|один\s+раз(\s+через|\s+в\s+\d{1,2}:\d{2}|\s+на\s+)"
    r"|(запланир|создай|поставь).{0,80}(разово|разовая|разовое|однократно|один\s+раз)"
    r"|(перенеси|измени|поменяй|сдвинь|переставь|задай|смени)\s+.{0,100}(время|расписан\w*)(\s+задач\w*)?"
    r"|(обнови|измени)\s+(время|расписан\w*|задач)"
    r"|время\s+задач\w*\s+(на|в)\s+\d{1,2}"
    r"|(поставь|сделай)\s+.{0,40}(на|в)\s+\d{1,2}[.:]\d{2}"
    r"|change\s+(the\s+)?(time|schedule)\b"
    r"|reschedule\b"
    r")",
)


# Фразы «показать список задач» — обрабатывать без LLM (как /tasks), иначе модель путает время с историей.
LIST_SCHEDULED_TASKS_PHRASE_RE = re.compile(
    r"(?i)(покажи|выведи|перечисли)\b[\s\w,.«»\"]{0,55}\bзадач\w*"
    r"|список\s+задач"
    r"|^задачи\s*:\s*$"
    r"|какие\b[\s\w,.]{0,35}\bзадач\w*\s+(запланирован|есть|сейчас)"
    r"|^\s*tasks\s*$",
)


def message_requests_scheduled_tasks_list(message_text: str) -> bool:
    raw = (message_text or "").strip()
    if not raw:
        return False
    return bool(LIST_SCHEDULED_TASKS_PHRASE_RE.search(raw))


def schedule_tool_enforcement_needed(message_text: str) -> bool:
    """Запрос требует реального вызова инструмента планировщика, а не текста модели."""
    raw = (message_text or "").strip()
    if not raw:
        return False
    if _SCHEDULE_ENFORCEMENT_SKIP_RE.search(raw):
        return False
    return bool(_SCHEDULE_ENFORCEMENT_POSITIVE_RE.search(raw))


def schedule_list_only_should_be_rejected(message_text: str) -> bool:
    """Если True — нельзя остановиться только на list_scheduled_tasks (нужен schedule_* / cancel_task / …)."""
    if not schedule_tool_enforcement_needed(message_text):
        return False
    if _SCHEDULE_CANCEL_OR_UPDATE_TASK_RE.search((message_text or "").strip()):
        return False
    return True


def build_forced_scheduler_tool_prompt(tool_names: set[str]) -> str:
    hint = required_tools_hint(tool_names)
    return (
        f"Обязательное правило: для этого запроса сначала вызови один из инструментов планировщика: {hint}. "
        "Не утверждай, что задача создана, изменена или отменена, пока не вызван соответствующий инструмент. "
        "Разовый запуск (разово, через N минут/часов, один раз в указанное время, однократно) — всегда schedule_once. "
        "Регулярное расписание (по будням, ежедневно) — schedule_task. Правка — update_task, отмена — cancel_task. "
        "После вызова инструмента пользователь подтвердит действие кнопками в Telegram."
    )

