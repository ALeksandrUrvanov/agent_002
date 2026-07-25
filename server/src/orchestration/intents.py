"""Intent detection and tool requirements for file workflows."""

from __future__ import annotations

import json
import re

FILE_TOOLS = {
    "list_folder", "find_files", "find_folders", "search_in_files", "read_file",
    "get_file_info", "stat_path", "create_folder", "move_file", "move_folder",
    "move_files", "move_folders", "copy_file", "copy_folder", "copy_files", "copy_folders", "rename_path",
}

FILE_EXT_RE = re.compile(r"\.(txt|md|csv|json|xml|html|pdf|docx|xlsx|pptx)\b", re.IGNORECASE)
FILE_INTENT_RE = re.compile(
    r"(прочит|прочитай|изучи|анализ|кратко|суть|что\s+в|содержим|файл|документ|папк|каталог|директор|удал(и|ил|яли)|перемест(и|ил|или)|копир(уй|овать)|переимен(уй|овать)|на\s+месте|существу(ет|ют)|где\s+наход)",
    re.IGNORECASE,
)
READ_INTENT_RE = re.compile(
    r"(прочит|прочитай|прочти|изучи|кратко|суть|о\s+чем|что\s+в\s+файл|содержим\w*\s+файл|достан|извлек|вытащ|покажи.+из\s+файл|информац.+(из\s+файл|в\s+файл))",
    re.IGNORECASE,
)
SAVE_INTENT_RE = re.compile(
    r"(сохран(и|ить|и\s+эти)|сохр(ани|анить)|запиш(и|и\s+это)|созд(ай|ать)\s+файл|в\s+текстов(ый|ом)\s+файл|сохрани\s+в\s+папк)",
    re.IGNORECASE,
)
LIST_INTENT_RE = re.compile(
    r"(какие\s+папк|что\s+в\s+папк|что\s+наход[ия]тс[яь]\s+в\s+папк|в\s+папк[еаи]\s+.+\?|"
    r"содержим\w*\s+папк|покажи\s+папк|список\s+файл|каталог)",
    re.IGNORECASE,
)
TYPED_FILES_INTENT_RE = re.compile(
    r"(какие\s+текстов(ые|ых)\s+файл|текстов(ые|ых)\s+файлы|"
    r"какие\s+документ(ы|ов)|документ(ы|ов)\s+в\s+папк|"
    r"какие\s+таблиц(ы|)\s+есть|таблиц(ы|)\s+в\s+папк|"
    r"какие\s+фото|какие\s+изображени(я|й)|"
    r"какие\s+презентаци(и|й)|"
    r"какие\s+архив(ы|ов)|"
    r"какие\s+аудио|какие\s+видео|"
    r"файлы\s+\.(txt|pdf|docx|xlsx|csv|jpg|jpeg|png|pptx|zip|rar|7z|mp3|mp4)|"
    r"(txt|pdf|docx|xlsx|csv|jpg|jpeg|png|pptx|zip|rar|7z|mp3|mp4)[-\s]?файл|"
    r"файлы\s+определенн(ого|ым)\s+формат)",
    re.IGNORECASE,
)
FIND_INTENT_RE = re.compile(
    r"(найд|поиск|где\s+встреча|в\s+каких\s+файлах|где\s+лежит|где\s+наход)",
    re.IGNORECASE,
)
INVENTORY_INTENT_RE = re.compile(
    r"(есть\s+ли|какие\s+файлы|текстов(ые|ых)\s+файлы|текстов(ые|ых)\s+файлов|"
    r"классификац|инвентариз|"
    r"сделай\s+отч[её]т|напиши\s+отч[её]т|сформируй\s+отч[её]т)",
    re.IGNORECASE,
)
CREATE_FOLDER_INTENT_RE = re.compile(
    r"(созд(ай|ать)\s+папк|нов(ую|ая)\s+папк|сделай\s+папк|организуй\s+папк)",
    re.IGNORECASE,
)
COPY_INTENT_RE = re.compile(
    r"(скопир(уй|овать)|копи(руй|ровать)|сделай\s+копию)",
    re.IGNORECASE,
)
MOVE_INTENT_RE = re.compile(
    r"(перенес(и|ти)|перемест(и|ить)|отправ(ь|ить)|верн(и|уть).+обратно|move\s+file|move\s+folder)",
    re.IGNORECASE,
)
RENAME_INTENT_RE = re.compile(
    r"(переимен(уй|овать)|смени\s+имя|rename)",
    re.IGNORECASE,
)
DELETE_FOLDER_INTENT_RE = re.compile(
    r"(удал(и|ить)\s+папк|снеси\s+папк|убери\s+папк)",
    re.IGNORECASE,
)
DELETE_FILE_INTENT_RE = re.compile(
    r"(удал(и|ить)\s+файл|удал(и|ить)\s+документ|сотри\s+файл|убери\s+файл)",
    re.IGNORECASE,
)
VERIFY_IN_FILE_INTENT_RE = re.compile(
    r"((проверь|проверить|убедись|подтверди).+(файл|документ)|"
    r"(файл|документ).+(проверь|проверить|убедись|подтверди)|"
    r"прочитай.+и\s+проверь)",
    re.IGNORECASE | re.DOTALL,
)
# Правка содержимого (строка/фрагмент), а не удаление целого файла: «удали почту из файла …»
EDIT_IN_FILE_INTENT_RE = re.compile(
    r"(удал(и|ить)|убери|замен(и|ить)|редактир|выреж(и|ь)|исправ(ь|ить)).+(из\s+(документа|файла)|в\s+файл)",
    re.IGNORECASE | re.DOTALL,
)
DELETE_MIXED_INTENT_RE = re.compile(
    r"(удал(и|ить).*(папк).*(файл|документ)|удал(и|ить).*(файл|документ).*(папк))",
    re.IGNORECASE,
)
STATE_CHECK_INTENT_RE = re.compile(
    r"(удал(ил|яли)|перемест(и|ил|или)|на\s+месте|существу(ет|ют)|где\s+сейчас|где\s+наход|остал(ся|ась|ись))",
    re.IGNORECASE,
)

