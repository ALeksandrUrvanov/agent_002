"""Базовый класс и общие зависимости для всех инструментов клиента."""

import logging
import os
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, ClassVar

from pydantic import BaseModel

from ..security import PathValidator
from ..text_extractor import TextExtractor

logger = logging.getLogger(__name__)


@dataclass
class ToolContext:
    """Зависимости, общие для всех инструментов."""

    validator: PathValidator
    extractor: TextExtractor
    max_tree_depth: int
    max_items_per_ls: int
    debug_paths: bool


class ToolArgs(BaseModel):
    """Базовая модель аргументов инструмента."""

    model_config = {"extra": "ignore"}


class BaseTool(ABC):
    """Интерфейс файлового инструмента."""

    name: ClassVar[str]
    args_model: ClassVar[type[ToolArgs]]

    def __init__(self, ctx: ToolContext) -> None:
        self.ctx = ctx

    def _log(self, msg: str, *args: Any) -> None:
        if self.ctx.debug_paths:
            logger.info("[DEBUG:%s] " + msg, self.name, *args)

    @abstractmethod
    def execute(self, **kwargs: Any) -> dict:
        ...


def dir_stats(dir_path: str) -> tuple[int, int]:
    """Число элементов и суммарный размер файлов в директории (без рекурсии)."""
    count = 0
    total = 0
    try:
        for entry in os.scandir(dir_path):
            count += 1
            if entry.is_file():
                total += entry.stat().st_size
    except OSError:
        pass
    return count, total
