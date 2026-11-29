from datetime import date, datetime
import hashlib
import os
from typing import Any
import uuid
import gspread
from google.oauth2.service_account import Credentials
import streamlit as st

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]

HEADERS = [
    "id",
    "student_id",
    "title",
    "subject",
    "due_date",
    "start_time",
    "total_minutes",
    "remaining_minutes",
    "is_completed",
]

CREDENTIALS_WORKSHEET_NAME = "credentials"
CREDENTIALS_HEADERS = ["student_id", "secondary_id", "password_hash", "updated_at"]


def _get_spreadsheet() -> gspread.Spreadsheet:
    """Streamlit Secrets の認証情報を使って対象スプレッドシートを取得する"""
    if "gcp_service_account" not in st.secrets:
        raise ValueError("Streamlit Secrets に [gcp_service_account] が設定されていません。")
    if "gsheets" not in st.secrets:
        raise ValueError("Streamlit Secrets に [gsheets] が設定されていません。")

    raw_info = dict(st.secrets["gcp_service_account"])
    creds_info: dict[str, Any] = {str(k).strip(): v for k, v in raw_info.items()}

    if "private_key" in creds_info and isinstance(creds_info["private_key"], str):
        pk = creds_info["private_key"].strip()
        if "\\n" in pk and "\n" not in pk:
            pk = pk.replace("\\n", "\n")
        creds_info["private_key"] = pk

    creds = Credentials.from_service_account_info(creds_info, scopes=SCOPES)
    client = gspread.authorize(creds)

    gsheets_cfg = dict(st.secrets["gsheets"])
    spreadsheet_id = str(gsheets_cfg.get("spreadsheet_id", "")).strip()
    if not spreadsheet_id:
        raise ValueError("Streamlit Secrets の [gsheets] に spreadsheet_id が設定されていません。")

    return client.open_by_key(spreadsheet_id)


def _get_worksheet() -> gspread.Worksheet:
    """タスク保存用の対象ワークシートを取得する"""
    sh = _get_spreadsheet()
    gsheets_cfg = dict(st.secrets["gsheets"])
    worksheet_name = str(gsheets_cfg.get("worksheet_name", "tasks")).strip() or "tasks"

    try:
        ws = sh.worksheet(worksheet_name)
    except gspread.WorksheetNotFound:
        ws = sh.add_worksheet(title=worksheet_name, rows=500, cols=len(HEADERS))

    first_row = ws.row_values(1)
    if not first_row or first_row != HEADERS:
        ws.update("A1:I1", [HEADERS])

    return ws


def _get_credentials_worksheet() -> gspread.Worksheet:
    """認証情報（生徒ID・もう一つのID・パスワードハッシュ）用のワークシートを取得する"""
    sh = _get_spreadsheet()
    try:
        ws = sh.worksheet(CREDENTIALS_WORKSHEET_NAME)
    except gspread.WorksheetNotFound:
        ws = sh.add_worksheet(
            title=CREDENTIALS_WORKSHEET_NAME,
            rows=200,
            cols=len(CREDENTIALS_HEADERS),
        )

    first_row = ws.row_values(1)
    if not first_row or first_row != CREDENTIALS_HEADERS:
        ws.update("A1:D1", [CREDENTIALS_HEADERS])

    return ws


def _hash_password(password: str, salt_hex: str | None = None) -> str:
    """パスワードをソルト付きPBKDF2ハッシュ文字列にする（形式: salt$hash）"""
    pw = str(password)
    if salt_hex is None:
        salt = os.urandom(16)
    else:
        salt = bytes.fromhex(salt_hex)
    digest = hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), salt, 120_000)
    return f"{salt.hex()}${digest.hex()}"


def _verify_password_hash(password: str, stored_value: str) -> bool:
    """保存された 'salt$hash' と入力パスワードを照合する"""
    if not stored_value or "$" not in stored_value:
        return False
    salt_hex, expected_hex = stored_value.split("$", 1)
    try:
        computed = _hash_password(password, salt_hex=salt_hex)
        _, actual_hex = computed.split("$", 1)
        return hashlib.compare_digest(actual_hex, expected_hex)
    except Exception:
        return False