# Ordered patterns make behavior explicit and easy to extend.
INTENT_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("delete_mixed", DELETE_MIXED_INTENT_RE),
    ("edit_in_file", EDIT_IN_FILE_INTENT_RE),
    ("verify", VERIFY_IN_FILE_INTENT_RE),
    ("delete_folder", DELETE_FOLDER_INTENT_RE),
    ("delete_file", DELETE_FILE_INTENT_RE),
    ("create_folder", CREATE_FOLDER_INTENT_RE),
    ("rename", RENAME_INTENT_RE),
    ("copy", COPY_INTENT_RE),
    ("move", MOVE_INTENT_RE),
    ("state", STATE_CHECK_INTENT_RE),
    ("read", READ_INTENT_RE),
    ("typed_files", TYPED_FILES_INTENT_RE),
    ("list", LIST_INTENT_RE),
    ("find", FIND_INTENT_RE),
    # После typed_files/list/find: иначе «…классификация … и сохрани отчёт» попадёт в save раньше inventory.
    ("inventory", INVENTORY_INTENT_RE),
    ("save", SAVE_INTENT_RE),
]

INTENT_REQUIRED_TOOLS: dict[str, set[str]] = {
    "state": {"list_folder", "find_files", "find_folders", "stat_path"},
    "read": {"read_file"},
    "verify": {"read_file"},
    "save": {"write_note"},
    "typed_files": {"find_files"},
    "list": {"list_folder"},
    "find": {"find_files", "find_folders", "search_in_files"},
    "inventory": {"find_files", "find_folders", "list_folder"},
    "create_folder": {"create_folder"},
    "delete_mixed": {"delete_paths"},
    # Двухшаговое: сначала find_folders/find_files для уточнения пути, затем удаление.
    "delete_folder": {"find_folders", "delete_folder", "delete_folders"},
    "delete_file": {"find_files", "delete_file", "delete_files"},
    # Двухшаговое: сначала read_file, затем edit_file.
    "edit_in_file": {"read_file", "edit_file"},
    # Двухшаговое: сначала find_files/find_folders для уточнения пути, затем перемещение.
    "copy": {"find_files", "find_folders", "copy_file", "copy_files", "copy_folder", "copy_folders"},
    "move": {"find_files", "find_folders", "move_file", "move_files", "move_folder", "move_folders"},
    # Двухшаговое: сначала find_folders/find_files для уточнения пути, затем переименование.
    "rename": {"find_files", "find_folders", "rename_path"},
    # Ambiguous "file" intent: keep minimal safe probes instead of forcing the full tool set.
    "file": {"list_folder", "find_files", "find_folders", "stat_path"},
}


