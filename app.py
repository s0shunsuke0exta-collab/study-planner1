from datetime import date, datetime, time, timedelta
from io import BytesIO
from pathlib import Path
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Table, TableStyle
import streamlit as st
import storage
from storage import (
    add_task,
    delete_task,
    list_tasks,
    toggle_task_completed,
)

st.set_page_config(page_title="学習計画マネージャー", page_icon="📘", layout="wide")

WEEKDAY_LABELS = ["月", "火", "水", "木", "金", "土", "日"]
SUBJECT_OPTIONS = ["英語", "数学", "国語", "理科", "地歴公民", "情報", "その他"]
INTERVAL_OPTIONS = {
    "1時間ごと": 60,
    "30分ごと": 30,
    "15分ごと": 15,
}
SLOT_HEIGHT_PX = {
    60: 72,
    30: 40,
    15: 24,
}
START_HOUR_OPTIONS = list(range(6, 23))
END_HOUR_OPTIONS = list(range(7, 25))
DEFAULT_START_HOUR = 8
DEFAULT_END_HOUR = 20
DEFAULT_TASK_START_TIME = time(18, 0)
DEFAULT_TASK_START_STR = "18:00"

JP_FONT_CANDIDATES = [
    Path("C:/Windows/Fonts/msgothic.ttc"),
    Path("C:/Windows/Fonts/meiryo.ttc"),
    Path("C:/Windows/Fonts/YuGothR.ttc"),
    Path("C:/Windows/Fonts/BIZ-UDGothicR.ttc"),
]

st.markdown(
    """
    <style>
    .task-card-wrapper {
        border-radius: 10px;
        padding: 12px 16px 6px 16px;
        margin-bottom: 10px;
    }
    .task-card-pending {
        background-color: #f8fafc;
        border: 1px solid #cbd5e1;
        border-left: 5px solid #3b82f6;
    }
    .task-card-completed {
        background-color: #ecfdf5;
        border: 1px solid #6ee7b7;
        border-left: 5px solid #10b981;
        opacity: 0.94;
    }
    .done-badge {
        display: inline-block;
        background-color: #10b981;
        color: #ffffff;
        font-size: 0.78rem;
        font-weight: 700;
        padding: 2px 8px;
        border-radius: 999px;
        margin-left: 8px;
        vertical-align: middle;
    }
    .subject-badge {
        display: inline-block;
        background-color: #e0e7ff;
        color: #1e3a8a;
        font-size: 0.78rem;
        font-weight: 600;
        padding: 2px 8px;
        border-radius: 6px;
        margin-right: 6px;
    }
    .summary-card {
        background-color: #f8fafc;
        border: 1px solid #cbd5e1;
        border-radius: 10px;
        padding: 12px 14px;
        margin-bottom: 12px;
    }
    .subject-chip {
        display: inline-block;
        background-color: #eff6ff;
        border: 1px solid #bfdbfe;
        color: #1e3a8a;
        border-radius: 8px;
        padding: 4px 10px;
        margin: 3px 6px 3px 0;
        font-size: 0.85rem;
        font-weight: 600;
    }
    </style>
    """,
    unsafe_allow_html=True,
)


def get_monday_of_week(target_day: date) -> date:
    """指定日が属する週の月曜日を返す（月曜=0 〜 日曜=6）"""
    return target_day - timedelta(days=target_day.weekday())


def parse_start_hm(start_time_str: str) -> tuple[int, int]:
    """'HH:MM' 文字列を (時, 分) に変換（不正値時は 18:00）"""
    try:
        parts = (start_time_str or DEFAULT_TASK_START_STR).strip().split(":")
        h = int(parts[0])
        m = int(parts[1]) if len(parts) > 1 else 0
        if 0 <= h <= 23 and 0 <= m <= 59:
            return h, m
    except Exception:
        pass
    return 18, 0


def get_task_duration_minutes(task: dict) -> int:
    """タスクの所要時間（分）を取得"""
    return max(15, int(task.get("total_minutes") or task.get("remaining_minutes") or 30))


