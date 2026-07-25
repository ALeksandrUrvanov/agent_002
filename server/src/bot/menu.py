"""Меню команд и кнопки: разный набор для пользователя и админа."""

from aiogram.types import BotCommand, InlineKeyboardButton, InlineKeyboardMarkup

BOT_COMMANDS_USER = [
    BotCommand(command="start", description="Начать / регистрация"),
    BotCommand(command="menu", description="Меню"),
    BotCommand(command="help", description="Инструкция"),
    BotCommand(command="instrumenty", description="Инструменты"),
    BotCommand(command="status", description="Статус ПК"),
    BotCommand(command="files", description="Мои папки"),
    BotCommand(command="tasks", description="Задачи"),
    BotCommand(command="clear", description="Очистить историю"),
]

BOT_COMMANDS_ADMIN = BOT_COMMANDS_USER + [
    BotCommand(command="admin_clients", description="Кто допущен"),
    BotCommand(command="admin_applications", description="Заявки"),
]

BOT_COMMANDS = BOT_COMMANDS_USER


def get_commands(is_admin: bool):
    """Список команд для меню TG: у админа доп. пункты."""
    return BOT_COMMANDS_ADMIN if is_admin else BOT_COMMANDS_USER


def get_menu_keyboard(is_admin: bool) -> InlineKeyboardMarkup:
    """Кнопки меню: общие + для админа «Кто допущен», «Заявки»."""
    row1 = [
        InlineKeyboardButton(text="Статус", callback_data="menu:status"),
        InlineKeyboardButton(text="Мои папки", callback_data="menu:files"),
        InlineKeyboardButton(text="Задачи", callback_data="menu:tasks"),
    ]
    row2 = [
        InlineKeyboardButton(text="Очистить историю", callback_data="menu:clear"),
        InlineKeyboardButton(text="Инструкция", callback_data="menu:help"),
        InlineKeyboardButton(text="Инструменты", callback_data="menu:instrumenty"),
    ]
    rows = [row1, row2]
    if is_admin:
        rows.append([
            InlineKeyboardButton(text="Кто допущен", callback_data="menu:admin_clients"),
            InlineKeyboardButton(text="Заявки", callback_data="menu:admin_applications"),
        ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def instruction_text() -> str:
    """Текст /help."""
    return (
        "Инструкция:\n\n"
        "Пишите запрос обычным текстом: что найти, прочитать, создать, переместить, удалить или запланировать.\n"
        "Подтверждение кнопкой требуется для: редактирования, удаления и управления задачами расписания.\n"
        "Запланированные задачи после подтверждения выполняются автоматически, без дополнительных запросов.\n\n"
        "Важно: все действия выполняются только внутри разрешённых папок вашего клиента.\n\n"
        "Команды: /status /files /tasks /clear /instrumenty\n"
        "Инструменты — /instrumenty"
    )


def tools_text() -> str:
    """Текст /instrumenty."""
    lines = [
        "Инструменты Lombard Agent:",
        "",
        "Файлы:",
        "  • Просмотр папок и содержимого",
        "  • Поиск файлов и папок по имени",
        "  • Поиск текста внутри файлов",
        "  • Чтение файлов: txt/md/csv/json/xml/html и документов DOCX/XLSX/PDF/PPTX",
        "  • Проверка пути и метаданных файла/папки",
        "  • Создание папок и текстовых файлов",
        "  • Перемещение, копирование и переименование",
        "  • Редактирование текстовых файлов",
        "  • Удаление файлов и папок (с подтверждением)",
        "",
        "Расписание:",
        "  • Разовые и регулярные задачи",
        "  • Изменение, просмотр и отмена задач",
        "",
        "Команды: /status /files /tasks /clear",
    ]
    return "\n".join(lines)
