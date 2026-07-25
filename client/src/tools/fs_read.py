"""Инструменты чтения ФС: list_folder, find_files/folders, search_in_files, read_file, stat_path, get_file_info."""

import glob
import logging
import os
import re
import stat
from datetime import datetime
from fnmatch import fnmatch
from typing import Any

from .base import BaseTool, ToolArgs, ToolContext, dir_stats
from ..security import AccessDeniedError

logger = logging.getLogger(__name__)

_TEXT_EXTENSIONS = frozenset({".txt", ".md", ".csv", ".json", ".xml", ".html"})
_HIDDEN_BASENAMES = frozenset({"desktop.ini", "thumbs.db"})
_FILE_CATEGORY_PATTERNS: dict[str, tuple[str, ...]] = {
    "text": ("*.txt", "*.md", "*.rtf"),
    "image": ("*.jpg", "*.jpeg", "*.png", "*.webp", "*.gif", "*.bmp"),
    "document": ("*.pdf", "*.doc", "*.docx", "*.odt"),
    "spreadsheet": ("*.xls", "*.xlsx", "*.csv", "*.ods"),
    "presentation": ("*.ppt", "*.pptx", "*.odp"),
    "archive": ("*.zip", "*.rar", "*.7z", "*.tar", "*.gz"),
    "audio": ("*.mp3", "*.wav", "*.flac", "*.ogg", "*.m4a"),
    "video": ("*.mp4", "*.avi", "*.mov", "*.mkv", "*.webm"),
}
_FILE_CATEGORY_ALIASES: dict[str, str] = {
    "txt": "text",
    ".txt": "text",
    "text": "text",
    "text file": "text",
    "text files": "text",
    "текст": "text",
    "текстовый": "text",
    "текстовые": "text",
    "текстовых": "text",
    "текстовый файл": "text",
    "текстовые файлы": "text",
    "image": "image",
    "images": "image",
    "photo": "image",
    "photos": "image",
    "picture": "image",
    "pictures": "image",
    "jpg": "image",
    ".jpg": "image",
    "jpeg": "image",
    ".jpeg": "image",
    "png": "image",
    ".png": "image",
    "webp": "image",
    ".webp": "image",
    "gif": "image",
    ".gif": "image",
    "изображение": "image",
    "изображения": "image",
    "картинка": "image",
    "картинки": "image",
    "фото": "image",
    "фотографии": "image",
    "document": "document",
    "documents": "document",
    "doc": "document",
    "docx": "document",
    ".doc": "document",
    ".docx": "document",
    "pdf": "document",
    ".pdf": "document",
    "документ": "document",
    "документы": "document",
    "доков": "document",
    "table": "spreadsheet",
    "tables": "spreadsheet",
    "spreadsheet": "spreadsheet",
    "spreadsheets": "spreadsheet",
    "xls": "spreadsheet",
    ".xls": "spreadsheet",
    "xlsx": "spreadsheet",
    ".xlsx": "spreadsheet",
    "csv": "spreadsheet",
    ".csv": "spreadsheet",
    "таблица": "spreadsheet",
    "таблицы": "spreadsheet",
    "табличные": "spreadsheet",
    "presentation": "presentation",
    "presentations": "presentation",
    "ppt": "presentation",
    ".ppt": "presentation",
    "pptx": "presentation",
    ".pptx": "presentation",
    "презентация": "presentation",
    "презентации": "presentation",
    "archive": "archive",
    "archives": "archive",
    "zip": "archive",
    ".zip": "archive",
    "rar": "archive",
    ".rar": "archive",
    "7z": "archive",
    ".7z": "archive",
    "архив": "archive",
    "архивы": "archive",
    "audio": "audio",
    "music": "audio",
    "song": "audio",
    "songs": "audio",
    "mp3": "audio",
    ".mp3": "audio",
    "звук": "audio",
    "аудио": "audio",
    "музыка": "audio",
    "video": "video",
    "videos": "video",
    "movie": "video",
    "movies": "video",
    "mp4": "video",
    ".mp4": "video",
    "видео": "video",
    "ролик": "video",
    "ролики": "video",
}


def _resolve_roots(validator, root: str | None) -> list[str]:
    """Вернуть список валидных корневых папок для поиска."""
    roots_input = [root] if root and root.strip() else validator.allowed_roots
    result = []
    for r in roots_input:
        try:
            resolved = validator.validate_read_path(r)
        except AccessDeniedError:
            continue
        if os.path.isdir(resolved):
            result.append(resolved)
    return result