def save_task_edits(
    student_id: str,
    task_id: int | str,
    title: str,
    subject: str,
    due_date: str,
    start_time_str: str,
    minutes_needed: int,
) -> bool:
    """
    タスクの開始時刻・所要時間（および関連項目）を保存する。
    storage 側に更新関数があればそれを使い、なければ SQLite / 追加・削除で安全に反映する。
    """
    if hasattr(storage, "update_task"):
        try:
            storage.update_task(
                student_id=student_id,
                task_id=task_id,
                title=title,
                subject=subject,
                due_date=due_date,
                start_time=start_time_str,
                minutes_needed=minutes_needed,
            )
            return True
        except TypeError:
            try:
                storage.update_task(student_id, task_id, title, subject, due_date, start_time_str, minutes_needed)
                return True
            except Exception:
                pass
        except Exception:
            pass

    if hasattr(storage, "edit_task"):
        try:
            storage.edit_task(
                student_id=student_id,
                task_id=task_id,
                title=title,
                subject=subject,
                due_date=due_date,
                start_time=start_time_str,
                minutes_needed=minutes_needed,
            )
            return True
        except Exception:
            pass

    # study_plans.db に直接更新を試みるフォールバック
    db_path = getattr(storage, "DB_PATH", None) or Path("study_plans.db")
    if Path(db_path).exists():
        import sqlite3

        try:
            conn = sqlite3.connect(str(db_path))
            cur = conn.cursor()
            cur.execute("PRAGMA table_info(tasks)")
            cols = {row[1] for row in cur.fetchall()}
            set_clauses = []
            params = []
            if "title" in cols:
                set_clauses.append("title = ?")
                params.append(title)
            if "subject" in cols:
                set_clauses.append("subject = ?")
                params.append(subject)
            if "due_date" in cols:
                set_clauses.append("due_date = ?")
                params.append(due_date)
            if "start_time" in cols:
                set_clauses.append("start_time = ?")
                params.append(start_time_str)
            if "total_minutes" in cols:
                set_clauses.append("total_minutes = ?")
                params.append(minutes_needed)
            if "remaining_minutes" in cols:
                set_clauses.append("remaining_minutes = ?")
                params.append(minutes_needed)

            if set_clauses:
                where_sql = "id = ?"
                where_params = [task_id]
                if "student_id" in cols:
                    where_sql += " AND student_id = ?"
                    where_params.append(student_id)
                cur.execute(
                    f"UPDATE tasks SET {', '.join(set_clauses)} WHERE {where_sql}",
                    params + where_params,
                )
                conn.commit()
                conn.close()
                return True
            conn.close()
        except Exception:
            pass

    return False


def format_minutes_label(minutes: int) -> str:
    """分数を「90分（1時間30分）」のような読みやすい表記にする"""
    if minutes < 60:
        return f"{minutes}分"
    hours = minutes // 60
    rem = minutes % 60
    if rem == 0:
        return f"{minutes}分（{hours}時間）"
    return f"{minutes}分（{hours}時間{rem}分）"


def calculate_week_totals(
    days: list[date],
    tasks: list[dict],
) -> tuple[int, dict[date, int], dict[str, int]]:
    """
    指定した1週間（7日間）における
    - 週間合計時間（分）
    - 日付ごとの合計時間（分）
    - 教科ごとの合計時間（分）
    を算出する。
    """
    day_set = {d.isoformat() for d in days}
    daily_totals: dict[date, int] = {d: 0 for d in days}
    subject_totals: dict[str, int] = {}
    week_total = 0

    for t in tasks:
        d_str = t.get("due_date")
        if d_str not in day_set:
            continue
        duration = get_task_duration_minutes(t)
        subj = (t.get("subject") or "その他").strip() or "その他"

        d_obj = date.fromisoformat(d_str)
        daily_totals[d_obj] += duration
        subject_totals[subj] = subject_totals.get(subj, 0) + duration
        week_total += duration

    ordered_subjects: dict[str, int] = {}
    for s in SUBJECT_OPTIONS:
        if s in subject_totals and subject_totals[s] > 0:
            ordered_subjects[s] = subject_totals[s]
    for s, mins in subject_totals.items():
        if s not in ordered_subjects and mins > 0:
            ordered_subjects[s] = mins

    return week_total, daily_totals, ordered_subjects


def _register_jp_font() -> str:
    """日本語フォントを登録してフォント名を返す（見つからない場合はHelvetica）"""
    font_name = "JPFont"
    if font_name in pdfmetrics.getRegisteredFontNames():
        return font_name

    for font_path in JP_FONT_CANDIDATES:
        if font_path.exists():
            try:
                if font_path.suffix.lower() == ".ttc":
                    pdfmetrics.registerFont(TTFont(font_name, str(font_path), subfontIndex=0))
                else:
                    pdfmetrics.registerFont(TTFont(font_name, str(font_path)))
                return font_name
            except Exception:
                continue

    return "Helvetica"


