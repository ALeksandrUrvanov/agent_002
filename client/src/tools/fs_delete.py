"""Инструменты удаления: delete_file, delete_files, delete_folder, delete_folders."""

import os
import shutil
from typing import Any

from .base import BaseTool, ToolArgs, dir_stats
from ..security import AccessDeniedError


class DeleteFileArgs(ToolArgs):
    path: str


class DeleteFilesArgs(ToolArgs):
    paths: list[str]


class DeleteFolderArgs(ToolArgs):
    path: str


class DeleteFoldersArgs(ToolArgs):
    paths: list[str]


class DeleteFileTool(BaseTool):
    name = "delete_file"
    args_model = DeleteFileArgs

    def execute(self, path: str) -> dict:
        v = self.ctx.validator
        resolved = v.resolve_file_path(path)
        if not os.path.isfile(resolved):
            return {"error": "Not a file", "path": path}
        size = os.path.getsize(resolved)
        os.remove(resolved)
        return {"path": v.get_rooted_relative_path(resolved), "size": size, "deleted": True}


class DeleteFilesTool(BaseTool):
    name = "delete_files"
    args_model = DeleteFilesArgs

    def execute(self, paths: list[str]) -> dict:
        if len(paths) > 50:
            return {"error": "Max 50 files per request", "deleted": [], "errors": []}
        deleted: list[dict[str, Any]] = []
        errors: list[dict[str, Any]] = []
        delete_one = DeleteFileTool(self.ctx)
        for p in paths:
            try:
                r = delete_one.execute(p)
                (errors if "error" in r else deleted).append(r)
            except AccessDeniedError as e:
                errors.append({"path": p, "error": str(e)})
        return {"deleted": deleted, "errors": errors}


class DeleteFolderTool(BaseTool):
    name = "delete_folder"
    args_model = DeleteFolderArgs

    def execute(self, path: str) -> dict:
        v = self.ctx.validator
        resolved = v.validate_read_path(path)
        if not os.path.exists(resolved):
            return {"error": "Folder not found", "path": path}
        if not os.path.isdir(resolved):
            return {"error": "Not a directory", "path": path}
        if any(os.path.normpath(resolved) == os.path.normpath(r) for r in v.allowed_roots):
            return {"error": "Deleting allowed root folders is forbidden", "path": path}
        try:
            items_count, total_size = dir_stats(resolved)
            shutil.rmtree(resolved)
        except OSError as e:
            return {"error": f"Delete folder failed: {e!s}", "path": path}
        return {
            "path": v.get_rooted_relative_path(resolved),
            "deleted": True,
            "items_count": items_count,
            "total_size": total_size,
        }


class DeleteFoldersTool(BaseTool):
    name = "delete_folders"
    args_model = DeleteFoldersArgs

    def execute(self, paths: list[str]) -> dict:
        if len(paths) > 20:
            return {"error": "Max 20 folders per request", "deleted": [], "errors": []}
        deleted: list[dict[str, Any]] = []
        errors: list[dict[str, Any]] = []
        delete_one = DeleteFolderTool(self.ctx)
        for p in paths:
            try:
                r = delete_one.execute(p)
                (errors if "error" in r else deleted).append(r)
            except AccessDeniedError as e:
                errors.append({"path": p, "error": str(e)})
        return {"deleted": deleted, "errors": errors}
