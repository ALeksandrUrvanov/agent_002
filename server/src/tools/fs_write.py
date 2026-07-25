"""Описания инструментов записи для LLM."""

from pydantic import Field

from .base import ServerTool, ToolArgs


class WriteNoteArgs(ToolArgs):
    path: str = Field(..., description="Путь к создаваемому файлу относительно разрешённых папок. Например: 'Work/Отчёты/отчёт_январь.txt' или 'Downloads/summary.md'.")
    content: str = Field(..., description="Содержимое файла.")


class CreateFolderArgs(ToolArgs):
    path: str = Field(..., description="Путь к создаваемой папке относительно разрешённых корней. Например: 'Downloads/Отчеты' или 'Work/2026/Март'.")


class EditFileArgs(ToolArgs):
    path: str = Field(..., description="Путь к файлу.")
    old_text: str = Field(..., description="Подстрока из файла, как в read_file (точное совпадение, включая переносы строк).")
    new_text: str = Field(..., description="На что заменить (может быть пустой строкой для удаления строки).")


class WriteNoteTool(ServerTool):
    name = "write_note"
    description = "Создать текстовый файл (заметку, отчёт) в уже существующей разрешённой папке пользователя. Новые папки создавать нельзя. Без подтверждения. При совпадении имени к файлу добавляется дата и время."
    args_model = WriteNoteArgs


class CreateFolderTool(ServerTool):
    name = "create_folder"
    description = "Создать новую папку внутри разрешённых корневых папок пользователя. Используй только по явной просьбе пользователя создать папку."
    args_model = CreateFolderArgs


class EditFileTool(ServerTool):
    name = "edit_file"
    description = (
        "Редактировать текстовый файл: одна замена old_text → new_text. "
        "Сразу вызывай этот инструмент, как только знаешь путь и фрагмент; подтверждение пользователь даст кнопками в Telegram — не спрашивай «подтвердите?» в чате. "
        "old_text возьми дословно из последнего результата read_file (та же строка байт в байт), не из своего пересказа и без Markdown."
    )
    args_model = EditFileArgs
    requires_confirmation = True
