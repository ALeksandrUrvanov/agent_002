"""Сборка реестра всех инструментов клиента."""

import os

from .base import ToolContext
from .registry import ToolRegistry
from .fs_read import ListFolderTool, FindFilesTool, FindFoldersTool, SearchInFilesTool, ReadFileTool, StatPathTool, GetFileInfoTool
from .fs_write import WriteNoteTool, CreateFolderTool, EditFileTool
from .fs_move import (
    MoveFileTool, MoveFilesTool, MoveFolderTool, MoveFoldersTool,
    CopyFileTool, CopyFilesTool, CopyFolderTool, CopyFoldersTool, RenamePathTool,
)
from .fs_delete import DeleteFileTool, DeleteFilesTool, DeleteFolderTool, DeleteFoldersTool

_ALL_TOOLS = [
    ListFolderTool, FindFilesTool, FindFoldersTool, SearchInFilesTool,
    ReadFileTool, StatPathTool, GetFileInfoTool,
    WriteNoteTool, CreateFolderTool, EditFileTool,
    MoveFileTool, MoveFilesTool, MoveFolderTool, MoveFoldersTool,
    CopyFileTool, CopyFilesTool, CopyFolderTool, CopyFoldersTool, RenamePathTool,
    DeleteFileTool, DeleteFilesTool, DeleteFolderTool, DeleteFoldersTool,
]


def build_registry(ctx: ToolContext) -> ToolRegistry:
    """Создать и наполнить реестр всех инструментов."""
    reg = ToolRegistry()
    for tool_cls in _ALL_TOOLS:
        reg.register(tool_cls(ctx))
    return reg


def make_context(config) -> ToolContext:
    """Создать контекст инструментов из конфигурации клиента."""
    from ..security import PathValidator
    from ..text_extractor import TextExtractor

    debug_paths = os.getenv("LOMBARD_DEBUG_PATHS", "").strip().lower() in ("1", "true", "yes", "on")
    return ToolContext(
        validator=PathValidator(config),
        extractor=TextExtractor(config.access.max_text_extract_chars),
        max_tree_depth=config.access.max_tree_depth,
        max_items_per_ls=config.access.max_items_per_ls,
        debug_paths=debug_paths,
    )