def build_calendar_pdf_bytes(
    student_id: str,
    days: list[date],
    tasks: list[dict],
    start_hour: int = DEFAULT_START_HOUR,
    end_hour: int = DEFAULT_END_HOUR,
    interval_minutes: int = 60,
) -> bytes:
    """
    横：日にち（月〜日）、縦：時間の表形式PDFを生成する。
    """
    interval_minutes = interval_minutes if interval_minutes in (60, 30, 15) else 60
    week_total, daily_totals, subject_totals = calculate_week_totals(days, tasks)
    font_name = _register_jp_font()

    buffer = BytesIO()
    page_size = landscape(A4)
    doc = SimpleDocTemplate(
        buffer,
        pagesize=page_size,
        leftMargin=20,
        rightMargin=20,
        topMargin=20,
        bottomMargin=20,
    )

    title_style = ParagraphStyle(
        "TitleStyle",
        fontName=font_name,
        fontSize=12,
        leading=16,
        spaceAfter=4,
    )
    sub_style = ParagraphStyle(
        "SubStyle",
        fontName=font_name,
        fontSize=8.5,
        leading=12,
        spaceAfter=8,
        textColor=colors.HexColor("#334155"),
    )
    cell_style = ParagraphStyle(
        "CellStyle",
        fontName=font_name,
        fontSize=7.5,
        leading=9,
    )

    title_p = Paragraph(
        f"1週間スケジュール（{student_id}）：{days[0].strftime('%m/%d')}（月）〜 {days[-1].strftime('%m/%d')}（日）",
        title_style,
    )
    subj_text = " / ".join(f"{k}:{v}分" for k, v in subject_totals.items())
    summary_p = Paragraph(
        f"週間合計：{week_total}分" + (f" ｜ 教科別：{subj_text}" if subj_text else ""),
        sub_style,
    )

    total_minutes = max(interval_minutes, (end_hour - start_hour) * 60)
    num_slots = total_minutes // interval_minutes

    tasks_by_date: dict[date, list[dict]] = {d: [] for d in days}
    for t in tasks:
        try:
            d_val = date.fromisoformat(t["due_date"])
        except Exception:
            continue
        if d_val in tasks_by_date:
            tasks_by_date[d_val].append(t)

    slot_entries: dict[tuple[int, int], list[dict]] = {}
    for d_idx, d in enumerate(days):
        for t in tasks_by_date.get(d, []):
            hh, mm = parse_start_hm(t.get("start_time") or DEFAULT_TASK_START_STR)
            start_m = (hh * 60 + mm) - (start_hour * 60)
            dur = get_task_duration_minutes(t)
            end_m = start_m + dur
            if end_m <= 0 or start_m >= total_minutes:
                continue
            vis_start = max(0, start_m)
            slot_idx = min(num_slots - 1, vis_start // interval_minutes)
            slot_entries.setdefault((slot_idx, d_idx), []).append(t)

    header_row = ["時間"] + [f"{d.strftime('%m/%d')}({WEEKDAY_LABELS[d.weekday()]})" for d in days]
    table_data: list[list] = [header_row]

    style_cmds = [
        ("FONTNAME", (0, 0), (-1, -1), font_name),
        ("FONTSIZE", (0, 0), (-1, 0), 8.5),
        ("FONTSIZE", (0, 1), (0, -1), 7.5),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e2e8f0")),
        ("BACKGROUND", (0, 1), (0, -2), colors.HexColor("#f8fafc")),
        ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#f1f5f9")),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#94a3b8")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ALIGN", (0, 0), (0, -1), "CENTER"),
        ("ALIGN", (1, 0), (-1, 0), "CENTER"),
        ("ALIGN", (1, -1), (-1, -1), "CENTER"),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ("LEFTPADDING", (0, 0), (-1, -1), 3),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3),
    ]

    for i in range(num_slots):
        slot_dt = datetime(2000, 1, 1, start_hour, 0) + timedelta(minutes=i * interval_minutes)
        row: list = [slot_dt.strftime("%H:%M")]
        for d_idx in range(7):
            entries = slot_entries.get((i, d_idx), [])
            if not entries:
                row.append("")
            else:
                lines = []
                for t in entries:
                    hh, mm = parse_start_hm(t.get("start_time") or DEFAULT_TASK_START_STR)
                    dur = get_task_duration_minutes(t)
                    subj = t.get("subject") or "その他"
                    done_mark = "[完了] " if t.get("is_completed") else ""
                    lines.append(f"{done_mark}[{subj}] {t.get('title') or ''} ({hh:02d}:{mm:02d} / {dur}分)")
                row.append(Paragraph("<br/>".join(lines), cell_style))
                if any(t.get("is_completed") for t in entries):
                    style_cmds.append(
                        ("BACKGROUND", (d_idx + 1, i + 1), (d_idx + 1, i + 1), colors.HexColor("#dcfce7"))
                    )
                else:
                    style_cmds.append(
                        ("BACKGROUND", (d_idx + 1, i + 1), (d_idx + 1, i + 1), colors.HexColor("#eff6ff"))
                    )
        table_data.append(row)

    total_row = ["1日計"] + [f"{daily_totals.get(d, 0)}分" for d in days]
    table_data.append(total_row)

    avail_w = page_size[0] - 40
    time_w = 48
    day_w = (avail_w - time_w) / 7.0
    avail_h = page_size[1] - 95
    row_h = max(12.0, avail_h / max(1, len(table_data)))

    tbl = Table(
        table_data,
        colWidths=[time_w] + [day_w] * 7,
        rowHeights=[18] + [row_h] * (len(table_data) - 2) + [18],
    )
    tbl.setStyle(TableStyle(style_cmds))

    doc.build([title_p, summary_p, tbl])
    return buffer.getvalue()