def needs_file_tool(message_text: str) -> bool:
    text = (message_text or "").strip()
    if not text:
        return False
    if FILE_EXT_RE.search(text):
        return True
    return bool(FILE_INTENT_RE.search(text))


def detect_file_intent(message_text: str) -> str:
    text = (message_text or "").strip()
    if not text:
        return "none"

    for intent, pattern in INTENT_PATTERNS:
        if pattern.search(text):
            return intent

    if FILE_EXT_RE.search(text):
        return "read"
    return "file"


def required_tools_for_intent(intent: str) -> set[str]:
    return set(INTENT_REQUIRED_TOOLS.get(intent, set()))


def inventory_requires_write(message_text: str) -> bool:
    """Нужно ли для inventory-запроса не только собрать данные, но и сохранить отчёт."""
    text = (message_text or "").casefold()
    if not text:
        return False
    has_report = any(token in text for token in ("отчёт", "отчет"))
    has_save = any(token in text for token in ("сохран", "запиш", "создай файл", "в файл"))
    return has_report and has_save


def inventory_requires_read(message_text: str) -> bool:
    """Классификация/анализ по содержимому — без read_file смысла нет."""
    text = (message_text or "").casefold()
    if not text:
        return False
    return bool(
        re.search(
            r"классификац|классифицир|инвентариз|"
            r"(проанализ|анализ)\w*[\s,.]+(?:текст|файл|документ)",
            text,
        )
    )


def typed_files_category_hint(message_text: str) -> str:
    """Категория файлов для typed_files-запроса по тексту пользователя."""
    text = (message_text or "").casefold()
    if not text:
        return ""
    if any(token in text for token in ("текстов", "text file", "text files", ".txt", " txt")):
        return "текстовые файлы"
    if any(token in text for token in ("документ", ".pdf", ".doc", ".docx", " pdf", " docx")):
        return "документы"
    if any(token in text for token in ("таблиц", ".xls", ".xlsx", ".csv", " xls", " xlsx", " csv")):
        return "таблицы"
    if any(token in text for token in ("фото", "изображ", ".jpg", ".jpeg", ".png", " jpg", " png")):
        return "изображения"
    if any(token in text for token in ("презентац", ".ppt", ".pptx", " pptx")):
        return "презентации"
    if any(token in text for token in ("архив", ".zip", ".rar", ".7z", " zip", " rar")):
        return "архивы"
    if any(token in text for token in ("аудио", "музык", ".mp3", " mp3")):
        return "аудио"
    if any(token in text for token in ("видео", ".mp4", " mp4")):
        return "видео"
    return ""


def rename_source_hint(message_text: str) -> str:
    """Исходное имя объекта в запросе на переименование: 'переименуй X в Y'."""
    text = (message_text or "").strip()
    if not text:
        return ""
    patterns = [
        r"(?:переимен(?:уй|овать)|смени\s+имя|rename)\s+(?:файл|папк[ауеи]?|документ)?\s*[\"«]?(.+?)[\"»]?\s+(?:в|на)\s+[\"«]?.+?[\"»]?\s*$",
    ]
    for pattern in patterns:
        m = re.search(pattern, text, re.IGNORECASE)
        if m:
            source = str(m.group(1) or "").strip(" \"'«»")
            return source
    return ""


