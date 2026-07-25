"""Deterministic renderers for tool outputs."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from .cron_humanize import cron_dow_is_weekdays


def extract_tool_payload(tool_result: dict[str, Any]) -> dict[str, Any] | None:
    if not isinstance(tool_result, dict):
        return None
    content = tool_result.get("content") or []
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


def _render_batch_result_summary(prefix: str, success_count: int, error_count: int) -> str:
    if error_count:
        return f"{prefix}: {success_count}. Ошибок: {error_count}."
    return f"{prefix}: {success_count}."


def render_action_tool_answer(
    executed_tools: list[tuple[str, dict[str, Any], dict[str, Any]]],
    file_intent: str,
) -> str | None:
    """Deterministic answer for mutation-like intents (copy/rename/create/delete-folder)."""
    intent_tools: dict[str, set[str]] = {
        "copy": {"copy_file", "copy_files", "copy_folder", "copy_folders"},
        "move": {"move_file", "move_files", "move_folder", "move_folders"},
        "rename": {"rename_path"},
        "create_folder": {"create_folder"},
        "delete_file": {"delete_file", "delete_files"},
        "delete_folder": {"delete_folder", "delete_folders", "delete_paths"},
        "delete_mixed": {"delete_paths"},
        "inventory": {"write_note"},
        "file": {"write_note"},
    }
    tools = intent_tools.get(file_intent)
    if not tools:
        return None
    relevant = [(name, result) for name, result, _ in executed_tools if name in tools]
    if not relevant:
        return None
    tool_name, tool_result = relevant[-1]
    if tool_result.get("error"):
        return f"Не удалось выполнить действие ({tool_name}): {tool_result['error']}"
    payload = extract_tool_payload(tool_result) or {}
    if payload.get("error"):
        return f"Не удалось выполнить действие ({tool_name}): {payload['error']}"
    if tool_name in {"copy_file", "copy_folder"} and payload.get("copied"):
        return f"Готово. Скопировано: {payload.get('source', '')} -> {payload.get('destination', '')}."
    if tool_name in {"copy_files", "copy_folders"}:
        copied = payload.get("copied") or []
        errors = payload.get("errors") or []
        return _render_batch_result_summary("Готово. Скопировано объектов", len(copied), len(errors))
    if tool_name in {"move_file", "move_folder"} and ("error" not in payload):
        src = str(payload.get("source", "") or "").strip()
        dst = str(payload.get("destination", "") or "").strip()
        if src and dst:
            return f"Готово. Перемещено: {src} -> {dst}."
        return "Готово. Перемещение выполнено."
    if tool_name in {"move_files", "move_folders"}:
        moved = payload.get("moved") or []
        errors = payload.get("errors") or []
        return _render_batch_result_summary("Готово. Перемещено объектов", len(moved), len(errors))
    if tool_name == "rename_path" and payload.get("renamed"):
        return f"Готово. Переименовано: {payload.get('old_path', '')} -> {payload.get('new_path', '')}."
    if tool_name == "create_folder" and ("error" not in payload):
        if payload.get("created"):
            return f"Готово. Папка создана: {payload.get('path', '')}."
        if payload.get("exists"):
            return f"Папка уже существует: {payload.get('path', '')}."
    if tool_name == "delete_file" and payload.get("deleted"):
        return f"Готово. Файл удалён: {payload.get('path', '')}."
    if tool_name == "delete_files":
        deleted = payload.get("deleted") or []
        errors = payload.get("errors") or []
        return _render_batch_result_summary("Готово. Удалено файлов", len(deleted), len(errors))
    if tool_name == "delete_folder" and payload.get("deleted"):
        return f"Готово. Папка удалена: {payload.get('path', '')}."
    if tool_name == "delete_folders":
        deleted = payload.get("deleted") or []
        errors = payload.get("errors") or []
        return _render_batch_result_summary("Готово. Удалено папок", len(deleted), len(errors))
    if tool_name == "delete_paths":
        deleted_files = payload.get("deleted_files") or []
        deleted_folders = payload.get("deleted_folders") or []
        errors = payload.get("errors") or []
        return (
            f"Готово. Удалено файлов: {len(deleted_files)}, "
            f"папок: {len(deleted_folders)}. Ошибок: {len(errors)}."
        )
    if tool_name == "write_note" and ("error" not in payload):
        saved_path = str(payload.get("path", "") or "").strip()
        if saved_path:
            return f"Готово. Файл создан: {saved_path}."
        return "Готово. Файл создан."
    return None


def format_size(size_bytes: int | float | None) -> str:
    if not isinstance(size_bytes, (int, float)):
        return "0 Б"
    size = float(size_bytes)
    for unit in ("Б", "КБ", "МБ", "ГБ", "ТБ"):
        if size < 1024:
            if unit == "Б":
                return f"{int(size)} {unit}"
            return f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} ПБ"


def _format_dt_short(value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        return "—"
    try:
        return datetime.fromisoformat(value).strftime("%d.%m.%Y %H:%M")
    except ValueError:
        return value


def _human_schedule_prefix(task_type: str, cron_expr: str) -> str:
    task_type_norm = (task_type or "").strip().lower()
    cron = (cron_expr or "").strip()
    if task_type_norm == "once":
        return "Разово"
    if task_type_norm != "cron":
        return ""
    if cron:
        parts = cron.split()
        if len(parts) == 5:
            minute, hour, dom, month, dow = parts
            if dom == "*" and month == "*" and dow == "*":
                return f"Ежедневно в {int(hour):02d}:{int(minute):02d}" if hour.isdigit() and minute.isdigit() else "Ежедневно"
            if cron_dow_is_weekdays(dow):
                return f"По будням в {int(hour):02d}:{int(minute):02d}" if hour.isdigit() and minute.isdigit() else "По будням"
            if dow != "*":
                return f"Еженедельно в {int(hour):02d}:{int(minute):02d}" if hour.isdigit() and minute.isdigit() else "Еженедельно"
    return "Регулярно"


def render_scheduled_tasks_response(tool_result: dict[str, Any]) -> str | None:
    if not isinstance(tool_result, dict):
        return None
    if tool_result.get("error"):
        return f"Ошибка списка задач: {tool_result['error']}"
    content = tool_result.get("content") or []
    if not (isinstance(content, list) and content and isinstance(content[0], dict)):
        return None
    raw_text = content[0].get("text", "")
    if not isinstance(raw_text, str) or not raw_text.strip():
        return None
    try:
        tasks = json.loads(raw_text)
    except (TypeError, ValueError, json.JSONDecodeError):
        return None
    if not isinstance(tasks, list):
        return None
    if not tasks:
        return "Запланированных задач нет."

    def _sort_key(item: dict[str, Any]) -> tuple[int, str]:
        value = str(item.get("next_run") or item.get("run_at") or "").strip()
        if not value:
            return (1, "9999-12-31T23:59:59")
        try:
            dt = datetime.fromisoformat(value)
            return (0, dt.isoformat())
        except (TypeError, ValueError):
            return (1, value)

    tasks_sorted = sorted((t for t in tasks if isinstance(t, dict)), key=_sort_key)
    active_tasks = [t for t in tasks_sorted if str(t.get("status", "")).strip().lower() == "active"]
    history_tasks = [t for t in tasks_sorted if str(t.get("status", "")).strip().lower() != "active"]

    lines = ["Задачи:"]
    if active_tasks:
        for idx, task in enumerate(active_tasks, start=1):
            prompt = str(task.get("action_prompt", "") or "").strip()
            status = str(task.get("status", "?") or "?")
            prefix = _human_schedule_prefix(
                str(task.get("task_type", "") or ""),
                str(task.get("cron_expr", "") or ""),
            )
            next_run = _format_dt_short(task.get("next_run") or task.get("run_at"))
            title = f"{prefix}: {prompt}".strip(": ") if prefix else prompt
            lines.append("")
            lines.append(f"{idx}. [{status}] {title}")
            lines.append(f"   Следующий запуск: {next_run}")
            last_run = task.get("last_run")
            if last_run:
                lines.append(f"   Последний запуск: {_format_dt_short(last_run)}")
    else:
        lines.append("")
        lines.append("Активных задач нет.")

    if history_tasks:
        lines.append("")
        lines.append("Недавние:")
        for task in history_tasks[:10]:
            prompt = str(task.get("action_prompt", "") or "").strip()
            status = str(task.get("status", "?") or "?")
            lines.append(f"- [{status}] {prompt}")
            lines.append(f"  Последний запуск: {_format_dt_short(task.get('last_run') or task.get('run_at'))}")
    return "\n".join(lines)


def render_list_folder_response(tool_result: dict[str, Any], tool_args: dict[str, Any] | None = None) -> str | None:
    """Deterministic compact response for list_folder tool."""
    if not isinstance(tool_result, dict):
        return None
    if tool_result.get("error"):
        return f"Ошибка доступа к папке: {tool_result['error']}"
    content = tool_result.get("content") or []
    if not (isinstance(content, list) and content and isinstance(content[0], dict)):
        return None
    raw_text = content[0].get("text", "")
    if not isinstance(raw_text, str) or not raw_text.strip():
        return None
    if raw_text.startswith("Error:"):
        return f"Ошибка доступа к папке: {raw_text.removeprefix('Error:').strip()}"
    try:
        data = json.loads(raw_text)
    except (TypeError, ValueError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None

    path = data.get("path", "")
    requested_path = ""
    if isinstance(tool_args, dict):
        requested_path = str(tool_args.get("path", "") or "").strip()
    if path in ("", ".", "./") and requested_path:
        path = requested_path
    items = data.get("items") or []
    if not isinstance(items, list):
        return None
    if data.get("error"):
        return f"Не удалось открыть папку '{path}': {data['error']}"

    dirs = [i for i in items if isinstance(i, dict) and i.get("type") == "dir"]
    files = [i for i in items if isinstance(i, dict) and i.get("type") == "file"]
    lines: list[str] = [
        f"📂 Содержимое папки '{path}':",
        "",
        f"- 📁 Папок: {len(dirs)}",
        f"- 📄 Файлов: {len(files)}",
        f"- Всего объектов: {len(items)}",
    ]

    if not items:
        lines.append("Папка пустая.")
        return "\n".join(lines)

    lines.append("")
    max_items = 20
    shown_items = items[:max_items]
    for idx, item in enumerate(shown_items):
        is_last_shown = idx == len(shown_items) - 1 and len(items) <= max_items
        branch = "└─" if is_last_shown else "├─"
        name = item.get("name", "?")
        if item.get("type") == "dir":
            count = item.get("items_count", 0)
            total_size = format_size(item.get("total_size", 0))
            lines.append(f"  {branch} 📁 {name}  ({count} эл., {total_size})")
        else:
            size = format_size(item.get("size", 0))
            lines.append(f"  {branch} 📄 {name}  ({size})")
    if len(items) > max_items:
        lines.append(f"  └─ ... ещё {len(items) - max_items} объектов")
    return "\n".join(lines)


def render_stat_path_response(tool_result: dict[str, Any]) -> str | None:
    """Deterministic response for stat_path tool."""
    if not isinstance(tool_result, dict):
        return None
    if tool_result.get("error"):
        return f"Не удалось проверить путь: {tool_result['error']}"
    data = extract_tool_payload(tool_result)
    if not isinstance(data, dict):
        return None
    if data.get("error"):
        return f"Не удалось проверить путь: {data['error']}"
    rooted = str(data.get("rooted_path", "") or data.get("path", "") or "").strip()
    root = str(data.get("root", "") or "").strip()
    exists = bool(data.get("exists"))
    if not exists:
        return f"Путь не найден: {rooted or data.get('path', '')}."
    kind = str(data.get("type", "") or "")
    lines = [f"Путь существует: {rooted}."]
    if root:
        lines.append(f"Корневая папка: {root}")
    if kind == "file":
        lines.append("Тип: файл")
        if "size" in data:
            lines.append(f"Размер: {data.get('size', 0)} байт")
        if data.get("extension"):
            lines.append(f"Расширение: {data['extension']}")
    elif kind == "dir":
        lines.append("Тип: папка")
        if "items_count" in data:
            lines.append(f"Объектов: {data.get('items_count', 0)}")
        if "total_size" in data:
            lines.append(f"Суммарный размер: {data.get('total_size', 0)} байт")
    if data.get("modified"):
        lines.append(f"Изменён: {data['modified']}")
    return "\n".join(lines)


def _format_modified_short(value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        return ""
    try:
        return datetime.fromisoformat(value).strftime("%d.%m.%Y в %H:%M")
    except ValueError:
        return value


def _pluralize_ru(count: int, one: str, few: str, many: str) -> str:
    n = abs(int(count))
    if n % 10 == 1 and n % 100 != 11:
        return one
    if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14):
        return few
    return many


def _agree_found_verb(count: int, noun_one: str) -> str:
    """Согласовать 'найден/найдена/найдены/найдено' с количеством и родом."""
    n = abs(int(count))
    if n == 0:
        return "найдено"
    if n % 10 == 1 and n % 100 != 11:
        if noun_one.endswith(("а", "я")):
            return "найдена"
        return "найден"
    if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14):
        return "найдены"
    return "найдено"


def _describe_find_files_request(tool_args: dict[str, Any] | None) -> tuple[str, str, str]:
    if not isinstance(tool_args, dict):
        return ("файл", "файла", "файлов")
    pattern = str(tool_args.get("pattern", "") or "").strip().casefold()
    ext = str(tool_args.get("ext", "") or "").strip().casefold()
    if pattern in {"txt", ".txt", "text", "text files", "текст", "текстовый", "текстовые", "текстовых", "текстовые файлы"}:
        return ("текстовый файл (.txt)", "текстовых файла (.txt)", "текстовых файлов (.txt)")
    if pattern in {"document", "documents", "doc", "docx", ".doc", ".docx", "pdf", ".pdf", "документ", "документы"}:
        return ("документ", "документа", "документов")
    if pattern in {"table", "tables", "spreadsheet", "spreadsheets", "xls", ".xls", "xlsx", ".xlsx", "csv", ".csv", "таблица", "таблицы"}:
        return ("таблица", "таблицы", "таблиц")
    if pattern in {"image", "images", "photo", "photos", "picture", "pictures", "jpg", ".jpg", "jpeg", ".jpeg", "png", ".png", "изображение", "изображения", "фото"}:
        return ("изображение", "изображения", "изображений")
    if pattern in {"presentation", "presentations", "ppt", ".ppt", "pptx", ".pptx", "презентация", "презентации"}:
        return ("презентация", "презентации", "презентаций")
    if pattern in {"archive", "archives", "zip", ".zip", "rar", ".rar", "7z", ".7z", "архив", "архивы"}:
        return ("архив", "архива", "архивов")
    if pattern in {"audio", "music", "song", "songs", "mp3", ".mp3", "аудио", "музыка"}:
        return ("аудиофайл", "аудиофайла", "аудиофайлов")
    if pattern in {"video", "videos", "movie", "movies", "mp4", ".mp4", "видео"}:
        return ("видеофайл", "видеофайла", "видеофайлов")
    token = ext or pattern
    if token in {"txt", ".txt"}:
        return ("текстовый файл (.txt)", "текстовых файла (.txt)", "текстовых файлов (.txt)")
    if token in {"doc", "docx", ".doc", ".docx", "pdf", ".pdf"}:
        return ("документ", "документа", "документов")
    if token in {"xls", ".xls", "xlsx", ".xlsx", "csv", ".csv"}:
        return ("таблица", "таблицы", "таблиц")
    if token in {"jpg", ".jpg", "jpeg", ".jpeg", "png", ".png"}:
        return ("изображение", "изображения", "изображений")
    if token in {"ppt", ".ppt", "pptx", ".pptx"}:
        return ("презентация", "презентации", "презентаций")
    if token in {"zip", ".zip", "rar", ".rar", "7z", ".7z"}:
        return ("архив", "архива", "архивов")
    if token in {"mp3", ".mp3"}:
        return ("аудиофайл", "аудиофайла", "аудиофайлов")
    if token in {"mp4", ".mp4"}:
        return ("видеофайл", "видеофайла", "видеофайлов")
    if ext:
        return (f"файл ({ext})", f"файла ({ext})", f"файлов ({ext})")
    if pattern:
        return (f"файл по шаблону {pattern}", f"файла по шаблону {pattern}", f"файлов по шаблону {pattern}")
    return ("файл", "файла", "файлов")


def render_find_files_response(tool_result: dict[str, Any], tool_args: dict[str, Any] | None = None) -> str | None:
    """Deterministic response for typed file queries."""
    if not isinstance(tool_result, dict):
        return None
    if tool_result.get("error"):
        return f"Ошибка поиска файлов: {tool_result['error']}"
    data = extract_tool_payload(tool_result)
    if not isinstance(data, dict):
        return None
    if data.get("error"):
        return f"Ошибка поиска файлов: {data['error']}"

    found = data.get("found") or []
    if not isinstance(found, list):
        return None

    root = ""
    if isinstance(tool_args, dict):
        root = str(tool_args.get("root", "") or "").strip()
    one, few, many = _describe_find_files_request(tool_args)
    files_label = _pluralize_ru(len(found), one, few, many)
    found_verb = _agree_found_verb(len(found), one)

    if root:
        lines = [f"В папке {root} {found_verb} {len(found)} {files_label}:"]
    else:
        lines = [f"{found_verb.capitalize()} {len(found)} {files_label}:"]

    if not found:
        if root:
            return f"В папке {root} {_pluralize_ru(0, one, few, many)} не найдено."
        return f"{_pluralize_ru(0, one, few, many).capitalize()} не найдено."

    shown = found[:20]
    for idx, item in enumerate(shown, start=1):
        if not isinstance(item, dict):
            continue
        path = str(item.get("path", "") or item.get("rooted_path", "") or "").strip()
        if root and path.startswith(f"{root}/"):
            path = path[len(root) + 1:]
        size = item.get("size", 0)
        modified = _format_modified_short(item.get("modified"))
        line = f"{idx}. {path or 'файл'}"
        if isinstance(size, int):
            line += f" — {size} байт"
        if modified:
            line += f", изменён {modified}"
        lines.append(line)
    if len(found) > len(shown):
        lines.append(f"... и ещё {len(found) - len(shown)} файлов")
    return "\n".join(lines)


def render_find_path_response(tool_name: str, tool_result: dict[str, Any], tool_args: dict[str, Any] | None = None) -> str | None:
    """Deterministic response for explicit 'find file/folder' queries."""
    if tool_name not in {"find_files", "find_folders"}:
        return None
    if not isinstance(tool_result, dict):
        return None
    if tool_result.get("error"):
        return f"Ошибка поиска: {tool_result['error']}"
    data = extract_tool_payload(tool_result)
    if not isinstance(data, dict):
        return None
    found = data.get("found") or []
    if not isinstance(found, list):
        return None
    pattern = ""
    root = ""
    if isinstance(tool_args, dict):
        pattern = str(tool_args.get("pattern", "") or "").strip()
        root = str(tool_args.get("root", "") or "").strip()

    noun_one = "Файл" if tool_name == "find_files" else "Папка"
    noun_many = "файла" if tool_name == "find_files" else "папки"

    if not found:
        where = f" в папке {root}" if root else " в разрешённых папках"
        if pattern:
            return f'{noun_one} "{pattern}" не найден{where}.'
        return f"{noun_one} не найден{where}."

    if len(found) == 1 and isinstance(found[0], dict):
        item = found[0]
        path = str(item.get("rooted_path", "") or item.get("path", "") or "").strip()
        return f'{noun_one} "{pattern or path}" найден: {path}.'

    lines = [f'Найдено {len(found)} {noun_many} по запросу "{pattern}":']
    for idx, item in enumerate(found[:20], start=1):
        if not isinstance(item, dict):
            continue
        path = str(item.get("rooted_path", "") or item.get("path", "") or "").strip()
        lines.append(f"{idx}. {path}")
    if len(found) > 20:
        lines.append(f"... и ещё {len(found) - 20}")
    return "\n".join(lines)


def render_deterministic_tool_answer(
    executed_tools: list[tuple[str, dict[str, Any], dict[str, Any]]],
    file_intent: str,
    preferred_path: str | None = None,
) -> str | None:
    """Render deterministic answer only for specific intents/tools."""
    if file_intent == "typed_files":
        best_rendered: str | None = None
        best_score = -1
        for name, result, args in executed_tools:
            if name != "find_files":
                continue
            payload = extract_tool_payload(result) or {}
            found = payload.get("found") or []
            found_count = len(found) if isinstance(found, list) else 0
            _, _, many = _describe_find_files_request(args)
            label = many
            # Предпочитаем непустой результат. При равенстве — более "категорийный"
            # ответ вроде "таблиц/документов", а не "файлов по шаблону ...".
            label_bonus = 0 if "по шаблону" in label else 1
            score = found_count * 10 + label_bonus
            rendered_find = render_find_files_response(result, args)
            if rendered_find and score > best_score:
                best_score = score
                best_rendered = rendered_find
        if best_rendered:
            return best_rendered
        return None
    if file_intent == "find":
        for name, result, args in reversed(executed_tools):
            if name in {"find_files", "find_folders"}:
                rendered_find = render_find_path_response(name, result, args)
                if rendered_find:
                    return rendered_find
        return None

    if file_intent not in {"list", "state", "file"}:
        return None
    for name, result, _ in reversed(executed_tools):
        if name == "stat_path":
            rendered_stat = render_stat_path_response(result)
            if rendered_stat:
                return rendered_stat
    used_list_folder = [(name, result, args) for name, result, args in executed_tools if name == "list_folder"]
    if not used_list_folder:
        return None
    # If request is ambiguous ("file"), prefer deterministic folder rendering only
    # when there were no stronger content/search tools in this turn.
    if file_intent == "file":
        has_stronger_tools = any(name in {"read_file", "search_in_files", "find_files"} for name, _, _ in executed_tools)
        if has_stronger_tools:
            return None

    def _extract_result_path(tool_result: dict[str, Any]) -> str:
        if not isinstance(tool_result, dict):
            return ""
        content = tool_result.get("content") or []
        if not (isinstance(content, list) and content and isinstance(content[0], dict)):
            return ""
        raw_text = content[0].get("text", "")
        if not isinstance(raw_text, str) or not raw_text.strip():
            return ""
        try:
            data = json.loads(raw_text)
        except (TypeError, ValueError, json.JSONDecodeError):
            return ""
        if not isinstance(data, dict):
            return ""
        return str(data.get("path", "") or "").strip()

    selected = used_list_folder[0]
    preferred = (preferred_path or "").strip().casefold()
    if preferred:
        best_score = -1
        for candidate in used_list_folder:
            _, result, args = candidate
            arg_path = str((args or {}).get("path", "") or "").strip()
            result_path = _extract_result_path(result)
            arg_norm = arg_path.casefold()
            res_norm = result_path.casefold()
            score = 0
            if arg_norm == preferred or res_norm == preferred:
                score = 3
            elif arg_norm.startswith(f"{preferred}/") or res_norm.startswith(f"{preferred}/"):
                score = 2
            elif preferred in arg_norm or preferred in res_norm:
                score = 1
            if score > best_score:
                best_score = score
                selected = candidate

    tool_name, result, args = selected
    if tool_name == "list_folder":
        rendered = render_list_folder_response(result, args)
        if rendered:
            return rendered
    return None


def humanize_confirmed_result(tool_name: str, content_text: str) -> str:
    """Transform confirmed tool JSON output into human-readable text."""
    try:
        data = json.loads(content_text) if isinstance(content_text, str) else content_text
    except (TypeError, ValueError, json.JSONDecodeError):
        return content_text or "Готово."

    if not isinstance(data, dict):
        return content_text or "Готово."

    if tool_name == "delete_file":
        if data.get("deleted"):
            path = data.get("path", "файл")
            size = data.get("size")
            if isinstance(size, int):
                return f"Файл удалён: {path} ({size} байт)."
            return f"Файл удалён: {path}."
        if data.get("error"):
            return f"Не удалось удалить файл: {data['error']}"

    if tool_name == "delete_files":
        deleted = data.get("deleted") or []
        errors = data.get("errors") or []
        return _render_batch_result_summary("Удалено файлов", len(deleted), len(errors))

    if tool_name == "delete_folder":
        if data.get("deleted"):
            path = data.get("path", "папка")
            items_count = data.get("items_count")
            total_size = data.get("total_size")
            if isinstance(items_count, int) and isinstance(total_size, int):
                return f"Папка удалена: {path}. Удалено объектов: {items_count}, общий размер: {total_size} байт."
            return f"Папка удалена: {path}."
        if data.get("error"):
            return f"Не удалось удалить папку: {data['error']}"

    if tool_name == "delete_folders":
        deleted = data.get("deleted") or []
        errors = data.get("errors") or []
        return _render_batch_result_summary("Удалено папок", len(deleted), len(errors))

    if tool_name == "delete_paths":
        deleted_files = data.get("deleted_files") or []
        deleted_folders = data.get("deleted_folders") or []
        errors = data.get("errors") or []
        return (
            f"Удалено файлов: {len(deleted_files)}. "
            f"Удалено папок: {len(deleted_folders)}. Ошибок: {len(errors)}."
        )

    if tool_name == "edit_file":
        if data.get("error"):
            return f"Файл не изменён: {data['error']}"
        path = data.get("path", "файл")
        return f"Файл обновлён: {path}."

    if tool_name == "cancel_task":
        return "Задача отменена."

    if data.get("error"):
        return f"Ошибка: {data['error']}"

    return content_text or "Готово."