def render_weekly_calendar_html(
    days: list[date],
    tasks: list[dict],
    daily_totals: dict[date, int],
    start_hour: int = DEFAULT_START_HOUR,
    end_hour: int = DEFAULT_END_HOUR,
    interval_minutes: int = 60,
) -> str:
    """
    横：日にち（月〜日の7日間）、縦：時間（1時間ごと / 30分ごと / 15分ごと）のスケジュールHTMLを生成する。
    各日付列の下部にその日の合計時間を表示する。
    """
    interval_minutes = interval_minutes if interval_minutes in (60, 30, 15) else 60
    slot_px = SLOT_HEIGHT_PX[interval_minutes]
    total_minutes = max(interval_minutes, (end_hour - start_hour) * 60)
    num_slots = total_minutes // interval_minutes
    body_height_px = num_slots * slot_px
    px_per_min = slot_px / float(interval_minutes)

    tasks_by_date: dict[date, list[dict]] = {d: [] for d in days}
    for t in tasks:
        try:
            d_val = date.fromisoformat(t["due_date"])
        except Exception:
            continue
        if d_val in tasks_by_date:
            tasks_by_date[d_val].append(t)

    time_axis_items = []
    for i in range(num_slots):
        top_px = i * slot_px
        slot_dt = datetime(2000, 1, 1, start_hour, 0) + timedelta(minutes=i * interval_minutes)
        font_size = "12px" if interval_minutes == 60 else "11px"
        border_style = "1px solid #cbd5e1" if slot_dt.minute == 0 else "1px dashed #e2e8f0"
        time_axis_items.append(
            f'<div style="position:absolute; top:{top_px}px; left:0; right:0; '
            f'height:{slot_px}px; border-top:{border_style}; '
            f'padding:2px 6px; font-size:{font_size}; color:#475569; background:#f8fafc; box-sizing:border-box;">'
            f'{slot_dt.strftime("%H:%M")}</div>'
        )
    time_axis_html = (
        f'<div style="position:relative; width:68px; min-width:68px; '
        f'height:{body_height_px}px; border-right:1px solid #cbd5e1; background:#f8fafc;">'
        f'{"".join(time_axis_items)}</div>'
    )

    day_cols_html = []
    for d in days:
        header_label = f"{d.strftime('%m/%d')}({WEEKDAY_LABELS[d.weekday()]})"
        day_mins = daily_totals.get(d, 0)
        footer_label = f"合計: {format_minutes_label(day_mins)}"

        grid_lines = []
        for i in range(num_slots):
            top_px = i * slot_px
            slot_dt = datetime(2000, 1, 1, start_hour, 0) + timedelta(minutes=i * interval_minutes)
            line_style = "1px solid #e2e8f0" if slot_dt.minute == 0 else "1px dashed #f1f5f9"
            grid_lines.append(
                f'<div style="position:absolute; top:{top_px}px; left:0; right:0; '
                f'height:{slot_px}px; border-top:{line_style}; box-sizing:border-box;"></div>'
            )

        event_blocks = []
        day_tasks = sorted(
            tasks_by_date.get(d, []),
            key=lambda x: parse_start_hm(x.get("start_time") or DEFAULT_TASK_START_STR),
        )
        for t in day_tasks:
            hh, mm = parse_start_hm(t.get("start_time") or DEFAULT_TASK_START_STR)
            start_mins_from_origin = (hh * 60 + mm) - (start_hour * 60)
            duration = get_task_duration_minutes(t)
            end_mins_from_origin = start_mins_from_origin + duration

            vis_start = max(0, start_mins_from_origin)
            vis_end = min(total_minutes, end_mins_from_origin)
            if vis_end <= vis_start:
                continue

            top_px = vis_start * px_per_min
            height_px = max(18, (vis_end - vis_start) * px_per_min - 2)

            is_done = bool(t.get("is_completed"))
            subj = t.get("subject") or "その他"
            end_dt = datetime(2000, 1, 1, hh, mm) + timedelta(minutes=duration)
            time_range_str = f"{hh:02d}:{mm:02d}〜{end_dt.strftime('%H:%M')}"

            if is_done:
                bg = "#dcfce7"
                border = "#16a34a"
                color = "#14532d"
                done_mark = "✅ "
            else:
                bg = "#eff6ff"
                border = "#2563eb"
                color = "#1e3a8a"
                done_mark = ""

            title_esc = (
                str(t["title"])
                .replace("&", "&amp;")
                .replace("<", "&lt;")
                .replace(">", "&gt;")
            )

            event_blocks.append(
                f'<div style="position:absolute; top:{top_px:.1f}px; left:3px; right:3px; '
                f'height:{height_px:.1f}px; background:{bg}; border-left:4px solid {border}; '
                f'border-radius:6px; padding:3px 6px; box-sizing:border-box; overflow:hidden; '
                f'color:{color}; font-size:11.5px; line-height:1.2; box-shadow:0 1px 2px rgba(0,0,0,0.06);">'
                f'<div style="font-weight:700; white-space:nowrap; overflow:hidden; text-overflow:ellipsis;">'
                f'{done_mark}[{subj}] {title_esc}</div>'
                f'<div style="font-size:10.5px; opacity:0.9; white-space:nowrap; overflow:hidden; text-overflow:ellipsis;">'
                f'{time_range_str} ({duration}分)</div>'
                f'</div>'
            )

        day_cols_html.append(
            f'<div style="flex:1; min-width:130px; border-right:1px solid #e2e8f0; background:#ffffff; display:flex; flex-direction:column;">'
            f'<div style="height:34px; display:flex; align-items:center; justify-content:center; '
            f'font-weight:700; font-size:13px; color:#0f172a; background:#f1f5f9; '
            f'border-bottom:1px solid #cbd5e1;">{header_label}</div>'
            f'<div style="position:relative; height:{body_height_px}px;">'
            f'{"".join(grid_lines)}{"".join(event_blocks)}</div>'
            f'<div style="min-height:36px; padding:6px 6px; display:flex; align-items:center; justify-content:center; text-align:center; '
            f'font-weight:700; font-size:11.5px; color:#0f172a; background:#f8fafc; '
            f'border-top:1px solid #cbd5e1; box-sizing:border-box;">{footer_label}</div>'
            f'</div>'
        )

    top_left_corner = (
        '<div style="width:68px; min-width:68px; height:34px; background:#f1f5f9; '
        'border-bottom:1px solid #cbd5e1; border-right:1px solid #cbd5e1; '
        'display:flex; align-items:center; justify-content:center; font-size:12px; font-weight:700; color:#334155;">'
        '時間</div>'
    )
    bottom_left_corner = (
        '<div style="width:68px; min-width:68px; min-height:36px; background:#f8fafc; '
        'border-top:1px solid #cbd5e1; border-right:1px solid #cbd5e1; '
        'display:flex; align-items:center; justify-content:center; font-size:11px; font-weight:700; color:#475569; box-sizing:border-box;">'
        '1日計</div>'
    )

    return (
        '<div style="width:100%; overflow-x:auto; border:1px solid #cbd5e1; border-radius:10px; background:#fff;">'
        '<div style="display:flex; min-width:980px;">'
        f'<div style="display:flex; flex-direction:column;">{top_left_corner}{time_axis_html}{bottom_left_corner}</div>'
        f'<div style="display:flex; flex:1;">{"".join(day_cols_html)}</div>'
        '</div></div>'
    )