def transfer_source_hint(message_text: str) -> str:
    """Источник в командах move/copy: 'перенеси X в папку Y', 'скопируй X в Y'."""
    text = (message_text or "").strip()
    if not text:
        return ""
    patterns = [
        r"(?:верн(?:и|уть)|отправ(?:ь|ить))\s+(?:файл(?:ы)?|папк(?:а|и|у|е)?|документ(?:ы)?)?\s*[\"«]?(.+?)[\"»]?\s+обратно\s+(?:в|во)\s+"
        r"(?:папк[ауеи]?|каталог|директори(?:ю|я))?.*$",
        r"(?:перенес(?:и|ти)|перемест(?:и|ить)|отправ(?:ь|ить)|скопир(?:уй|овать)|копир(?:уй|овать))\s+"
        r"(?:файл(?:ы)?|папк(?:а|и|у|е)?|документ(?:ы)?)?\s*[\"«]?(.+?)[\"»]?\s+"
        r"(?:из\s+папки\s+[\"«]?.+?[\"»]?\s+)?(?:в|во)\s+(?:папк[ауеи]?|каталог|директори(?:ю|я))?.*$",
    ]
    for pattern in patterns:
        m = re.search(pattern, text, re.IGNORECASE)
        if m:
            source = str(m.group(1) or "").strip(" \"'«»")
            return source
    return ""


def transfer_sources_hints(message_text: str) -> list[str]:
    """Список источников из batch move/copy команд: 'x, y и z'."""
    source = transfer_source_hint(message_text)
    if not source:
        return []
    cleaned_source = re.sub(r"^(?:файл(?:ы)?|папк(?:а|и)|документ(?:ы)?)\s+", "", source, flags=re.IGNORECASE)
    parts = [p.strip(" \"'«»") for p in re.split(r"\s*,\s*|\s+и\s+", cleaned_source) if p.strip(" \"'«»")]
    return parts if len(parts) > 1 else []


def transfer_source_kind_hint(message_text: str) -> str:
    """Тип источника в командах move/copy: file/folder."""
    text = (message_text or "").strip()
    if not text:
        return ""
    patterns = [
        r"(?:верн(?:и|уть)|отправ(?:ь|ить))\s+"
        r"(файл(?:ы)?|папк(?:а|и|у|е)?|документ(?:ы)?)",
        r"(?:перенес(?:и|ти)|перемест(?:и|ить)|отправ(?:ь|ить)|скопир(?:уй|овать)|копир(?:уй|овать))\s+"
        r"(файл(?:ы)?|папк(?:а|и|у|е)?|документ(?:ы)?)",
    ]
    for pattern in patterns:
        m = re.search(pattern, text, re.IGNORECASE)
        if not m:
            continue
        noun = str(m.group(1) or "").casefold()
        if noun.startswith("папк"):
            return "folder"
        if noun.startswith("файл") or noun.startswith("документ"):
            return "file"
    return ""


def delete_source_hint(message_text: str) -> str:
    """Источник в командах delete: 'удали файлы X, Y и Z' / 'удали папки A и B'."""
    text = (message_text or "").strip()
    if not text:
        return ""
    patterns = [
        r"(?:удал(?:и|ить)|сотри|убери)\s+(?:файл(?:ы)?|документ(?:ы)?)\s*[\"«]?(.+?)[\"»]?\s*$",
        r"(?:удал(?:и|ить)|снеси|убери)\s+(?:папк(?:а|и|у|е)?|директори(?:ю|я|и))\s*[\"«]?(.+?)[\"»]?\s*$",
    ]
    for pattern in patterns:
        m = re.search(pattern, text, re.IGNORECASE)
        if m:
            return str(m.group(1) or "").strip(" \"'«»")
    return ""


def delete_sources_hints(message_text: str) -> list[str]:
    """Список источников из batch delete-команд: 'x, y и z'."""
    source = delete_source_hint(message_text)
    if not source:
        return []
    cleaned_source = re.sub(
        r"^(?:файл(?:ы)?|папк(?:а|и)|документ(?:ы)?)\s+",
        "",
        source,
        flags=re.IGNORECASE,
    )
    parts = [p.strip(" \"'«»") for p in re.split(r"\s*,\s*|\s+и\s+", cleaned_source) if p.strip(" \"'«»")]
    return parts if len(parts) > 1 else []


def batch_source_kind_hint(message_text: str, file_intent: str) -> str:
    """Тип batch-источников для server-driven workflow."""
    if file_intent in {"delete_file"}:
        return "file"
    if file_intent in {"delete_folder"}:
        return "folder"
    if file_intent in {"copy", "move"}:
        return transfer_source_kind_hint(message_text)
    return ""