def authenticate_or_register_user(
    user_id: str,
    password: str,
    secondary_id: str = "",
) -> tuple[bool, str]:
    """
    生徒ID・もう一つのID・パスワードを検証する。
    - 未登録のIDの場合：入力されたもう一つのIDとパスワードを登録して認証成功とする
    - 登録済みのIDの場合：もう一つのIDとパスワードが一致すれば認証成功とする
    """
    uid = str(user_id or "").strip()
    sec_id = str(secondary_id or "").strip()
    pw = str(password or "").strip()

    if not uid:
        return False, "生徒IDを入力してください。"
    if not sec_id:
        return False, "もう一つのIDを入力してください。"
    if not pw:
        return False, "パスワードを入力してください。"

    ws = _get_credentials_worksheet()
    values = ws.get_all_values()

    for row in values[1:]:
        row_uid = str(row[0]).strip() if len(row) > 0 else ""
        row_sec_id = str(row[1]).strip() if len(row) > 1 else ""
        row_hash = str(row[2]).strip() if len(row) > 2 else ""

        if row_uid == uid:
            if not row_hash:
                return False, "パスワード情報が破損しています。管理者に確認してください。"
            if row_sec_id != sec_id:
                return False, "生徒IDと「もう一つのID」が一致しません。"
            if not _verify_password_hash(pw, row_hash):
                return False, "パスワードが正しくありません。"
            return True, "ログインしました。"

    new_hash = _hash_password(pw)
    now_str = datetime.now().isoformat(timespec="seconds")
    ws.append_row([uid, sec_id, new_hash, now_str], value_input_option="USER_ENTERED")
    return True, "初回パスワードと「もう一つのID」を登録して開きました。"


def _parse_bool(val: Any) -> bool:
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        return bool(int(val))
    s = str(val or "").strip().lower()
    return s in {"true", "1", "yes", "y", "完了"}


def _parse_int(val: Any, default: int = 30) -> int:
    try:
        return int(float(str(val).strip()))
    except Exception:
        return default


def _row_to_task(row: list[str]) -> dict[str, Any] | None:
    padded = list(row) + [""] * max(0, len(HEADERS) - len(row))
    task_id = str(padded[0]).strip()
    student_id = str(padded[1]).strip()
    title = str(padded[2]).strip()
    if not task_id or not title:
        return None

    subject = str(padded[3]).strip() or "その他"
    due_date = str(padded[4]).strip() or date.today().isoformat()
    start_time = str(padded[5]).strip() or "18:00"
    total_minutes = max(15, _parse_int(padded[6], 30))
    remaining_minutes = max(0, _parse_int(padded[7], total_minutes))
    is_completed = _parse_bool(padded[8])

    return {
        "id": task_id,
        "student_id": student_id,
        "title": title,
        "subject": subject,
        "due_date": due_date,
        "start_time": start_time,
        "total_minutes": total_minutes,
        "remaining_minutes": remaining_minutes,
        "is_completed": is_completed,
    }


def _task_to_row(task: dict[str, Any]) -> list[Any]:
    mins = max(15, _parse_int(task.get("total_minutes") or task.get("remaining_minutes"), 30))
    is_done = bool(task.get("is_completed"))
    rem = 0 if is_done else max(0, _parse_int(task.get("remaining_minutes"), mins))
    return [
        str(task["id"]),
        str(task["student_id"]).strip(),
        str(task["title"]).strip(),
        str(task.get("subject") or "その他").strip() or "その他",
        str(task.get("due_date") or date.today().isoformat()).strip(),
        str(task.get("start_time") or "18:00").strip() or "18:00",
        mins,
        rem,
        "TRUE" if is_done else "FALSE",
    ]


@st.cache_data(ttl=10, show_spinner=False)
def _load_all_tasks_cached(_cache_bust: int = 0) -> list[dict[str, Any]]:
    ws = _get_worksheet()
    values = ws.get_all_values()
    if len(values) <= 1:
        return []
    tasks: list[dict[str, Any]] = []
    for row in values[1:]:
        parsed = _row_to_task(row)
        if parsed is not None:
            tasks.append(parsed)
    return tasks