def _should_skip_fs_entry(name: str, path: str) -> bool:
    """Скрытые/служебные объекты не показываем в обычных списках и поиске."""
    name_norm = (name or "").strip()
    if not name_norm:
        return True
    if name_norm.startswith(".") or name_norm.casefold() in _HIDDEN_BASENAMES:
        return True
    try:
        st = os.stat(path, follow_symlinks=False)
    except OSError:
        return False
    file_attrs = getattr(st, "st_file_attributes", 0)
    hidden_mask = getattr(stat, "FILE_ATTRIBUTE_HIDDEN", 0) | getattr(stat, "FILE_ATTRIBUTE_SYSTEM", 0)
    return bool(file_attrs & hidden_mask) if hidden_mask else False


def _normalize_find_file_patterns(pattern: str, ext: str | None) -> tuple[list[str], set[str] | None]:
    """Привести пользовательский запрос к glob-шаблонам и фильтру расширений."""
    ext_norm = (ext or "").strip().lower()
    if ext_norm and not ext_norm.startswith("."):
        ext_norm = f".{ext_norm}"

    p = (pattern or "").strip()
    p_casefold = p.casefold()
    ext_alias_group = _FILE_CATEGORY_ALIASES.get(ext_norm) if ext_norm else None

    if not p and ext_alias_group:
        patterns = list(_FILE_CATEGORY_PATTERNS[ext_alias_group])
        return patterns, {os.path.splitext(item)[1].lower() for item in patterns}

    if not p and ext_norm:
        return [f"*{ext_norm}"], {ext_norm}

    alias_group = _FILE_CATEGORY_ALIASES.get(p_casefold)
    if alias_group:
        patterns = list(_FILE_CATEGORY_PATTERNS[alias_group])
        return patterns, {os.path.splitext(item)[1].lower() for item in patterns}

    if p and not any(c in p for c in ("*", "?", "[", "]")):
        if "." not in p:
            # Bare token after alias detection is most likely a filename, not an extension.
            # Search both exact basename and basename with any extension.
            patterns = [p, f"{p}.*", f"*{p}*"]
            deduped: list[str] = []
            seen_patterns: set[str] = set()
            for item in patterns:
                if item not in seen_patterns:
                    seen_patterns.add(item)
                    deduped.append(item)
            allowed_exts = {ext_norm} if ext_norm else None
            return deduped, allowed_exts
        elif p.startswith("."):
            p = f"*{p}"
        else:
            p = f"*{p}*"

    pattern_norm = p or pattern or "*"
    allowed_exts = {ext_norm} if ext_norm else None
    return [pattern_norm], allowed_exts


class ListFolderArgs(ToolArgs):
    path: str = ""
    depth: int = 1


class FindFilesArgs(ToolArgs):
    pattern: str
    root: str | None = None
    ext: str | None = None


class FindFoldersArgs(ToolArgs):
    pattern: str
    root: str | None = None


class SearchInFilesArgs(ToolArgs):
    query: str
    root: str | None = None
    ext: str | None = None
    max_results: int = 20


class ReadFileArgs(ToolArgs):
    path: str


class StatPathArgs(ToolArgs):
    path: str


class GetFileInfoArgs(ToolArgs):
    path: str


class ListFolderTool(BaseTool):
    name = "list_folder"
    args_model = ListFolderArgs

    def execute(self, path: str = "", depth: int = 1) -> dict:
        v = self.ctx.validator
        normalized = (path or "").strip()
        self._log("path=%r depth=%s", path, depth)

        if normalized in ("", "/", "\\"):
            items = []
            for root in v.allowed_roots:
                if not os.path.isdir(root):
                    continue
                name = os.path.basename(root.rstrip(os.sep)) or root
                item_count, total_size = dir_stats(root)
                items.append({"name": name, "type": "dir", "items_count": item_count, "total_size": total_size})
            return {"path": "(корневые папки)", "items": items, "total_items": len(items), "showing": len(items)}

        resolved = v.resolve_path_for_list_folder(path)
        self._log("resolved=%r is_dir=%s", resolved, os.path.isdir(os.path.realpath(resolved)))
        if not os.path.isdir(os.path.realpath(resolved)):
            return {"path": path, "items": [], "total_items": 0, "showing": 0, "error": "Not a directory"}

        depth = max(1, min(depth, self.ctx.max_tree_depth))
        items, total = self._list_dir_inner(resolved, depth, 0)
        return {"path": v.get_relative_path(resolved), "items": items, "total_items": total, "showing": len(items)}

    def _list_dir_inner(self, dir_path: str, max_depth: int, current_depth: int) -> tuple[list, int]:
        items: list[dict[str, Any]] = []
        total_count = 0
        try:
            entries = sorted(os.scandir(dir_path), key=lambda e: (e.is_file(), e.name.lower()))
        except OSError:
            return [], 0

        for entry in entries:
            if _should_skip_fs_entry(entry.name, entry.path):
                continue
            if len(items) >= self.ctx.max_items_per_ls:
                total_count += 1
                continue
            total_count += 1
            try:
                if entry.is_dir(follow_symlinks=True):
                    item_count, total_size = dir_stats(entry.path)
                    item: dict[str, Any] = {
                        "name": entry.name,
                        "type": "dir",
                        "items_count": item_count,
                        "total_size": total_size,
                    }
                    if current_depth + 1 < max_depth:
                        sub_items, sub_total = self._list_dir_inner(entry.path, max_depth, current_depth + 1)
                        item["items"] = sub_items
                        item["items_count"] = sub_total
                    items.append(item)
                else:
                    st = entry.stat()
                    items.append({
                        "name": entry.name,
                        "type": "file",
                        "size": st.st_size,
                        "modified": datetime.fromtimestamp(st.st_mtime).isoformat(),
                        "extension": os.path.splitext(entry.name)[1],
                    })
            except OSError:
                continue
        return items, total_count