def batch_sources_hints(message_text: str, file_intent: str) -> list[str]:
    """Список batch-источников для copy/move/delete_*."""
    if file_intent in {"copy", "move"}:
        return transfer_sources_hints(message_text)
    if file_intent in {"delete_file", "delete_folder"}:
        return delete_sources_hints(message_text)
    return []


def transfer_destination_hint(message_text: str) -> str:
    """Назначение в командах move/copy: '... в папку Y', '... обратно в Downloads'."""
    text = (message_text or "").strip()
    if not text:
        return ""
    patterns = [
        r"(?:верн(?:и|уть)|отправ(?:ь|ить))\s+(?:файл(?:ы)?|папк(?:а|и|у|е)?|документ(?:ы)?)?\s*[\"«]?.+?[\"»]?\s+"
        r"обратно\s+(?:в|во)\s+(?:папк[ауеи]?|каталог|директори(?:ю|я))?\s*[\"«]?(.+?)[\"»]?\s*$",
        r"(?:перенес(?:и|ти)|перемест(?:и|ить)|отправ(?:ь|ить)|скопир(?:уй|овать)|копир(?:уй|овать))\s+"
        r"(?:файл(?:ы)?|папк(?:а|и|у|е)?|документ(?:ы)?)?\s*[\"«]?.+?[\"»]?\s+"
        r"(?:из\s+папки\s+[\"«]?.+?[\"»]?\s+)?(?:в|во)\s+(?:папк[ауеи]?|каталог|директори(?:ю|я))?\s*[\"«]?(.+?)[\"»]?\s*$",
    ]
    for pattern in patterns:
        m = re.search(pattern, text, re.IGNORECASE)
        if m:
            destination = str(m.group(1) or "").strip(" \"'«»")
            return destination
    return ""


def _normalize_create_folder_parent(parent: str) -> str:
    """Нормализовать устойчивые алиасы корневой папки Downloads."""
    value = str(parent or "").strip().strip("\"'«»")
    if not value:
        return ""
    if "/" in value or "\\" in value:
        return value
    downloads_aliases = {
        "downloads",
        "download",
        "загрузки",
        "загрузках",
        "загрузке",
        "загрузку",
        "загрузка",
        "загрузок",
    }
    return "Downloads" if value.casefold() in downloads_aliases else value


def create_folder_path_hint(message_text: str) -> str:
    """Путь для create_folder из команды вида 'создай папку X в Downloads'."""
    text = (message_text or "").strip()
    if not text:
        return ""
    patterns = [
        r"(?:созд(?:ай|ать)|сделай|организуй)\s+папк[ауеи]?\s*[\"«]?(.+?)[\"»]?\s+"
        r"(?:в|во)\s+(?:папк[ауеи]?|каталог|директори(?:ю|я))?\s*[\"«]?(.+?)[\"»]?\s*$",
        r"(?:нов(?:ую|ая))\s+папк[ауеи]?\s*[\"«]?(.+?)[\"»]?\s+"
        r"(?:в|во)\s+(?:папк[ауеи]?|каталог|директори(?:ю|я))?\s*[\"«]?(.+?)[\"»]?\s*$",
        r"(?:созд(?:ай|ать)|сделай|организуй)\s+(?:в|во)\s+"
        r"(?:папк[ауеи]?|каталог|директори(?:ю|я))?\s*[\"«]?(.+?)[\"»]?\s+"
        r"папк[ауеи]?\s*[\"«]?(.+?)[\"»]?\s*$",
    ]
    for pattern in patterns:
        m = re.search(pattern, text, re.IGNORECASE)
        if not m:
            continue
        if pattern.startswith(r"(?:созд(?:ай|ать)|сделай|организуй)\s+(?:в|во)"):
            parent = str(m.group(1) or "").strip(" \"'«»")
            folder_name = str(m.group(2) or "").strip(" \"'«»")
        else:
            folder_name = str(m.group(1) or "").strip(" \"'«»")
            parent = str(m.group(2) or "").strip(" \"'«»")
        if folder_name and parent:
            parent_norm = _normalize_create_folder_parent(parent).rstrip("/\\")
            folder_norm = folder_name.lstrip("/\\")
            return f"{parent_norm}/{folder_norm}"
    return ""


