"""Реестр всех серверных инструментов и публичный API."""

from .registry import ServerToolRegistry
from .system_prompt import SYSTEM_PROMPT
from .fs_read import ListFolderTool, FindFilesTool, FindFoldersTool, SearchInFilesTool, ReadFileTool, StatPathTool, GetFileInfoTool
from .fs_write import WriteNoteTool, CreateFolderTool, EditFileTool
from .fs_move import (
    MoveFileTool, MoveFilesTool, MoveFolderTool, MoveFoldersTool,
    CopyFileTool, CopyFilesTool, CopyFolderTool, CopyFoldersTool, RenamePathTool,
)
from .fs_delete import DeleteFileTool, DeleteFilesTool, DeleteFolderTool, DeleteFoldersTool, DeletePathsTool
from .scheduler_tools import ScheduleTaskTool, ScheduleOnceTool, UpdateTaskTool, ListScheduledTasksTool, CancelTaskTool

_ALL_TOOLS = [
    ListFolderTool, FindFilesTool, FindFoldersTool, SearchInFilesTool,
    ReadFileTool, StatPathTool, GetFileInfoTool,
    WriteNoteTool, CreateFolderTool, EditFileTool,
    MoveFileTool, MoveFilesTool, MoveFolderTool, MoveFoldersTool,
    CopyFileTool, CopyFilesTool, CopyFolderTool, CopyFoldersTool, RenamePathTool,
    DeleteFileTool, DeleteFilesTool, DeleteFolderTool, DeleteFoldersTool, DeletePathsTool,
    ScheduleTaskTool, ScheduleOnceTool, UpdateTaskTool, ListScheduledTasksTool, CancelTaskTool,
]

tool_registry = ServerToolRegistry()
for _cls in _ALL_TOOLS:
    tool_registry.register(_cls)

# Все схемы для LLM (полный список)
ALL_TOOL_SCHEMAS: list[dict] = tool_registry.get_schemas()


def get_tools_by_names(names: list[str]) -> list[dict]:
    """Схемы инструментов по списку имён (для фильтрации по отделу)."""
    return tool_registry.get_schemas(names)