# --- 上部ヘッダー（生徒ID・表示スタイル切替） ---
top_col1, top_col2, top_col3 = st.columns([2, 2, 1])

with top_col1:
    student_id = st.text_input(
        "生徒ID",
        value=st.session_state.get("student_id", "s01"),
        help="本名ではなく、決められたIDを入力してください",
    ).strip()
    st.session_state["student_id"] = student_id

with top_col2:
    view_mode = st.radio(
        "表示スタイル",
        options=["週間スケジュール表（横:日 / 縦:時間）", "スマホ向け（1日縦リスト）"],
        horizontal=True,
    )

with top_col3:
    st.caption("現在の対象ID")
    st.markdown(f"**`{student_id or '未入力'}`**")

if not student_id:
    st.info("生徒IDを入力してください。")
    st.stop()

# --- 新しい予定を追加フォーム ---
with st.expander("➕ 新しい予定を追加", expanded=False):
    with st.form("add_task_form", clear_on_submit=True):
        title = st.text_input("予定・タスク名（例：英単語 50語、数学 問題集 p.20〜25）")
        c1, c2, c3, c4 = st.columns([1.2, 1.3, 1.2, 1.3])
        with c1:
            subject = st.selectbox("教科", SUBJECT_OPTIONS, index=0)
        with c2:
            target_date = st.date_input(
                "日付（1週間後以降も選択可能）",
                value=date.today(),
                help="今日から1週間後・2週間後など任意の日付を選べます",
            )
        with c3:
            start_time_val = st.time_input("開始時刻", value=DEFAULT_TASK_START_TIME, step=900)
        with c4:
            mins = st.number_input("所要時間（分）", min_value=15, max_value=1200, value=60, step=15)

        if st.form_submit_button("追加してスケジュールに反映", use_container_width=True):
            if title.strip():
                add_task(
                    student_id=student_id,
                    title=title,
                    minutes_needed=mins,
                    subject=subject,
                    due_date=target_date.isoformat(),
                    start_time=start_time_val.strftime("%H:%M"),
                )
                st.rerun()
            else:
                st.warning("予定・タスク名を入力してください。")