def list_path_hint(message_text: str) -> str:
    """Путь папки для list-запросов вида 'покажи содержимое папки X'."""
    text = (message_text or "").strip()
    if not text:
        return ""
    patterns = [
        r"(?:покажи|показать)\s+(?:содержим\w*\s+)?(?:папк[ауеи]?|каталог[еуа]?|директори(?:ю|я))\s*[\"«]?(.+?)[\"»]?\s*$",
        r"(?:что\s+в|что\s+наход[ия]тс[яь]\s+в)\s+(?:папк[ауеи]?|каталог[еуа]?|директори(?:ю|я))\s*[\"«]?(.+?)[\"»]?\s*$",
        r"(?:содержим\w*)\s+(?:папк[ауеи]?|каталог[еуа]?|директори(?:ю|я))\s*[\"«]?(.+?)[\"»]?\s*$",
    ]
    for pattern in patterns:
        m = re.search(pattern, text, re.IGNORECASE)
        if m:
            return str(m.group(1) or "").strip(" \"'«»")
    return ""

def find_target_hint(message_text: str) -> tuple[str, str]:
    """Цель поиска для запросов вида 'найди файл X' / 'найди папку Y'."""
    text = (message_text or "").strip()
    if not text:
        return "", ""
    patterns: list[tuple[str, str]] = [
        ("file", r"(?:найд(?:и|ите)|поиск(?:ай|ать)?)\s+(?:файл|документ)\s*[\"«]?(.+?)[\"»]?\s*$"),
        ("folder", r"(?:найд(?:и|ите)|поиск(?:ай|ать)?)\s+(?:папк[ауеи]?|директори(?:ю|я))\s*[\"«]?(.+?)[\"»]?\s*$"),
    ]
    for kind, pattern in patterns:
        m = re.search(pattern, text, re.IGNORECASE)
        if m:
            target = str(m.group(1) or "").strip(" \"'«»")
            target = re.sub(r"\s+в\s+(?:папк[ауеи]?|каталог[еуа]?|директори(?:и|ю|я))\s+.+$", "", target, flags=re.IGNORECASE)
            if target:
                return kind, target
    return "", ""


_LOCATE_TOOLS = frozenset({"find_files", "find_folders", "stat_path", "list_folder"})
_DELETE_FOLDER_TOOLS = frozenset({"delete_folder", "delete_folders", "delete_paths"})
_DELETE_FILE_TOOLS = frozenset({"delete_file", "delete_files"})
_MOVE_TOOLS = frozenset({"move_file", "move_files", "move_folder", "move_folders"})
_COPY_TOOLS = frozenset({"copy_file", "copy_files", "copy_folder", "copy_folders"})
_RENAME_TOOLS = frozenset({"rename_path"})