class FindFilesTool(BaseTool):
    name = "find_files"
    args_model = FindFilesArgs

    def execute(self, pattern: str, root: str | None = None, ext: str | None = None) -> dict:
        v = self.ctx.validator
        roots = _resolve_roots(v, root)
        found: list[dict] = []
        seen: set[str] = set()
        limit = 100
        patterns, allowed_exts = _normalize_find_file_patterns(pattern, ext)

        for base in roots:
            if len(found) >= limit:
                break
            for pattern_item in patterns:
                if len(found) >= limit:
                    break
                try:
                    matches = list(glob.iglob(os.path.join(base, "**", pattern_item), recursive=True))
                except OSError as e:
                    logger.warning("find_files: glob failed for root %r: %s", base, e)
                    continue
                for fp in matches:
                    if len(found) >= limit:
                        break
                    if not os.path.isfile(fp):
                        continue
                    if _should_skip_fs_entry(os.path.basename(fp), fp):
                        continue
                    try:
                        v.validate_read_path(fp)
                    except AccessDeniedError:
                        continue
                    if allowed_exts and os.path.splitext(fp)[1].lower() not in allowed_exts:
                        continue
                    resolved = os.path.realpath(os.path.abspath(fp))
                    if resolved in seen:
                        continue
                    try:
                        st = os.stat(fp)
                    except OSError:
                        continue
                    seen.add(resolved)
                    found.append({
                        "path": v.get_relative_path(fp),
                        "rooted_path": v.get_rooted_relative_path(fp),
                        "root": v.get_root_name(fp),
                        "size": st.st_size,
                        "modified": datetime.fromtimestamp(st.st_mtime).isoformat(),
                    })
        return {"found": found, "count": len(found)}


class FindFoldersTool(BaseTool):
    name = "find_folders"
    args_model = FindFoldersArgs

    def execute(self, pattern: str, root: str | None = None) -> dict:
        v = self.ctx.validator
        roots = _resolve_roots(v, root)
        found: list[dict] = []
        limit = 100
        pattern_norm = (pattern or "*").strip() or "*"

        for base in roots:
            if len(found) >= limit:
                break
            for dirpath, dirnames, _ in os.walk(base):
                if len(found) >= limit:
                    break
                visible_dirnames = [
                    dirname for dirname in dirnames
                    if not _should_skip_fs_entry(dirname, os.path.join(dirpath, dirname))
                ]
                dirnames[:] = visible_dirnames
                for dirname in visible_dirnames:
                    if len(found) >= limit:
                        break
                    if not fnmatch(dirname, pattern_norm):
                        continue
                    fp = os.path.join(dirpath, dirname)
                    try:
                        v.validate_read_path(fp)
                    except AccessDeniedError:
                        continue
                    item_count, total_size = dir_stats(fp)
                    found.append({
                        "path": v.get_relative_path(fp),
                        "rooted_path": v.get_rooted_relative_path(fp),
                        "root": v.get_root_name(fp),
                        "items_count": item_count,
                        "total_size": total_size,
                        "modified": datetime.fromtimestamp(os.path.getmtime(fp)).isoformat(),
                    })
        return {"found": found, "count": len(found)}


