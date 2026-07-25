"""Описания инструментов планировщика для LLM."""

from pydantic import Field

from .base import ServerTool, ToolArgs


class ScheduleTaskArgs(ToolArgs):
    cron_expr: str = Field("", description="Cron-выражение: '0 9 * * MON' (пн 9:00), '0 0 * * *' (ежедневно полночь).")
    weekdays: list[str] | None = Field(None, description="Дни недели для упрощённого расписания: MON..SUN, русские названия, или ['WORKDAYS'] для будней.")
    time: str | None = Field(None, description="Время в формате HH:MM для упрощённого расписания, например '12:40'.")
    action_prompt: str = Field(..., description="Текст задания для выполнения: например 'Собери отчёт из Reports/'.")


class ScheduleOnceArgs(ToolArgs):
    run_at: str = Field(..., description="Локальные дата и время клиента в ISO 8601 (без Z), например: 2026-03-13T11:44:00.")
    action_prompt: str = Field(..., description="Текст задания для выполнения.")


class UpdateTaskArgs(ToolArgs):
    task_id: str = Field(..., description="Номер задачи из списка /tasks (1, 2, 3...).")
    cron_expr: str | None = Field(None, description="Новое cron-выражение (для cron-задач).")
    weekdays: list[str] | None = Field(None, description="Новые дни недели (MON..SUN, русские названия, или WORKDAYS). Используется вместе с time.")
    time: str | None = Field(None, description="Новое время HH:MM для периодической задачи (используется вместе с weekdays).")
    run_at: str | None = Field(None, description="Новое локальное время клиента (ISO 8601 без Z) для разовой задачи.")
    action_prompt: str | None = Field(None, description="Новый текст задания.")


class ListScheduledTasksArgs(ToolArgs):
    include_inactive: bool = Field(False, description="Если true — вернуть также выполненные/ошибочные/отменённые задачи.")
    limit: int | None = Field(None, description="Лимит количества задач в ответе (необязательно).")


class CancelTaskArgs(ToolArgs):
    task_id: str = Field(..., description="Номер задачи из списка /tasks (1, 2, 3...).")


class ScheduleTaskTool(ServerTool):
    name = "schedule_task"
    description = "Создать повторяющуюся задачу по расписанию. Передай либо cron_expr, либо пару weekdays + time. Требует подтверждения."
    args_model = ScheduleTaskArgs
    requires_confirmation = True
    execution_target = "server"


class ScheduleOnceTool(ServerTool):
    name = "schedule_once"
    description = "Создать разовую задачу на указанное локальное время клиента. run_at передавай в ISO 8601 без суффикса Z (например: 2026-03-13T11:44:00). Требует подтверждения."
    args_model = ScheduleOnceArgs
    requires_confirmation = True
    execution_target = "server"


class UpdateTaskTool(ServerTool):
    name = "update_task"
    description = "Изменить существующую задачу: cron/run_at/action_prompt. Для периодических задач можно передать weekdays + time вместо cron_expr. Для run_at указывай локальное время клиента в ISO 8601 без Z. Требует подтверждения."
    args_model = UpdateTaskArgs
    requires_confirmation = True
    execution_target = "server"


class ListScheduledTasksTool(ServerTool):
    name = "list_scheduled_tasks"
    description = "Показать запланированные задачи пользователя (по умолчанию активные). Можно включить историю завершённых/ошибочных."
    args_model = ListScheduledTasksArgs
    execution_target = "server"


class CancelTaskTool(ServerTool):
    name = "cancel_task"
    description = "Отменить запланированную задачу. Требует подтверждения."
    args_model = CancelTaskArgs
    requires_confirmation = True
    execution_target = "server"
