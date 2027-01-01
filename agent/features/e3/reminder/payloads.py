from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from agent.features.weather.data.city_data import CITY_COORDINATES
from agent.features.weather.services.weather_api import get_weather
from agent.features.e3.views.payloads import attach_message_meta, line_response

DEFAULT_LOOKAHEAD_HOURS = 36
DEFAULT_SCHEDULE = ["09:00", "21:00"]
# Hours before a deadline at which a countdown alert can be sent.
# Users pick any subset of COUNTDOWN_HOUR_OPTIONS; DEFAULT_COUNTDOWN_HOURS applies until they do.
COUNTDOWN_HOUR_OPTIONS = [24, 12, 6, 3, 2, 1]
DEFAULT_COUNTDOWN_HOURS = [24, 2]
# Notification types a user can mute. Stored as the muted list, so a type added later starts on.
NOTIFICATION_TYPE_LABELS = {
    "new_homework": "新作業開放",
    "grade": "成績公布",
    "syllabus_exam": "課綱預定考試",
}
NOTIFICATION_TYPE_ALIASES = {
    "new_homework": "new_homework",
    "homework": "new_homework",
    "hw": "new_homework",
    "新作業": "new_homework",
    "作業": "new_homework",
    "grade": "grade",
    "grades": "grade",
    "成績": "grade",
    "syllabus_exam": "syllabus_exam",
    "syllabus": "syllabus_exam",
    "課綱": "syllabus_exam",
    "課綱考試": "syllabus_exam",
}
SYLLABUS_EXAM_SOURCE = "course_outline_syllabus"
DEFAULT_BRIEFING_LOCATION = "新竹市東區"
DEFAULT_BRIEFING_COORD_KEY = "新竹市"


def taipei_now() -> datetime:
    return datetime.now(timezone(timedelta(hours=8)))


def row_value(row: Any, key: str, default: Any = None) -> Any:
    if row is None:
        return default
    if isinstance(row, dict):
        value = row.get(key, default)
    else:
        try:
            value = row[key]
        except (KeyError, IndexError, TypeError):
            return default
    return default if value is None else value


def load_schedule(row: Any) -> list[str]:
    raw = row_value(row, "schedule_json")
    if not raw:
        return list(DEFAULT_SCHEDULE)
    try:
        parsed = json.loads(str(raw))
    except json.JSONDecodeError:
        return list(DEFAULT_SCHEDULE)
    if not isinstance(parsed, list):
        return list(DEFAULT_SCHEDULE)
    normalized = []
    for value in parsed:
        slot = str(value or "").strip()
        if slot and slot not in normalized:
            normalized.append(slot)
    return normalized or list(DEFAULT_SCHEDULE)


def normalize_countdown_hours(values: Any) -> list[int]:
    """Keep only supported countdown hours, sorted from earliest alert to latest."""
    if not isinstance(values, (list, tuple, set)):
        return []
    selected = set()
    for value in values:
        try:
            hours = int(str(value).strip())
        except (TypeError, ValueError):
            continue
        if hours in COUNTDOWN_HOUR_OPTIONS:
            selected.add(hours)
    return sorted(selected, reverse=True)


def load_countdown_hours(row: Any) -> list[int]:
    """Return the user's countdown hours; an empty list means countdown alerts are off."""
    raw = row_value(row, "countdown_json")
    if raw is None or str(raw).strip() == "":
        return list(DEFAULT_COUNTDOWN_HOURS)
    try:
        parsed = json.loads(str(raw))
    except json.JSONDecodeError:
        return list(DEFAULT_COUNTDOWN_HOURS)
    if not isinstance(parsed, list):
        return list(DEFAULT_COUNTDOWN_HOURS)
    return normalize_countdown_hours(parsed)


def load_muted_notifications(row: Any) -> list[str]:
    """Return the notification types this user muted; an empty list means everything is on."""
    raw = row_value(row, "muted_notifications_json")
    if raw is None or str(raw).strip() == "":
        return []
    try:
        parsed = json.loads(str(raw))
    except json.JSONDecodeError:
        return []
    if not isinstance(parsed, list):
        return []
    return [key for key in NOTIFICATION_TYPE_LABELS if key in parsed]