def _extract_tool_payload(result: object) -> dict | None:
    if not isinstance(result, dict):
        return None
    content = result.get("content") or []
    if not (isinstance(content, list) and content and isinstance(content[0], dict)):
        return None
    raw_text = content[0].get("text", "")
    if not isinstance(raw_text, str) or not raw_text.strip():
        return None
    try:
        data = json.loads(raw_text)
    except (TypeError, ValueError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _latest_tool_payload(
    executed_tools: list[tuple[str, object, object]],
    tool_names: frozenset[str],
) -> dict | None:
    for name, result, _ in reversed(executed_tools):
        if name in tool_names:
            return _extract_tool_payload(result)
    return None


def _has_single_found_result(
    executed_tools: list[tuple[str, object, object]],
    locate_tools: frozenset[str],
) -> bool:
    return _found_result_count(executed_tools, locate_tools) == 1


def _found_result_count(
    executed_tools: list[tuple[str, object, object]],
    locate_tools: frozenset[str],
) -> int:
    seen: set[str] = set()
    fallback_seen = 0
    for name, result, _ in executed_tools:
        if name not in locate_tools:
            continue
        payload = _extract_tool_payload(result)
        if not isinstance(payload, dict):
            continue
        found = payload.get("found")
        if not isinstance(found, list):
            continue
        for item in found:
            if not isinstance(item, dict):
                continue
            key = str(item.get("rooted_path", "") or item.get("path", "") or "").strip()
            if key:
                seen.add(key)
            else:
                fallback_seen += 1
    return len(seen) if seen else fallback_seen


def _resolved_source_kind(executed_tools: list[tuple[str, object, object]]) -> str:
    """Определить тип однозначно найденного источника для move/copy/rename."""
    file_count = _found_result_count(executed_tools, frozenset({"find_files"}))
    folder_count = _found_result_count(executed_tools, frozenset({"find_folders"}))
    if file_count > 0 and folder_count == 0:
        return "file"
    if folder_count > 0 and file_count == 0:
        return "folder"
    return ""


def effective_required_tools(
    file_intent: str,
    base_required: set[str],
    executed_tools: list[tuple[str, object, object]],
) -> set[str]:
    """Двухшаговое принуждение для деструктивных и перемещающих операций.

    delete_folder/delete_file/move/copy: сначала locate-инструмент, затем действие.
    edit_in_file: сначала read_file, затем edit_file.
    """
    names = {n for n, _, _ in executed_tools}

    if file_intent == "edit_in_file":
        if "read_file" not in names:
            return {"read_file"}
        if "edit_file" not in names:
            return {"edit_file"}
        return set()

    if file_intent == "delete_folder":
        if not (names & _LOCATE_TOOLS):
            return {"find_folders"}
        found_count = _found_result_count(executed_tools, frozenset({"find_folders"}))
        if not (names & _DELETE_FOLDER_TOOLS):
            if found_count == 1:
                return {"delete_folder"}
            if found_count > 1:
                return {"delete_folders"}
        return set()

    if file_intent == "delete_file":
        if not (names & _LOCATE_TOOLS):
            return {"find_files"}
        found_count = _found_result_count(executed_tools, frozenset({"find_files"}))
        if not (names & _DELETE_FILE_TOOLS):
            if found_count == 1:
                return {"delete_file"}
            if found_count > 1:
                return {"delete_files"}
        return set()

    if file_intent == "move":
        if not (names & _LOCATE_TOOLS):
            return {"find_files", "find_folders"}
        source_kind = _resolved_source_kind(executed_tools)
        if not (names & _MOVE_TOOLS):
            if source_kind == "file":
                found_count = _found_result_count(executed_tools, frozenset({"find_files"}))
                return {"move_file"} if found_count == 1 else {"move_files"}
            if source_kind == "folder":
                found_count = _found_result_count(executed_tools, frozenset({"find_folders"}))
                return {"move_folder"} if found_count == 1 else {"move_folders"}
        return set()

    if file_intent == "copy":
        if not (names & _LOCATE_TOOLS):
            return {"find_files", "find_folders"}
        source_kind = _resolved_source_kind(executed_tools)
        if not (names & _COPY_TOOLS):
            if source_kind == "file":
                found_count = _found_result_count(executed_tools, frozenset({"find_files"}))
                return {"copy_file"} if found_count == 1 else {"copy_files"}
            if source_kind == "folder":
                found_count = _found_result_count(executed_tools, frozenset({"find_folders"}))
                return {"copy_folder"} if found_count == 1 else {"copy_folders"}
        return set()

    if file_intent == "rename":
        if not (names & _LOCATE_TOOLS):
            return {"find_files", "find_folders"}
        if not (names & _RENAME_TOOLS) and (
            _has_single_found_result(executed_tools, frozenset({"find_files"}))
            or _has_single_found_result(executed_tools, frozenset({"find_folders"}))
        ):
            return {"rename_path"}
        return set()

    if file_intent == "inventory" and ("read_file" in base_required or "write_note" in base_required):
        # Цепочка: поиск/список → при классификации хотя бы одно чтение → отчёт.
        # После первого read_file разрешаем {read_file, write_note}, чтобы дочитать несколько файлов
        # до write_note (иначе второй read_file считался «не тем» первым инструментом).
        if not (names & _LOCATE_TOOLS):
            return {"find_files", "find_folders", "list_folder"}
        if "read_file" in base_required and "read_file" not in names:
            return {"read_file"}
        if "write_note" in base_required and "write_note" not in names:
            if "read_file" in base_required and "read_file" in names:
                return {"read_file", "write_note"}
            return {"write_note"}
        return set()

    return base_required