class SearchInFilesTool(BaseTool):
    name = "search_in_files"
    args_model = SearchInFilesArgs

    def execute(self, query: str, root: str | None = None, ext: str | None = None, max_results: int = 20) -> dict:
        v = self.ctx.validator
        roots = _resolve_roots(v, root)
        pattern = re.escape(query) if not re.search(r"[*.?+{\[]", query) else query
        try:
            regex = re.compile(pattern, re.IGNORECASE)
        except re.error:
            regex = re.compile(re.escape(query), re.IGNORECASE)

        results: list[dict] = []
        for base in roots:
            if len(results) >= max_results:
                break
            for dirpath, dirnames, filenames in os.walk(base):
                if len(results) >= max_results:
                    break
                dirnames[:] = [
                    dirname for dirname in dirnames
                    if not _should_skip_fs_entry(dirname, os.path.join(dirpath, dirname))
                ]
                for fn in filenames:
                    if len(results) >= max_results:
                        break
                    fp = os.path.join(dirpath, fn)
                    if _should_skip_fs_entry(fn, fp):
                        continue
                    ext_lower = os.path.splitext(fn)[1].lower()
                    if ext_lower not in _TEXT_EXTENSIONS and (not ext or ext_lower != ext.lower()):
                        continue
                    try:
                        v.validate_read_path(fp)
                    except AccessDeniedError:
                        continue
                    try:
                        with open(fp, encoding="utf-8", errors="replace") as f:
                            lines = f.readlines()
                    except OSError:
                        continue
                    for i, line in enumerate(lines):
                        if regex.search(line):
                            context = "".join(lines[max(0, i - 2):min(len(lines), i + 3)])
                            results.append({
                                "file": v.get_relative_path(fp),
                                "line": i + 1,
                                "match": line.strip(),
                                "context": context,
                            })
                            if len(results) >= max_results:
                                break
        return {"matches": results, "count": len(results)}


class ReadFileTool(BaseTool):
    name = "read_file"
    args_model = ReadFileArgs

    def execute(self, path: str) -> dict:
        v = self.ctx.validator
        self._log("path=%r", path)
        resolved = v.resolve_file_path(path)
        self._log("resolved=%r exists=%s is_file=%s", resolved, os.path.exists(resolved), os.path.isfile(resolved))

        if not os.path.exists(resolved):
            return {"path": path, "error": "File not found", "text": ""}
        if not os.path.isfile(resolved):
            return {"path": path, "error": "Not a file", "text": ""}
        if not v.validate_extension(resolved):
            return {"path": path, "error": "Extension not allowed", "text": ""}
        if not v.validate_file_size(resolved):
            return {"path": path, "error": f"File too large (max {v.max_file_size_mb} MB)", "text": ""}

        out = self.ctx.extractor.extract(resolved)
        out["path"] = v.get_relative_path(resolved)
        return out


class StatPathTool(BaseTool):
    name = "stat_path"
    args_model = StatPathArgs

    def execute(self, path: str) -> dict:
        v = self.ctx.validator
        resolved = v.resolve_file_path(path)
        exists = os.path.exists(resolved)
        result: dict = {
            "path": v.get_relative_path(resolved),
            "rooted_path": v.get_rooted_relative_path(resolved),
            "root": v.get_root_name(resolved),
            "exists": exists,
        }
        if not exists:
            result["type"] = "missing"
            return result

        st = os.stat(resolved)
        result["created"] = datetime.fromtimestamp(st.st_ctime).isoformat()
        result["modified"] = datetime.fromtimestamp(st.st_mtime).isoformat()

        if os.path.isdir(resolved):
            items_count, total_size = dir_stats(resolved)
            result.update({"type": "dir", "items_count": items_count, "total_size": total_size})
            return result

        result.update({"type": "file", "size": st.st_size, "extension": os.path.splitext(resolved)[1].lower()})
        return result


class GetFileInfoTool(BaseTool):
    name = "get_file_info"
    args_model = GetFileInfoArgs

    def execute(self, path: str) -> dict:
        v = self.ctx.validator
        resolved = v.validate_read_path(path)
        if not os.path.isfile(resolved):
            return {"error": "Not a file", "path": path}

        st = os.stat(resolved)
        ext = os.path.splitext(resolved)[1].lower()
        info: dict = {
            "path": v.get_relative_path(resolved),
            "name": os.path.basename(resolved),
            "size": st.st_size,
            "created": datetime.fromtimestamp(st.st_ctime).isoformat(),
            "modified": datetime.fromtimestamp(st.st_mtime).isoformat(),
            "extension": ext,
        }
        if ext == ".xlsx":
            try:
                import openpyxl
                wb = openpyxl.load_workbook(resolved, read_only=True)
                info["sheets"] = len(wb.sheetnames)
                wb.close()
            except (OSError, ImportError):
                info["sheets"] = None
        elif ext == ".pdf":
            try:
                import pdfplumber
                with pdfplumber.open(resolved) as pdf:
                    info["pages"] = len(pdf.pages)
            except (OSError, ImportError):
                info["pages"] = None
        return info