def notification_enabled(row: Any, notification_type: str) -> bool:
    return notification_type not in load_muted_notifications(row)


def enabled_notification_types(muted: list[str]) -> list[str]:
    return [key for key in NOTIFICATION_TYPE_LABELS if key not in muted]


def format_notification_types(enabled: list[str]) -> str:
    if not enabled:
        return "全部關閉"
    return "、".join(NOTIFICATION_TYPE_LABELS[key] for key in enabled if key in NOTIFICATION_TYPE_LABELS)


def is_syllabus_exam_row(row: Any) -> bool:
    raw = row_value(row, "payload_json")
    if not raw:
        return False
    try:
        payload = json.loads(str(raw))
    except (TypeError, json.JSONDecodeError):
        return False
    return isinstance(payload, dict) and str(payload.get("source") or "").strip().lower() == SYLLABUS_EXAM_SOURCE


def format_countdown_hours(hours: list[int]) -> str:
    if not hours:
        return "關閉"
    return " / ".join(f"{value} 小時" for value in hours) + "前"


def format_due_label(value: Any) -> str:
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return str(value)
    taipei_tz = timezone(timedelta(hours=8))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=taipei_tz)
    else:
        dt = dt.astimezone(taipei_tz)
    weekdays = ["一", "二", "三", "四", "五", "六", "日"]
    return dt.strftime("%m/%d") + f" ({weekdays[dt.weekday()]}) " + dt.strftime("%H:%M")


def is_discord_target(user_key: str | None) -> bool:
    return str(user_key or "").startswith("discord:")


def discord_due_label(value: Any, user_key: str | None) -> str:
    if not is_discord_target(user_key):
        return format_due_label(value)
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return str(value)
    taipei_tz = timezone(timedelta(hours=8))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=taipei_tz)
    else:
        dt = dt.astimezone(taipei_tz)
    ts = int(dt.timestamp())
    return f"<t:{ts}:F> · <t:{ts}:R>"


def course_name_for_display(text: Any) -> str:
    text = str(text or "").strip().replace("_", " ")
    matches = list(re.finditer(r"[\u4e00-\u9fff]", text))
    if matches:
        end = matches[-1].end()
        while end < len(text) and text[end] in ")）】] ":
            end += 1
        text = text[:end]
    return text.strip(" -_|,") or "-"


def count_event_types(rows: list[Any]) -> dict[str, int]:
    counts = {"homework": 0, "exam": 0, "calendar": 0}
    for row in rows:
        event_type = str(row_value(row, "event_type", "") or "").strip()
        if event_type in counts:
            counts[event_type] += 1
    return counts


def _event_payload(row: Any) -> dict[str, Any]:
    raw = row_value(row, "payload_json", "")
    if isinstance(raw, dict):
        return raw
    try:
        parsed = json.loads(str(raw or ""))
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _teacher_attachments(rows: list[Any]) -> list[dict[str, str]]:
    entries: list[dict[str, str]] = []
    seen_urls: set[str] = set()
    for row in rows:
        if str(row_value(row, "event_type", "")).strip() != "homework":
            continue
        payload = _event_payload(row)
        course_name = course_name_for_display(row_value(row, "course_name") or row_value(row, "course_id") or "-")
        homework_title = str(row_value(row, "title", "作業") or "作業").strip()
        for item in payload.get("attachments") or []:
            if not isinstance(item, dict):
                continue
            source_url = str(item.get("url") or "").strip()
            if not source_url or source_url in seen_urls:
                continue
            seen_urls.add(source_url)
            entries.append(
                {
                    "name": str(item.get("name") or "作業附件").strip(),
                    "url": source_url,
                    "course_name": course_name,
                    "homework_title": homework_title,
                }
            )
    return entries


