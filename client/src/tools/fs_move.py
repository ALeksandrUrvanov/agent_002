"""Инструменты перемещения, копирования, переименования: move_*, copy_*, rename_path."""

import os
import shutil

from .base import BaseTool, ToolArgs
from ..security import AccessDeniedError


class MoveFileArgs(ToolArgs):
    source: str
    destination: str


class MoveFilesArgs(ToolArgs):
    sources: list[str]
    destination: str


class MoveFolderArgs(ToolArgs):
    source: str
    destination: str


class MoveFoldersArgs(ToolArgs):
    sources: list[str]
    destination: str


class CopyFileArgs(ToolArgs):
    source: str
    destination: str


class CopyFilesArgs(ToolArgs):
    sources: list[str]
    destination: str


class CopyFolderArgs(ToolArgs):
    source: str
    destination: str


class CopyFoldersArgs(ToolArgs):
    sources: list[str]
    destination: str


class RenamePathArgs(ToolArgs):
    path: str
    new_name: str


def _resolve_dest(validator, src_abs: str, dest_input: str) -> tuple[str, dict | None]:
    """Разрешить путь назначения: если существующая папка — переместить внутрь, иначе как явный путь."""
    dest_name = os.path.basename(os.path.normpath(src_abs))
    dest = ""
    try:
        dest_as_dir = validator.validate_read_path(dest_input)
        if os.path.isdir(dest_as_dir):
            dest = validator.validate_write_path(os.path.join(dest_input, dest_name))
    except AccessDeniedError:
        pass
    if not dest:
        if dest_input.endswith("/") or dest_input.endswith(os.sep):
            dest = validator.validate_write_path(os.path.join(dest_input, dest_name))
        else:
            dest = validator.validate_write_path(dest_input)
    return dest, None


def _ensure_dest_parent(validator, dest: str, source: str, destination: str) -> dict | None:
    """Создать родительский каталог назначения, если его нет."""
    parent = os.path.dirname(dest) or "."
    if os.path.isdir(parent):
        return None
    try:
        validator.mkdirs_under_allowed(parent)
    except AccessDeniedError as e:
        return {"error": str(e), "source": source, "destination": destination}
    return None


def _find_file_src(validator, source: str) -> tuple[str | None, dict | None]:
    """Найти файл-источник.

    Порядок: resolve_file_path (same-dir + glob .*) → find_files_by_basename (глобальный поиск).
    """
    try:
        src = validator.resolve_file_path(source)
    except AccessDeniedError as e:
        return None, {"error": str(e), "source": source}
    if os.path.isfile(src):
        return src, None
    if os.path.exists(src):
        return None, {"error": "Source is not a file", "source": source}
    matches = validator.find_files_by_basename(os.path.basename(os.path.normpath(source.strip())))
    if len(matches) == 1:
        return matches[0], None
    if len(matches) > 1:
        return None, {
            "error": "Several files with this name; specify the folder in the path",
            "source": source,
            "candidates": [validator.get_relative_path(p) for p in matches[:25]],
        }
    return None, {"error": "Source file not found", "source": source}


def _find_folder_src(validator, source: str) -> tuple[str | None, dict | None]:
    """Найти папку-источник по точному пути."""
    try:
        src = validator.validate_read_path(source)
    except AccessDeniedError as e:
        return None, {"error": str(e), "source": source}
    if not os.path.exists(src):
        return None, {"error": "Source folder not found", "source": source}
    if not os.path.isdir(src):
        return None, {"error": "Source is not a directory", "source": source}
    if any(os.path.normpath(src) == os.path.normpath(r) for r in validator.allowed_roots):
        return None, {"error": "Moving allowed root folders is forbidden", "source": source}
    return src, None


def _move_file_impl(validator, source: str, destination: str) -> dict:
    src, err = _find_file_src(validator, source)
    if err:
        return err
    if not destination.strip():
        return {"error": "Empty destination", "source": source}
    dest, _ = _resolve_dest(validator, src, destination)
    if e := _ensure_dest_parent(validator, dest, source, destination):
        return e
    try:
        shutil.move(src, dest)
    except OSError as e:
        return {"error": f"Move failed: {e!s}", "source": source, "destination": destination}
    return {"source": validator.get_rooted_relative_path(src), "destination": validator.get_rooted_relative_path(dest)}


def _move_folder_impl(validator, source: str, destination: str) -> dict:
    src, err = _find_folder_src(validator, source)
    if err:
        return err
    if not destination.strip():
        return {"error": "Empty destination", "source": source}
    dest, _ = _resolve_dest(validator, src, destination)
    if e := _ensure_dest_parent(validator, dest, source, destination):
        return e
    try:
        shutil.move(src, dest)
    except OSError as e:
        return {"error": f"Move failed: {e!s}", "source": source, "destination": destination}
    return {"source": validator.get_rooted_relative_path(src), "destination": validator.get_rooted_relative_path(dest)}


def _copy_file_impl(validator, source: str, destination: str) -> dict:
    src, err = _find_file_src(validator, source)
    if err:
        return err
    if not destination.strip():
        return {"error": "Empty destination", "source": source}
    dest, _ = _resolve_dest(validator, src, destination)
    if e := _ensure_dest_parent(validator, dest, source, destination):
        return e
    if os.path.exists(dest):
        return {"error": "Destination already exists", "source": source, "destination": destination}
    try:
        shutil.copy2(src, dest)
    except OSError as e:
        return {"error": f"Copy failed: {e!s}", "source": source, "destination": destination}
    return {"source": validator.get_rooted_relative_path(src), "destination": validator.get_rooted_relative_path(dest), "copied": True}