# --- タスク一覧（折りたたみ対応・完了・修正・削除） ---
if "editing_task_id" not in st.session_state:
    st.session_state["editing_task_id"] = None

tasks = list_tasks(student_id)
expander_label = f"📋 登録済みタスク（{len(tasks)}件・完了 / 修正 / 削除）"

with st.expander(expander_label, expanded=True):
    if not tasks:
        st.caption("登録されているタスクはまだありません。上の「➕ 新しい予定を追加」から入力してください。")
    else:
        for t in tasks:
            tid = t["id"]
            is_done = bool(t["is_completed"])
            duration = get_task_duration_minutes(t)
            subj = t.get("subject") or "その他"
            s_time = (t.get("start_time") or DEFAULT_TASK_START_STR).strip()

            card_class = "task-card-completed" if is_done else "task-card-pending"
            st.markdown(
                f'<div class="task-card-wrapper {card_class}">',
                unsafe_allow_html=True,
            )

            col_chk, col_info, col_edit, col_del = st.columns([0.9, 5.1, 1.3, 1.3])

            with col_chk:
                new_done = st.checkbox(
                    "完了",
                    value=is_done,
                    key=f"done_{student_id}_{tid}",
                )
                if new_done != is_done:
                    toggle_task_completed(student_id, tid, new_done)
                    st.rerun()

            with col_info:
                if is_done:
                    st.markdown(
                        f'<span class="subject-badge">{subj}</span>'
                        f'<s style="color:#065f46; font-weight:700;">{t["title"]}</s>'
                        f'<span class="done-badge">✓ 完了</span>',
                        unsafe_allow_html=True,
                    )
                else:
                    st.markdown(
                        f'<span class="subject-badge">{subj}</span>'
                        f'<strong style="color:#0f172a;">{t["title"]}</strong>',
                        unsafe_allow_html=True,
                    )
                st.caption(
                    f"日付: {t['due_date']} ｜ 開始時刻: {s_time} ｜ 所要時間: {duration}分"
                )

            with col_edit:
                is_editing = st.session_state.get("editing_task_id") == tid
                btn_label = "閉じる" if is_editing else "✏️ 修正"
                if st.button(btn_label, key=f"edit_btn_{student_id}_{tid}", use_container_width=True):
                    st.session_state["editing_task_id"] = None if is_editing else tid
                    st.rerun()

            with col_del:
                if st.button("削除", key=f"del_btn_{student_id}_{tid}", use_container_width=True):
                    if st.session_state.get("editing_task_id") == tid:
                        st.session_state["editing_task_id"] = None
                    delete_task(student_id, tid)
                    st.rerun()

            if st.session_state.get("editing_task_id") == tid:
                hh, mm = parse_start_hm(s_time)
                try:
                    cur_due = date.fromisoformat(t["due_date"])
                except Exception:
                    cur_due = date.today()
                subj_idx = SUBJECT_OPTIONS.index(subj) if subj in SUBJECT_OPTIONS else len(SUBJECT_OPTIONS) - 1

                with st.form(f"edit_task_form_{student_id}_{tid}"):
                    st.markdown("**タスク内容の修正**")
                    e_title = st.text_input("予定・タスク名", value=str(t["title"]), key=f"e_title_{tid}")
                    ec1, ec2, ec3, ec4 = st.columns([1.2, 1.3, 1.2, 1.3])
                    with ec1:
                        e_subj = st.selectbox("教科", SUBJECT_OPTIONS, index=subj_idx, key=f"e_subj_{tid}")
                    with ec2:
                        e_date = st.date_input("日付", value=cur_due, key=f"e_date_{tid}")
                    with ec3:
                        e_start = st.time_input("開始時刻", value=time(hh, mm), step=900, key=f"e_start_{tid}")
                    with ec4:
                        e_mins = st.number_input(
                            "所要時間（分）",
                            min_value=15,
                            max_value=1200,
                            value=duration,
                            step=15,
                            key=f"e_mins_{tid}",
                        )

                    save_col, cancel_col = st.columns([2, 1])
                    with save_col:
                        if st.form_submit_button("修正を保存", use_container_width=True):
                            if e_title.strip():
                                ok = save_task_edits(
                                    student_id=student_id,
                                    task_id=tid,
                                    title=e_title.strip(),
                                    subject=e_subj,
                                    due_date=e_date.isoformat(),
                                    start_time_str=e_start.strftime("%H:%M"),
                                    minutes_needed=int(e_mins),
                                )
                                if ok:
                                    st.session_state["editing_task_id"] = None
                                    st.rerun()
                                else:
                                    st.error("修正の保存に失敗しました。")
                            else:
                                st.warning("予定・タスク名を入力してください。")
                    with cancel_col:
                        if st.form_submit_button("キャンセル", use_container_width=True):
                            st.session_state["editing_task_id"] = None
                            st.rerun()

            st.markdown("</div>", unsafe_allow_html=True)