def _attachment_names_line(row: Any) -> str | None:
    names = [entry["name"] for entry in _teacher_attachments([row])]
    if not names:
        return None
    preview = "、".join(names[:3])
    if len(names) > 3:
        preview += f"，另有 {len(names) - 3} 個"
    return f"📎 老師附件：{preview}"


def _with_attachment_buttons(text: str, rows: list[Any], user_key: str | None) -> Any:
    if not is_discord_target(user_key):
        return text
    attachments = _teacher_attachments(rows)
    if not attachments:
        return text

    lines = str(text or "").splitlines()
    title = (lines[0] if lines else "⏰ XE3 提醒").replace("**", "").strip()
    body = "\n".join(lines[1:]).strip() or "有一項作業需要留意。"
    buttons = []
    for attachment in attachments[:5]:
        filename = attachment["name"]
        buttons.append(
            {
                "type": "button",
                "style": "secondary",
                "height": "sm",
                "action": {
                    "type": "uri",
                    "label": f"📎 {filename}"[:80],
                    "uri": attachment["url"],
                    "xe3_meta": {
                        "selector_kind": "file",
                        "entry_kind": "file",
                        "file_role_label": "老師附件",
                        "item_title": filename,
                        "course_name": attachment["course_name"],
                        "option_label": f"📎 老師附件｜{filename}",
                        "option_description": f"{attachment['homework_title']}｜老師附件",
                        "direct_download": True,
                        "reminder_attachment": True,
                    },
                },
            }
        )

    bubble = {
        "type": "bubble",
        "size": "kilo",
        "header": {
            "type": "box",
            "layout": "vertical",
            "backgroundColor": "#D97706",
            "paddingAll": "12px",
            "contents": [{"type": "text", "text": title, "color": "#FFFFFF", "weight": "bold", "wrap": True}],
        },
        "body": {
            "type": "box",
            "layout": "vertical",
            "contents": [{"type": "text", "text": body, "wrap": True, "size": "sm"}],
        },
        "footer": {
            "type": "box",
            "layout": "vertical",
            "spacing": "sm",
            "contents": buttons,
        },
    }
    message = attach_message_meta(
        {"type": "flex", "altText": title, "contents": bubble},
        reminder_attachment=True,
    )
    return line_response(text, messages=[message], meta={"reminder_attachment": True})


def briefing_weather_line() -> str | None:
    coordinates = CITY_COORDINATES.get(DEFAULT_BRIEFING_COORD_KEY)
    if not coordinates:
        return None
    lat, lon = coordinates
    try:
        weather = get_weather(lat, lon)
    except Exception:
        return None
    return (
        f"🌤️ {DEFAULT_BRIEFING_LOCATION}｜"
        f"{weather['temperature']}°C"
        f"｜體感 {weather['apparent_temperature']}°C"
        f"｜降雨 {weather['precipitation_probability']}%"
    )


def morning_brief_lines(rows: list[Any]) -> list[str]:
    now = taipei_now()
    today = now.date()
    counts = count_event_types(rows)
    today_rows = []
    for row in rows:
        try:
            dt = datetime.fromisoformat(str(row_value(row, "due_at", "")).replace("Z", "+00:00"))
        except ValueError:
            continue
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        else:
            dt = dt.astimezone(timezone.utc)
        if dt.astimezone(timezone(timedelta(hours=8))).date() == today:
            today_rows.append(row)

    lines = ["早安，XE3 已經幫你整理好今天的行程。"]
    weather_line = briefing_weather_line()
    if weather_line:
        lines.append(weather_line)
    summary_bits = []
    if counts["homework"]:
        summary_bits.append(f"{counts['homework']} 項作業")
    if counts["exam"]:
        summary_bits.append(f"{counts['exam']} 場考試")
    if counts["calendar"]:
        summary_bits.append(f"{counts['calendar']} 項行事曆事件")
    if summary_bits:
        lines.append("目前追蹤：" + "、".join(summary_bits) + "。")
    if today_rows:
        lines.append(f"今天共有 {len(today_rows)} 項事件截止。")
        first_row = min(today_rows, key=lambda row: str(row_value(row, "due_at", "") or ""))
        course_name = course_name_for_display(row_value(first_row, "course_name") or row_value(first_row, "course_id") or "-")
        lines.append(f"最近一項：{format_due_label(row_value(first_row, 'due_at'))}｜{course_name}｜{row_value(first_row, 'title', '-')}")
    else:
        lines.append("今天目前沒有截止事件。")
    return lines


