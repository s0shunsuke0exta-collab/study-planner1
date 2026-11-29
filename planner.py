from dataclasses import dataclass
from datetime import date, timedelta


@dataclass
class Task:
    id: str
    title: str
    remaining_minutes: int
    due_date: date
    priority: int = 1


@dataclass
class ScheduledBlock:
    scheduled_date: date
    task_id: str
    task_title: str
    minutes: int


def generate_schedule(
    tasks: list[Task],
    start_date: date,
    end_date: date,
    weekday_minutes: list[int],  # [月, 火, 水, 木, 金, 土, 日] の各分数（長さ7）
) -> tuple[list[ScheduledBlock], list[Task]]:
    if len(weekday_minutes) != 7:
        raise ValueError("weekday_minutes は月〜日の7要素を指定してください。")

    sorted_tasks = sorted(
        [t for t in tasks if t.remaining_minutes > 0],
        key=lambda t: (t.due_date, -t.priority),
    )

    remaining_map = {t.id: t.remaining_minutes for t in sorted_tasks}
    schedule: list[ScheduledBlock] = []

    current_day = start_date
    while current_day <= end_date:
        available = max(0, int(weekday_minutes[current_day.weekday()]))
        for task in sorted_tasks:
            if available <= 0:
                break
            if current_day > task.due_date:
                continue

            need = remaining_map[task.id]
            if need <= 0:
                continue

            alloc = min(available, need)
            schedule.append(
                ScheduledBlock(
                    scheduled_date=current_day,
                    task_id=task.id,
                    task_title=task.title,
                    minutes=alloc,
                )
            )
            remaining_map[task.id] -= alloc
            available -= alloc

        current_day += timedelta(days=1)

    unscheduled = [
        Task(
            id=t.id,
            title=t.title,
            remaining_minutes=remaining_map[t.id],
            due_date=t.due_date,
            priority=t.priority,
        )
        for t in sorted_tasks
        if remaining_map[t.id] > 0
    ]
    return schedule, unscheduled