st.divider()

# --- 月曜始まりの1週間スケジュール（← / 今週 / → ボタンで前後移動） ---
if "week_offset" not in st.session_state:
    st.session_state["week_offset"] = 0

base_monday = get_monday_of_week(date.today())
week_monday = base_monday + timedelta(weeks=int(st.session_state["week_offset"]))
week_sunday = week_monday + timedelta(days=6)
days_7 = [week_monday + timedelta(days=i) for i in range(7)]

if st.session_state["week_offset"] == 0:
    week_title_tag = "今週"
elif st.session_state["week_offset"] == 1:
    week_title_tag = "来週"
elif st.session_state["week_offset"] == -1:
    week_title_tag = "前週"
else:
    week_title_tag = f"{st.session_state['week_offset']:+d}週目"

week_total_mins, daily_totals, subject_totals = calculate_week_totals(days_7, tasks)

st.subheader("🗓️ 1週間スケジュール（月曜始まり ／ 横:日にち・縦:時間）")
st.caption("🟦 未完了の予定 ｜ 🟩 完了した予定（完了しても時間割に残り、1つのブロックで表示されます）")

nav_prev, nav_now, nav_next, nav_label, nav_pdf = st.columns([1, 1, 1, 3, 2])
with nav_prev:
    if st.button("← 前の週", use_container_width=True):
        st.session_state["week_offset"] -= 1
        st.rerun()
with nav_now:
    if st.button("今週", use_container_width=True):
        st.session_state["week_offset"] = 0
        st.rerun()
with nav_next:
    if st.button("次の週 →", use_container_width=True):
        st.session_state["week_offset"] += 1
        st.rerun()
with nav_label:
    st.markdown(
        f"**{week_title_tag}：{week_monday.strftime('%m/%d')}（月）〜 {week_sunday.strftime('%m/%d')}（日）**"
    )

# --- 1週間の合計勉強時間 & 教科ごとの合計時間 ---
st.markdown('<div class="summary-card">', unsafe_allow_html=True)
sum_col1, sum_col2 = st.columns([1.3, 2.7])
with sum_col1:
    st.metric(
        label=f"{week_title_tag}の合計勉強時間",
        value=format_minutes_label(week_total_mins),
    )
