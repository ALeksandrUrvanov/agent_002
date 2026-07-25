"""Описания инструментов удаления для LLM."""

from pydantic import Field

from .base import ServerTool, ToolArgs


class DeleteFileArgs(ToolArgs):
    path: str = Field(..., description="Путь к файлу.")


class DeleteFilesArgs(ToolArgs):
    paths: list[str] = Field(..., description="Список путей к файлам.")


class DeleteFolderArgs(ToolArgs):
    path: str = Field(..., description="Путь к папке.")


class DeleteFoldersArgs(ToolArgs):
    paths: list[str] = Field(..., description="Список путей к папкам.")


class DeletePathsArgs(ToolArgs):
    paths: list[str] = Field(..., description="Список путей к объектам (файлам и/или папкам).")


class DeleteFileTool(ServerTool):
    name = "delete_file"
    description = "Удалить один файл. Требует подтверждения пользователя."
    args_model = DeleteFileArgs
    requires_confirmation = True


class DeleteFilesTool(ServerTool):
    name = "delete_files"
    description = "Пакетное удаление файлов (до 50). Требует подтверждения пользователя."
    args_model = DeleteFilesArgs
    requires_confirmation = True


class DeleteFolderTool(ServerTool):
    name = "delete_folder"
    description = "Удалить папку вместе со всем содержимым (рекурсивно). Удаление корневых разрешённых папок запрещено. Требует подтверждения пользователя."
    args_model = DeleteFolderArgs
    requires_confirmation = True


class DeleteFoldersTool(ServerTool):
    name = "delete_folders"
    description = "Пакетное удаление папок (до 20) вместе с содержимым. Удаление корневых разрешённых папок запрещено. Требует подтверждения пользователя."
    args_model = DeleteFoldersArgs
    requires_confirmation = True


class DeletePathsTool(ServerTool):
    name = "delete_paths"
    description = "Пакетное удаление смешанного списка объектов (файлы и папки). Для папок удаление рекурсивное. Требует подтверждения пользователя."
    args_model = DeletePathsArgs
    requires_confirmation = True
    execution_target = "composite"