def format_digest(rows: list[Any], slot_text: str, user_key: str | None = None) -> str:
    lines = [f"⏰ **E3 提醒 {slot_text}**" if is_discord_target(user_key) else f"⏰ E3 提醒 {slot_text}"]
    if slot_text == "09:00":
        lines.extend(morning_brief_lines(rows))
        lines.append("")
    homework_rows = [row for row in rows if str(row_value(row, "event_type", "")) == "homework"]
    other_rows = [row for row in rows if str(row_value(row, "event_type", "")) != "homework"]

    sections = []
    if homework_rows:
        sections.append(("🟠 **尚未繳交作業**", "尚未繳交作業：", homework_rows))
    if other_rows:
        sections.append(("🔴 **接下來 36 小時內的其他事件**", "未來 36 小時內的其他事件：", other_rows))

    item_index = 0
    for discord_title, plain_title, section_rows in sections:
        lines.append("━━━━━━━━━━━━" if is_discord_target(user_key) else "")
        lines.append(discord_title if is_discord_target(user_key) else plain_title)
        lines.append("━━━━━━━━━━━━" if is_discord_target(user_key) else "")
        lines.append("")
        for row in section_rows:
            item_index += 1
            course_name = course_name_for_display(row_value(row, "course_name") or row_value(row, "course_id") or "-")
            label = {"exam": "🧪", "homework": "📝", "calendar": "🗓️"}.get(row_value(row, "event_type"), "📌")
            due_label = discord_due_label(row_value(row, "due_at"), user_key)
            if is_discord_target(user_key):
                lines.append(f"{label} **{course_name}**")
                lines.append(f"• {row_value(row, 'title', '-')}")
                lines.append(f"• 截止：{due_label}")
                attachment_line = _attachment_names_line(row)
                if attachment_line:
                    lines.append(f"• {attachment_line}")
            else:
                lines.append(f"{item_index}. {due_label} {label} {course_name}")
                lines.append(f"   {row_value(row, 'title', '-')}")
            lines.append("")
    while lines and lines[-1] == "":
        lines.pop()
    return "\n".join(lines)


def build_digest_payload(rows: list[Any], slot_text: str, user_key: str | None = None) -> Any:
    if not rows:
        return None
    text = format_digest(rows, slot_text, user_key=user_key)
    return _with_attachment_buttons(text, rows, user_key)


def build_empty_digest_payload(slot_text: str, user_key: str | None = None) -> str:
    if is_discord_target(user_key):
        lines = [f"⏰ **E3 提醒 {slot_text}**"]
        if slot_text == "09:00":
            weather_line = briefing_weather_line()
            lines.append("早安，XE3 先幫你看過了，目前沒有未繳作業或 36 小時內的截止事件。")
            if weather_line:
                lines.append(weather_line)
            lines.append("")
            lines.append("🎉 **今天暫時沒有作業或考試壓線，先安心過你的早上。**")
        else:
            lines.append("🎉 **今晚沒有未繳作業或考試壓線，可以安心休息。**")
        return "\n".join(lines)
    if slot_text == "09:00":
        return "⏰ E3 提醒 09:00\n目前沒有未繳作業或 36 小時內的截止事件，今天先安心。"
    return "⏰ E3 提醒 21:00\n目前沒有未繳作業或 36 小時內的截止事件，今晚可以安心休息。"


