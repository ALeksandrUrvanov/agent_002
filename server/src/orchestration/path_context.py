"""Контекст подсказок путей: рабочая папка и known roots пользователя."""

from __future__ import annotations

import json
from typing import Any

# Инструменты, у которых path/root нужно дополнить подсказкой
_PATH_TOOLS = frozenset({
    "create_folder", "write_note", "list_folder",
    "read_file", "find_files", "find_folders", "search_in_files",
})
_MOVE_TOOLS = frozenset({
    "move_file", "move_files", "move_folder", "move_folders",
    "copy_file", "copy_files", "copy_folder", "copy_folders",
})
_SINGLE_PATH_TOOLS = frozenset({
    "delete_file", "delete_folder", "rename_path", "stat_path",
})
_SEARCH_TOOLS = frozenset({"find_files", "find_folders", "search_in_files"})


class PathHintContext:
    """Хранит рабочую корневую папку и known roots для каждого пользователя."""

    def __init__(self) -> None:
        self._working_root: dict[int, str] = {}
        self._known_roots: dict[int, set[str]] = {}

    def get_known_roots(self, tg_user_id: int) -> list[str]:
        """Список известных корневых папок пользователя (в порядке добавления)."""
        return sorted(self._known_roots.get(tg_user_id, set()))

    def clear(self, tg_user_id: int) -> None:
        """Сбросить контекст разговора. known_roots не сбрасываем — это статический факт ФС."""
        self._working_root.pop(tg_user_id, None)

    def apply_to_args(
        self,
        tg_user_id: int,
        tool_name: str,
        args: dict[str, Any],
        message_text: str = "",
    ) -> dict[str, Any]:
        """Дополнить относительные пути в args рабочей корневой папкой."""
        if not isinstance(args, dict):
            return args
        out = dict(args)
        explicit_root = self.preferred_root(tg_user_id, message_text) or None

        if tool_name in _SEARCH_TOOLS and self.should_search_all_roots(tg_user_id, message_text):
            out.pop("root", None)
            return out

        if tool_name in _PATH_TOOLS:
            if "path" in out:
                out["path"] = self._add_hint(tg_user_id, out["path"], hint_override=explicit_root)
            if "root" in out:
                out["root"] = self._normalize_root_arg(tg_user_id, out["root"], explicit_root)

        if tool_name in _MOVE_TOOLS:
            if "source" in out:
                out["source"] = self._add_hint(tg_user_id, out["source"], hint_override=explicit_root)
            if "sources" in out and isinstance(out["sources"], list):
                out["sources"] = [
                    self._add_hint(tg_user_id, value, hint_override=explicit_root) for value in out["sources"]
                ]

        if tool_name in _SINGLE_PATH_TOOLS and "path" in out:
            out["path"] = self._add_hint(tg_user_id, out["path"], hint_override=explicit_root)

        return out

    def update_from_args(self, tg_user_id: int, args: dict[str, Any]) -> None:
        """Запомнить рабочую корневую папку из аргументов последнего вызова.

        Обновляем только если путь многосегментный (содержит /) или первый сегмент
        является известным корневым именем. Голые имена файлов (без разделителя)
        не меняют рабочий корень — иначе имя файла становится псевдо-корнем.
        """
        known = self._known_roots.get(tg_user_id, set())
        for key in ("path", "root", "source"):
            value = args.get(key)
            if not isinstance(value, str) or not value.strip():
                continue
            normalized = value.strip().replace("\\", "/")
            root = _root_segment(normalized)
            if not root or root in (".", ".."):
                continue
            if "/" in normalized or root in known:
                self._working_root[tg_user_id] = root
                return

    def update_from_result(self, tg_user_id: int, tool_name: str, result: dict[str, Any]) -> None:
        """Запомнить корневые папки из ответа list_folder без path (корневой запрос)."""
        if tool_name != "list_folder" or not isinstance(result, dict):
            return
        content = result.get("content") or []
        if not (isinstance(content, list) and content and isinstance(content[0], dict)):
            return
        raw_text = content[0].get("text", "")
        if not isinstance(raw_text, str):
            return
        try:
            data = json.loads(raw_text)
        except (TypeError, ValueError, json.JSONDecodeError):
            return
        if not isinstance(data, dict) or str(data.get("path", "") or "").strip() != "(корневые папки)":
            return
        roots = self._known_roots.setdefault(tg_user_id, set())
        for item in data.get("items") or []:
            if isinstance(item, dict):
                name = str(item.get("name", "") or "").strip()
                if name:
                    roots.add(name)

    def preferred_root(self, tg_user_id: int, message_text: str) -> str:
        """Вернуть корневую папку, явно упомянутую в сообщении (если единственная)."""
        text = (message_text or "").strip()
        if not text:
            return ""
        roots = self._known_roots.get(tg_user_id, set())
        matched = [r for r in roots if r.casefold() in text.casefold()]
        return matched[0] if len(matched) == 1 else ""

    def should_search_all_roots(self, tg_user_id: int, message_text: str) -> bool:
        """True — искать по всем корням; False — пользователь указал конкретную папку."""
        text = (message_text or "").strip()
        if not text:
            return True
        text_norm = text.casefold()
        if any(r.casefold() in text_norm for r in self._known_roots.get(tg_user_id, set()) if r):
            return False
        return "/" not in text and "\\" not in text

    # ------------------------------------------------------------------

    def _normalize_root_arg(self, tg_user_id: int, value: Any, explicit_root: str | None) -> Any:
        """Нормализовать аргумент root для инструментов поиска.

        Если LLM передал одиночное имя папки (без разделителей), не совпадающее ни с одним
        known_root (например "Загрузки" вместо "Downloads") — заменяем на explicit_root.
        Это исправляет случай, когда модель переводит/транслитерирует имена корневых папок.
        """
        if not isinstance(value, str):
            return value
        path = value.strip()
        if not path or _is_absolute_path(path):
            return value
        normalized = path.replace("\\", "/")
        # Если путь многосегментный — обрабатываем через _add_hint как обычно
        if "/" in normalized:
            return self._add_hint(tg_user_id, value, hint_override=explicit_root)
        known = self._known_roots.get(tg_user_id, set())
        root_seg = _root_segment(normalized)
        # Имя совпадает с known_root — оставляем без изменений
        if root_seg in known:
            return value
        # Неизвестное одиночное имя: если есть explicit_root — используем его,
        # иначе убираем root чтобы искать по всем корням
        return explicit_root if explicit_root else None

    def _add_hint(self, tg_user_id: int, value: Any, *, hint_override: str | None = None) -> Any:
        if not isinstance(value, str):
            return value
        path = value.strip()
        if not path or _is_absolute_path(path):
            return value
        hint = (hint_override or "").strip() or self._working_root.get(tg_user_id, "").strip()
        if not hint:
            return value
        root = _root_segment(path)
        known = self._known_roots.get(tg_user_id, set())
        if root in known or root == hint:
            return value
        normalized = path.lstrip("/\\")
        if root in ("", ".", ".."):
            return f"{hint}/{normalized}"
        if "/" not in path.replace("\\", "/") and "\\" not in path:
            return f"{hint}/{path}"
        return f"{hint}/{normalized}"


# ------------------------------------------------------------------
# Утилиты (module-level, без состояния)
# ------------------------------------------------------------------

def _root_segment(path: str) -> str:
    """Первый сегмент пути (имя корневой папки)."""
    p = (path or "").strip().replace("\\", "/").strip("/")
    return p.split("/", 1)[0] if p else ""


def _is_absolute_path(path: str) -> bool:
    p = (path or "").strip()
    if not p:
        return False
    if p.startswith("/") or p.startswith("\\\\"):
        return True
    return len(p) > 2 and p[1] == ":" and p[2] in ("\\", "/")
