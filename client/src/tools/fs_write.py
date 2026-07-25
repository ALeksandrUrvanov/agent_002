"""Инструменты записи: write_note, create_folder, edit_file."""

import os
from datetime import datetime

from ..security import AccessDeniedError

from .base import BaseTool, ToolArgs

_TEXT_EXTENSIONS = frozenset({".txt", ".md", ".csv", ".json", ".xml", ".html"})


class WriteNoteArgs(ToolArgs):
    path: str
    content: str


class CreateFolderArgs(ToolArgs):
    path: str


class EditFileArgs(ToolArgs):
    path: str
    old_text: str
    new_text: str


class WriteNoteTool(BaseTool):
    name = "write_note"
    args_model = WriteNoteArgs

    def execute(self, path: str, content: str) -> dict:
        v = self.ctx.validator
        resolved = v.validate_write_path(path)
        parent_dir = os.path.normpath(os.path.dirname(resolved) or "")
        if parent_dir and not os.path.isdir(parent_dir):
            try:
                v.mkdirs_under_allowed(parent_dir)
            except AccessDeniedError as e:
                return {"path": path, "error": str(e)}
            except OSError as e:
                return {"path": path, "error": f"Failed to create parent directory: {e!s}"}
        if os.path.exists(resolved):
            stem, ext = os.path.splitext(resolved)
            resolved = f"{stem}_{datetime.now().strftime('%Y%m%d_%H%M%S')}{ext}"
        with open(resolved, "w", encoding="utf-8") as f:
            f.write(content)
        return {"path": v.get_rooted_relative_path(resolved), "created": resolved}


class CreateFolderTool(BaseTool):
    name = "create_folder"
    args_model = CreateFolderArgs

    def execute(self, path: str) -> dict:
        v = self.ctx.validator
        resolved = v.validate_write_path(path)
        if os.path.exists(resolved):
            if os.path.isdir(resolved):
                return {"path": v.get_rooted_relative_path(resolved), "created": False, "exists": True}
            return {"path": path, "error": "Path exists and is not a directory"}
        try:
            os.makedirs(resolved, exist_ok=False)
        except OSError as e:
            return {"path": path, "error": f"Create folder failed: {e!s}"}
        return {"path": v.get_rooted_relative_path(resolved), "created": True}


class EditFileTool(BaseTool):
    name = "edit_file"
    args_model = EditFileArgs

    def execute(self, path: str, old_text: str, new_text: str) -> dict:
        v = self.ctx.validator
        resolved = v.resolve_file_path(path)
        if not os.path.isfile(resolved):
            return {"error": "Not a file", "path": path}
        if not v.validate_extension(resolved):
            return {"error": "Extension not allowed", "path": path}
        ext_lower = os.path.splitext(resolved)[1].lower()
        if ext_lower not in _TEXT_EXTENSIONS and ext_lower != ".json":
            return {"error": "Only text files supported", "path": path}

        with open(resolved, encoding="utf-8", errors="replace") as f:
            content = f.read()

        def _nl(s: str) -> str:
            return s.replace("\r\n", "\n").replace("\r", "\n")

        # Ищем old_text с учётом вариантов переносов строк
        candidates = [old_text, _nl(old_text)]
        if "\n" in old_text and "\r\n" not in old_text:
            candidates.append(old_text.replace("\n", "\r\n"))

        for candidate in candidates:
            if candidate in content:
                count = content.count(candidate)
                new_content = content.replace(candidate, new_text, 1)
                with open(resolved, "w", encoding="utf-8") as f:
                    f.write(new_content)
                return {"path": v.get_relative_path(resolved), "replacements": count, "backup": None}

        # Нормализованный поиск как fallback
        cn = _nl(content)
        for candidate in candidates:
            cc = _nl(candidate)
            if cc in cn:
                new_content = cn.replace(cc, _nl(new_text), 1)
                with open(resolved, "w", encoding="utf-8", newline="\n") as f:
                    f.write(new_content)
                return {"path": v.get_relative_path(resolved), "replacements": 1, "backup": None}

        return {"path": path, "replacements": 0, "error": "old_text not found", "backup": None}