with sum_col2:
    st.markdown("**📚 教科ごとの合計時間（この週）**")
    if not subject_totals:
        st.caption("この週に登録されている予定はありません。")
    else:
        chips_html = "".join(
            f'<span class="subject-chip">{subj}：{format_minutes_label(mins)}</span>'
            for subj, mins in subject_totals.items()
        )
        st.markdown(f"<div>{chips_html}</div>", unsafe_allow_html=True)
st.markdown("</div>", unsafe_allow_html=True)

opt_col1, opt_col2, opt_col3 = st.columns(3)
with opt_col1:
    start_hour = st.selectbox(
        "スケジュール開始時刻",
        START_HOUR_OPTIONS,
        index=START_HOUR_OPTIONS.index(DEFAULT_START_HOUR),
    )
with opt_col2:
    end_hour = st.selectbox(
        "スケジュール終了時刻",
        END_HOUR_OPTIONS,
        index=END_HOUR_OPTIONS.index(DEFAULT_END_HOUR),
    )
with opt_col3:
    selected_interval_label = st.selectbox(
        "表示間隔",
        list(INTERVAL_OPTIONS.keys()),
        index=0,
    )
    interval_minutes = INTERVAL_OPTIONS[selected_interval_label]

with nav_pdf:
    pdf_bytes = build_calendar_pdf_bytes(
        student_id=student_id,
        days=days_7,
        tasks=tasks,
        start_hour=start_hour,
        end_hour=end_hour,
        interval_minutes=interval_minutes,
    )
    st.download_button(
        label="📄 スケジュールをPDFでダウンロード",
        data=pdf_bytes,
        file_name=f"schedule_{student_id}_{week_monday.isoformat()}.pdf",
        mime="application/pdf",
        use_container_width=True,
    )

if end_hour <= start_hour:
    st.warning("スケジュール終了時刻は開始時刻より後の時刻を選んでください。")
else:
    if view_mode == "週間スケジュール表（横:日 / 縦:時間）":
        cal_html = render_weekly_calendar_html(
            days=days_7,
            tasks=tasks,
            daily_totals=daily_totals,
            start_hour=start_hour,
            end_hour=end_hour,
            interval_minutes=interval_minutes,
        )
        st.markdown(cal_html, unsafe_allow_html=True)
    else:
        selected_date = st.date_input(
            "確認する日を選ぶ（月〜日）",
            value=days_7[0],
            min_value=days_7[0],
            max_value=days_7[-1],
        )
        day_tasks = sorted(
            [t for t in tasks if t.get("due_date") == selected_date.isoformat()],
            key=lambda x: parse_start_hm(x.get("start_time") or DEFAULT_TASK_START_STR),
        )
        day_label = f"{selected_date.strftime('%m/%d')}（{WEEKDAY_LABELS[selected_date.weekday()]}）"

        with st.container(border=True):
            st.markdown(f"### 📌 {day_label} の予定（合計：{format_minutes_label(daily_totals.get(selected_date, 0))}）")
            if not day_tasks:
                st.caption("この日に登録された予定はありません。")
            else:
                for t in day_tasks:
                    hh, mm = parse_start_hm(t.get("start_time") or DEFAULT_TASK_START_STR)
                    duration = get_task_duration_minutes(t)
                    end_dt = datetime(2000, 1, 1, hh, mm) + timedelta(minutes=duration)
                    time_range = f"{hh:02d}:{mm:02d}〜{end_dt.strftime('%H:%M')}"
                    subj = t.get("subject") or "その他"
                    is_done = bool(t.get("is_completed"))
                    prefix = "✅ [完了] " if is_done else ""
                    label = f"{prefix}[{subj}] {t['title']} ({duration}分)"

                    if is_done:
                        st.markdown(
                            f'<div style="background-color:#ecfdf5; border-left:4px solid #10b981; padding:6px 10px; border-radius:6px; margin-bottom:6px; color:#065f46;">'
                            f'<strong>{time_range}</strong>：{label}</div>',
                            unsafe_allow_html=True,
                        )
                    else:
                        st.markdown(
                            f'<div style="background-color:#eff6ff; border-left:4px solid #3b82f6; padding:6px 10px; border-radius:6px; margin-bottom:6px; color:#1e3a8a;">'
                            f'<strong>{time_range}</strong>：{label}</div>',
                            unsafe_allow_html=True,
                        )