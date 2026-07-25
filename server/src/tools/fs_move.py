"""Описания инструментов перемещения, копирования и переименования для LLM."""

from pydantic import Field

from .base import ServerTool, ToolArgs


class MoveFileArgs(ToolArgs):
    source: str = Field(..., description="Текущий путь к файлу.")
    destination: str = Field(..., description="Новый путь (папка или полный путь с именем).")


class MoveFilesArgs(ToolArgs):
    sources: list[str] = Field(..., description="Список текущих путей к файлам.")
    destination: str = Field(..., description="Папка назначения или полный путь для каждого файла внутри одной общей папки.")


class MoveFolderArgs(ToolArgs):
    source: str = Field(..., description="Текущий путь к папке.")
    destination: str = Field(..., description="Новый путь (папка или полный путь с именем).")


class MoveFoldersArgs(ToolArgs):
    sources: list[str] = Field(..., description="Список текущих путей к папкам.")
    destination: str = Field(..., description="Папка назначения, внутрь которой нужно переместить все указанные папки.")


class CopyFileArgs(ToolArgs):
    source: str = Field(..., description="Текущий путь к файлу.")
    destination: str = Field(..., description="Путь назначения (папка или полный путь с именем).")


class CopyFilesArgs(ToolArgs):
    sources: list[str] = Field(..., description="Список текущих путей к файлам.")
    destination: str = Field(..., description="Папка назначения, внутрь которой нужно скопировать все указанные файлы.")


class CopyFolderArgs(ToolArgs):
    source: str = Field(..., description="Текущий путь к папке.")
    destination: str = Field(..., description="Путь назначения (папка или полный путь с именем).")


class CopyFoldersArgs(ToolArgs):
    sources: list[str] = Field(..., description="Список текущих путей к папкам.")
    destination: str = Field(..., description="Папка назначения, внутрь которой нужно скопировать все указанные папки.")


class RenamePathArgs(ToolArgs):
    path: str = Field(..., description="Текущий путь к файлу или папке.")
    new_name: str = Field(..., description="Новое имя (только имя, без пути).")


class MoveFileTool(ServerTool):
    name = "move_file"
    description = "Переместить файл внутри разрешённых папок. Без подтверждения."
    args_model = MoveFileArgs


class MoveFilesTool(ServerTool):
    name = "move_files"
    description = "Пакетно переместить несколько файлов в одну папку назначения. Без подтверждения."
    args_model = MoveFilesArgs


class MoveFolderTool(ServerTool):
    name = "move_folder"
    description = "Переместить папку внутри разрешённых папок. Указывать source и destination. Создание недостающих папок не выполняется."
    args_model = MoveFolderArgs


class MoveFoldersTool(ServerTool):
    name = "move_folders"
    description = "Пакетно переместить несколько папок в одну папку назначения. Создание недостающих папок не выполняется."
    args_model = MoveFoldersArgs


class CopyFileTool(ServerTool):
    name = "copy_file"
    description = "Скопировать файл внутри разрешённых папок. Если destination — папка, копирование выполняется с исходным именем файла."
    args_model = CopyFileArgs


class CopyFilesTool(ServerTool):
    name = "copy_files"
    description = "Пакетно скопировать несколько файлов в одну папку назначения."
    args_model = CopyFilesArgs


class CopyFolderTool(ServerTool):
    name = "copy_folder"
    description = "Скопировать папку внутри разрешённых папок. Если destination — папка, копирование выполняется внутрь неё с исходным именем папки."
    args_model = CopyFolderArgs


class CopyFoldersTool(ServerTool):
    name = "copy_folders"
    description = "Пакетно скопировать несколько папок в одну папку назначения."
    args_model = CopyFoldersArgs


class RenamePathTool(ServerTool):
    name = "rename_path"
    description = "Переименовать файл или папку в пределах той же родительской директории. Передаётся путь и новое имя без разделителей."
    args_model = RenamePathArgs