def _copy_folder_impl(validator, source: str, destination: str) -> dict:
    src, err = _find_folder_src(validator, source)
    if err:
        if isinstance(err, dict) and err.get("error") == "Moving allowed root folders is forbidden":
            err = {"error": "Copying allowed root folders is forbidden", "source": source}
        return err
    if not destination.strip():
        return {"error": "Empty destination", "source": source}
    if any(os.path.normpath(src) == os.path.normpath(r) for r in validator.allowed_roots):
        return {"error": "Copying allowed root folders is forbidden", "source": source}
    dest, _ = _resolve_dest(validator, src, destination)
    if e := _ensure_dest_parent(validator, dest, source, destination):
        return e
    if os.path.exists(dest):
        return {"error": "Destination already exists", "source": source, "destination": destination}
    try:
        shutil.copytree(src, dest)
    except OSError as e:
        return {"error": f"Copy failed: {e!s}", "source": source, "destination": destination}
    return {"source": validator.get_rooted_relative_path(src), "destination": validator.get_rooted_relative_path(dest), "copied": True}


class MoveFileTool(BaseTool):
    name = "move_file"
    args_model = MoveFileArgs

    def execute(self, source: str, destination: str) -> dict:
        return _move_file_impl(self.ctx.validator, source, destination)


class MoveFilesTool(BaseTool):
    name = "move_files"
    args_model = MoveFilesArgs

    def execute(self, sources: list[str], destination: str) -> dict:
        if len(sources) > 50:
            return {"error": "Max 50 files per request", "moved": [], "errors": []}
        moved: list[dict] = []
        errors: list[dict] = []
        v = self.ctx.validator
        for source in sources:
            try:
                result = _move_file_impl(v, source, destination)
                (errors if "error" in result else moved).append(result)
            except AccessDeniedError as e:
                errors.append({"source": source, "error": str(e)})
        return {"moved": moved, "errors": errors, "destination": destination}


class MoveFolderTool(BaseTool):
    name = "move_folder"
    args_model = MoveFolderArgs

    def execute(self, source: str, destination: str) -> dict:
        return _move_folder_impl(self.ctx.validator, source, destination)


class MoveFoldersTool(BaseTool):
    name = "move_folders"
    args_model = MoveFoldersArgs

    def execute(self, sources: list[str], destination: str) -> dict:
        if len(sources) > 20:
            return {"error": "Max 20 folders per request", "moved": [], "errors": []}
        moved: list[dict] = []
        errors: list[dict] = []
        v = self.ctx.validator
        for source in sources:
            try:
                result = _move_folder_impl(v, source, destination)
                (errors if "error" in result else moved).append(result)
            except AccessDeniedError as e:
                errors.append({"source": source, "error": str(e)})
        return {"moved": moved, "errors": errors, "destination": destination}


class CopyFileTool(BaseTool):
    name = "copy_file"
    args_model = CopyFileArgs

    def execute(self, source: str, destination: str) -> dict:
        return _copy_file_impl(self.ctx.validator, source, destination)


class CopyFilesTool(BaseTool):
    name = "copy_files"
    args_model = CopyFilesArgs

    def execute(self, sources: list[str], destination: str) -> dict:
        if len(sources) > 50:
            return {"error": "Max 50 files per request", "copied": [], "errors": []}
        copied: list[dict] = []
        errors: list[dict] = []
        v = self.ctx.validator
        for source in sources:
            try:
                result = _copy_file_impl(v, source, destination)
                (errors if "error" in result else copied).append(result)
            except AccessDeniedError as e:
                errors.append({"source": source, "error": str(e)})
        return {"copied": copied, "errors": errors, "destination": destination}


class CopyFolderTool(BaseTool):
    name = "copy_folder"
    args_model = CopyFolderArgs

    def execute(self, source: str, destination: str) -> dict:
        return _copy_folder_impl(self.ctx.validator, source, destination)


class CopyFoldersTool(BaseTool):
    name = "copy_folders"
    args_model = CopyFoldersArgs

    def execute(self, sources: list[str], destination: str) -> dict:
        if len(sources) > 20:
            return {"error": "Max 20 folders per request", "copied": [], "errors": []}
        copied: list[dict] = []
        errors: list[dict] = []
        v = self.ctx.validator
        for source in sources:
            try:
                result = _copy_folder_impl(v, source, destination)
                (errors if "error" in result else copied).append(result)
            except AccessDeniedError as e:
                errors.append({"source": source, "error": str(e)})
        return {"copied": copied, "errors": errors, "destination": destination}


class RenamePathTool(BaseTool):
    name = "rename_path"
    args_model = RenamePathArgs

    def execute(self, path: str, new_name: str) -> dict:
        v = self.ctx.validator
        src = v.resolve_file_path(path)
        if not os.path.exists(src):
            return {"error": "Path not found", "path": path}
        if any(os.path.normpath(src) == os.path.normpath(r) for r in v.allowed_roots):
            return {"error": "Renaming allowed root folders is forbidden", "path": path}
        name = (new_name or "").strip()
        if not name:
            return {"error": "Empty new_name", "path": path}
        if os.sep in name or "/" in name or "\\" in name:
            return {"error": "new_name must be a file/folder name without path separators", "path": path}
        dest = v.validate_write_path(os.path.join(os.path.dirname(src), name))
        if os.path.exists(dest):
            return {"error": "Destination already exists", "path": path, "new_name": new_name}
        try:
            os.rename(src, dest)
        except OSError as e:
            return {"error": f"Rename failed: {e!s}", "path": path, "new_name": new_name}
        return {
            "old_path": v.get_relative_path(src),
            "new_path": v.get_relative_path(dest),
            "type": "dir" if os.path.isdir(dest) else "file",
            "renamed": True,
        }