def format_new_homework_payload(row: Any, user_key: str | None = None) -> Any:
    rows = list(row) if isinstance(row, (list, tuple)) else [row]
    rows = [item for item in rows if item is not None]
    if not rows:
        return ""
    if is_discord_target(user_key):
        lines = ["🆕 **新作業開放**"]
        for item in rows:
            course_name = course_name_for_display(row_value(item, "course_name") or row_value(item, "course_id") or "-")
            due_label = discord_due_label(row_value(item, "due_at"), user_key)
            title = str(row_value(item, "title", "作業") or "作業").strip()
            lines.extend(["━━━━━━━━━━━━", f"📝 **{title}**", f"📚 {course_name}", f"📅 截止：{due_label}"])
            attachment_line = _attachment_names_line(item)
            if attachment_line:
                lines.append(attachment_line)
        text = "\n".join(lines)
        text += "\n\n目前尚未繳交，我會在每日整理與截止前繼續提醒。"
        return _with_attachment_buttons(text, rows, user_key)

    lines = ["🆕 新作業開放"]
    for item in rows:
        course_name = course_name_for_display(row_value(item, "course_name") or row_value(item, "course_id") or "-")
        due_label = discord_due_label(row_value(item, "due_at"), user_key)
        title = str(row_value(item, "title", "作業") or "作業").strip()
        lines.extend([f"📝 {title}", f"📚 {course_name}", f"📅 截止：{due_label}", ""])
    lines.append("目前尚未繳交，我會繼續幫你追蹤。")
    return "\n".join(lines)


def format_countdown_payload(row: Any, hours_left: int, user_key: str | None = None) -> Any:
    course_name = course_name_for_display(row_value(row, "course_name") or row_value(row, "course_id") or "-")
    label = {"exam": "🧪", "homework": "📝", "calendar": "🗓️"}.get(row_value(row, "event_type"), "📌")
    due_label = discord_due_label(row_value(row, "due_at"), user_key)
    if is_discord_target(user_key):
        attachment_line = _attachment_names_line(row)
        text = (
            f"⚠️ **截止倒數：還剩 {hours_left} 小時**\n"
            f"{label} **{course_name}**\n"
            f"• {row_value(row, 'title', '-')}\n"
            f"• 截止：{due_label}"
        )
        if attachment_line:
            text += f"\n• {attachment_line}"
        return _with_attachment_buttons(text, [row], user_key)
    return f"⏰ E3 倒數提醒（{hours_left} 小時）\n{due_label} {label} {course_name}\n{row_value(row, 'title', '-')}"


def extract_grade_items(courses: Any) -> list[dict[str, str]]:
    items = []
    if not isinstance(courses, dict):
        return items
    for display_name, payload in courses.items():
        if not isinstance(payload, dict):
            continue
        grades = payload.get("grades") or {}
        if not isinstance(grades, dict):
            continue
        course_id = str(payload.get("_course_id") or "").strip()
        course_name = course_name_for_display(display_name)
        if isinstance(grades.get("grade_items"), list):
            for row in grades.get("grade_items") or []:
                if not isinstance(row, dict):
                    continue
                if row.get("is_category") or row.get("is_calculated"):
                    continue
                score_text = str(row.get("score") or "").strip()
                item_name = re.sub(r"\s+", " ", str(row.get("item_name") or "").replace("\u000b", " ")).strip()
                if not score_text or score_text == "-" or not item_name:
                    continue
                items.append({"course_id": course_id, "course_name": course_name, "item_name": item_name, "score": score_text})
            continue
        for item_name, score in grades.items():
            score_text = str(score or "").strip()
            if not score_text or score_text == "-":
                continue
            items.append({
                "course_id": course_id,
                "course_name": course_name,
                "item_name": str(item_name or "").replace("\u000b", " ").strip(),
                "score": score_text,
            })
    return items


def format_grade_payload(change: dict[str, str]) -> str:
    course_name = course_name_for_display(change["course_name"])
    score_line = f"{change['old_score']} → {change['score']}" if change.get("old_score") else change["score"]
    return "📊 **成績更新**\n" + f"**{course_name}**\n" + f"• {change['item_name']}\n" + f"• 分數：**{score_line}**"
