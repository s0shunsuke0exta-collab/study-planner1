import sqlite3
from datetime import date
from typing import Any, Dict, List

DB_PATH = "study_plans.db"


def get_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    """必要なテーブルを初期化（既存テーブルがある場合は必要に応じてカラムを追加）"""
    with get_connection() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                student_id TEXT NOT NULL,
                title TEXT NOT NULL,
                subject TEXT NOT NULL DEFAULT 'その他',
                total_minutes INTEGER NOT NULL,
                remaining_minutes INTEGER NOT NULL,
                due_date TEXT NOT NULL,
                start_time TEXT NOT NULL DEFAULT '17:00',
                is_completed INTEGER NOT NULL DEFAULT 0
            )
            """
        )
        cols = [row["name"] for row in conn.execute("PRAGMA table_info(tasks)").fetchall()]
        if "is_completed" not in cols:
            conn.execute("ALTER TABLE tasks ADD COLUMN is_completed INTEGER NOT NULL DEFAULT 0")
        if "remaining_minutes" not in cols:
            conn.execute("ALTER TABLE tasks ADD COLUMN remaining_minutes INTEGER NOT NULL DEFAULT 60")
        if "start_time" not in cols:
            conn.execute("ALTER TABLE tasks ADD COLUMN start_time TEXT NOT NULL DEFAULT '17:00'")
        if "subject" not in cols:
            conn.execute("ALTER TABLE tasks ADD COLUMN subject TEXT NOT NULL DEFAULT 'その他'")
        conn.commit()


def list_tasks(student_id: str) -> List[Dict[str, Any]]:
    """指定した生徒IDのタスク一覧を取得"""
    init_db()
    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT id, student_id, title, subject, total_minutes, remaining_minutes,
                   due_date, start_time, is_completed
            FROM tasks
            WHERE student_id = ?
            ORDER BY is_completed ASC, due_date ASC, start_time ASC, id ASC
            """,
            (student_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def add_task(
    student_id: str,
    title: str,
    minutes_needed: int,
    subject: str = "その他",
    due_date: str = "",
    start_time: str = "17:00",
) -> None:
    """新しいタスクを追加"""
    init_db()
    due_str = due_date or date.today().isoformat()
    subj_str = (subject or "その他").strip()
    start_str = (start_time or "17:00").strip()
    mins = max(0, int(minutes_needed))
    completed = 1 if mins == 0 else 0
    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO tasks (
                student_id, title, subject, total_minutes, remaining_minutes,
                due_date, start_time, is_completed
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (student_id, title.strip(), subj_str, mins, mins, due_str, start_str, completed),
        )
        conn.commit()


def update_remaining_minutes(student_id: str, task_id: int, remaining_minutes: int) -> None:
    """残り時間を変更（0分になったら完了扱いにする）"""
    init_db()
    mins = max(0, int(remaining_minutes))
    completed = 1 if mins == 0 else 0
    with get_connection() as conn:
        conn.execute(
            """
            UPDATE tasks
            SET remaining_minutes = ?, is_completed = ?
            WHERE id = ? AND student_id = ?
            """,
            (mins, completed, task_id, student_id),
        )
        conn.commit()


def toggle_task_completed(student_id: str, task_id: int, completed: bool) -> None:
    """タスクの完了状態を切り替え（完了時は残り時間0、未完了に戻すときは元の合計時間または60分を復元）"""
    init_db()
    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT total_minutes, remaining_minutes
            FROM tasks
            WHERE id = ? AND student_id = ?
            """,
            (task_id, student_id),
        ).fetchone()
        if not row:
            return

        if completed:
            new_remaining = 0
            new_completed = 1
        else:
            restored = row["total_minutes"] if row["total_minutes"] > 0 else 60
            new_remaining = row["remaining_minutes"] if row["remaining_minutes"] > 0 else restored
            new_completed = 0

        conn.execute(
            """
            UPDATE tasks
            SET remaining_minutes = ?, is_completed = ?
            WHERE id = ? AND student_id = ?
            """,
            (new_remaining, new_completed, task_id, student_id),
        )
        conn.commit()


def delete_task(student_id: str, task_id: int) -> None:
    """タスクを削除"""
    init_db()
    with get_connection() as conn:
        conn.execute(
            "DELETE FROM tasks WHERE id = ? AND student_id = ?",
            (task_id, student_id),
        )
        conn.commit()