def _invalidate_cache() -> None:
    _load_all_tasks_cached.clear()


def list_all_tasks() -> list[dict[str, Any]]:
    """全生徒のタスク一覧を取得する"""
    return _load_all_tasks_cached()


def list_student_ids() -> list[str]:
    """登録されている生徒IDの一覧を重複なしで返す"""
    all_tasks = list_all_tasks()
    seen: list[str] = []
    for t in all_tasks:
        sid = str(t.get("student_id") or "").strip()
        if sid and sid not in seen:
            seen.append(sid)
    return seen


def list_tasks(student_id: str) -> list[dict[str, Any]]:
    """指定した生徒IDのタスク一覧を取得する"""
    target_id = str(student_id or "").strip()
    if not target_id:
        return []
    return [t for t in list_all_tasks() if t.get("student_id") == target_id]


def add_task(
    student_id: str,
    title: str,
    minutes_needed: int,
    subject: str = "その他",
    due_date: str | None = None,
    start_time: str = "18:00",
) -> str:
    """新しいタスクを追加してタスクIDを返す"""
    ws = _get_worksheet()
    task_id = uuid.uuid4().hex[:8]
    mins = max(15, int(minutes_needed))
    new_task = {
        "id": task_id,
        "student_id": str(student_id).strip(),
        "title": str(title).strip(),
        "subject": (subject or "その他").strip() or "その他",
        "due_date": (due_date or date.today().isoformat()).strip(),
        "start_time": (start_time or "18:00").strip() or "18:00",
        "total_minutes": mins,
        "remaining_minutes": mins,
        "is_completed": False,
    }
    ws.append_row(_task_to_row(new_task), value_input_option="USER_ENTERED")
    _invalidate_cache()
    return task_id


def toggle_task_completed(student_id: str, task_id: int | str, is_completed: bool) -> bool:
    """タスクの完了状態を更新する"""
    ws = _get_worksheet()
    values = ws.get_all_values()
    target_sid = str(student_id).strip()
    target_tid = str(task_id).strip()

    for idx, row in enumerate(values[1:], start=2):
        parsed = _row_to_task(row)
        if parsed and parsed["id"] == target_tid and parsed["student_id"] == target_sid:
            parsed["is_completed"] = bool(is_completed)
            if is_completed:
                parsed["remaining_minutes"] = 0
            else:
                parsed["remaining_minutes"] = parsed["total_minutes"]
            ws.update(f"A{idx}:I{idx}", [_task_to_row(parsed)], value_input_option="USER_ENTERED")
            _invalidate_cache()
            return True
    return False


def update_task(
    student_id: str,
    task_id: int | str,
    title: str,
    subject: str,
    due_date: str,
    start_time: str,
    minutes_needed: int,
) -> bool:
    """タスクの内容を修正する"""
    ws = _get_worksheet()
    values = ws.get_all_values()
    target_sid = str(student_id).strip()
    target_tid = str(task_id).strip()

    for idx, row in enumerate(values[1:], start=2):
        parsed = _row_to_task(row)
        if parsed and parsed["id"] == target_tid and parsed["student_id"] == target_sid:
            mins = max(15, int(minutes_needed))
            parsed["title"] = str(title).strip()
            parsed["subject"] = (subject or "その他").strip() or "その他"
            parsed["due_date"] = str(due_date).strip()
            parsed["start_time"] = (start_time or "18:00").strip() or "18:00"
            parsed["total_minutes"] = mins
            parsed["remaining_minutes"] = 0 if parsed["is_completed"] else mins
            ws.update(f"A{idx}:I{idx}", [_task_to_row(parsed)], value_input_option="USER_ENTERED")
            _invalidate_cache()
            return True
    return False


def delete_task(student_id: str, task_id: int | str) -> bool:
    """指定したタスクを削除する"""
    ws = _get_worksheet()
    values = ws.get_all_values()
    target_sid = str(student_id).strip()
    target_tid = str(task_id).strip()

    for idx, row in enumerate(values[1:], start=2):
        parsed = _row_to_task(row)
        if parsed and parsed["id"] == target_tid and parsed["student_id"] == target_sid:
            ws.delete_rows(idx)
            _invalidate_cache()
            return True
    return False