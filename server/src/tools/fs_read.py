"""Описания инструментов чтения ФС для LLM."""

from pydantic import Field

from .base import ServerTool, ToolArgs


class ListFolderArgs(ToolArgs):
    path: str = Field("", description="Путь к папке. Например: 'Work' или 'Work/Projects/ClientA'. Если не указан — показать корневые разрешённые папки.")
    depth: int = Field(1, description="Глубина вложенности (1 = только текущая папка). По умолчанию 1.")


class FindFilesArgs(ToolArgs):
    pattern: str = Field(..., description="Шаблон имени файла (glob): *.xlsx, report_*.pdf, *январь*.")
    root: str | None = Field(None, description="Ограничить поиск одной из корневых папок. Необязательно.")
    ext: str | None = Field(None, description="Фильтр по расширению, например .pdf. Необязательно.")


class FindFoldersArgs(ToolArgs):
    pattern: str = Field(..., description="Шаблон имени папки (glob): *Отчеты*, *2026*, Telegram*.")
    root: str | None = Field(None, description="Ограничить поиск одной из корневых папок. Необязательно.")


class SearchInFilesArgs(ToolArgs):
    query: str = Field(..., description="Строка или регулярное выражение для поиска в содержимом файлов.")
    root: str | None = Field(None, description="Корневая папка для поиска. Необязательно.")
    ext: str | None = Field(None, description="Расширения файлов, например .txt, .md. Необязательно.")
    max_results: int = Field(20, description="Максимум совпадений. По умолчанию 20.")


class ReadFileArgs(ToolArgs):
    path: str = Field(..., description="Путь к файлу (относительный к разрешённым корням). Например: Work/report.xlsx.")


class StatPathArgs(ToolArgs):
    path: str = Field(..., description="Путь к файлу или папке.")


class GetFileInfoArgs(ToolArgs):
    path: str = Field(..., description="Путь к файлу.")


class ListFolderTool(ServerTool):
    name = "list_folder"
    description = "Показать содержимое папки на компьютере пользователя. Возвращает список файлов и подпапок с размерами и датами. Если path не указан — показать корневые разрешённые папки."
    args_model = ListFolderArgs


class FindFilesTool(ServerTool):
    name = "find_files"
    description = "Поиск файлов по шаблону имени (glob) в разрешённых папках пользователя. Например: *.xlsx, report_*.pdf."
    args_model = FindFilesArgs


class FindFoldersTool(ServerTool):
    name = "find_folders"
    description = "Поиск папок по шаблону имени (glob) в разрешённых папках пользователя. Например: *Отчеты*, *Telegram*."
    args_model = FindFoldersArgs


class SearchInFilesTool(ServerTool):
    name = "search_in_files"
    description = "Поиск текста внутри файлов (grep-like) в разрешённых папках. Только текстовые файлы. Возвращает путь к файлу, строку и контекст."
    args_model = SearchInFilesArgs


class ReadFileTool(ServerTool):
    name = "read_file"
    description = "Прочитать файл и извлечь текст. Поддерживаются текстовые файлы, PDF, DOCX, XLSX. Возвращает текст и метаданные (страницы, листы). При большом размере текст может быть обрезан."
    args_model = ReadFileArgs


class StatPathTool(ServerTool):
    name = "stat_path"
    description = "Проверить состояние пути: существует ли объект, его тип (file/dir/missing), размер, даты и метаданные."
    args_model = StatPathArgs


class GetFileInfoTool(ServerTool):
    name = "get_file_info"
    description = "Получить метаданные файла без чтения содержимого: имя, размер, даты, для xlsx — число листов, для pdf — число страниц."
    args_model = GetFileInfoArgs
