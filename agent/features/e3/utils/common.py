import re
from datetime import datetime, timedelta, timezone
from typing import Any


# Words that mark a syllabus row as an exam. Bare 期中/期末/final are not enough:
# they also appear in 期中報告, 期末專題, final project.
SYLLABUS_EXAM_PATTERNS = [
    r"期中考",
    r"期末考",
    r"小考",
    r"隨堂考",
    r"考試",
    r"測驗",
    r"\bmid-?term\b",
    r"\bfinal exam\b",
    r"\bexam\b",
    r"\bquiz\b",
    r"\bsmall test\b",
]
# Words that turn an exam mention into something else: a review, a report, preparation, etc.
SYLLABUS_EXAM_EXCLUDE_PATTERNS = [
    r"檢討",
    r"報告",
    r"準備",
    r"講解",
    r"複習",
    r"說明",
    r"解答",
    r"發回",
    r"公布",
    r"討論",
    r"專題",
    r"\breview\b",
    r"\bpresentation\b",
    r"\bproject\b",
    r"\breport\b",
    r"\bsolution",
    r"\bdiscussion\b",
    r"\bprep",
]
_SYLLABUS_SEGMENT_SPLIT = r"[，,；;。:：/|、\n()（）\[\]【】]+"
_REVIEW_LABEL = re.compile(r"[(（\[【]\s*(檢討|複習|review)\s*[)）\]】]")
_ADDITIONAL_REPORT = re.compile(r"(?:以及|及|與|和)\s*(?:口頭|書面|分組)?報告\s*$")

# NYCU timetable codes such as "R234-SC151[GF]" (Thursday, periods 2-4, room, campus).
# Day letters and period order follow the NYCU Portal's own schedule view
# ("_MTWRFSU".indexOf(day), "_yz1234n56789abcd".indexOf(period)), and the start times are
# the row labels of that view.
NYCU_DAY_CODES = "MTWRFSU"  # Monday .. Sunday, matching datetime.weekday()
NYCU_PERIOD_START_TIMES = {
    "y": "06:00", "z": "07:00", "1": "08:00", "2": "09:00",
    "3": "10:10", "4": "11:10", "n": "12:20", "5": "13:20",
    "6": "14:20", "7": "15:30", "8": "16:30", "9": "17:30",
    "a": "18:30", "b": "19:30", "c": "20:30", "d": "21:30",
}
_NYCU_PERIOD_ORDER = "".join(NYCU_PERIOD_START_TIMES)
_NYCU_DAY_PERIODS = re.compile(rf"([{NYCU_DAY_CODES}])([{_NYCU_PERIOD_ORDER}]+)")


def parse_nycu_class_times(cos_time: Any) -> dict[int, list[str]]:
    """Map weekday (Monday=0) to its period codes, earliest first.

    "F56-AB102[GF],F56-YT305[YM]" -> {4: ["5", "6"]}; "M34R2-EC115[GF]" -> {0: ["3", "4"], 3: ["2"]}.
    Only the part before the first "-" of each comma-separated segment is a time; room codes
    may contain "-" too (e.g. "T678-CS-PC3[GF]").
    """
    result: dict[int, list[str]] = {}
    for segment in str(cos_time or "").split(","):
        time_part = segment.strip().split("-", 1)[0]
        for day, periods in _NYCU_DAY_PERIODS.findall(time_part):
            slots = result.setdefault(NYCU_DAY_CODES.index(day), [])
            for period in periods:
                if period not in slots:
                    slots.append(period)
    for slots in result.values():
        slots.sort(key=_NYCU_PERIOD_ORDER.index)
    return result


def nycu_class_start(cos_time: Any, weekday: int) -> tuple[int, int] | None:
    """Return (hour, minute) when the course's first period starts on that weekday, if it meets."""
    periods = parse_nycu_class_times(cos_time).get(weekday)
    if not periods:
        return None
    hour, minute = NYCU_PERIOD_START_TIMES[periods[0]].split(":")
    return int(hour), int(minute)


def is_syllabus_exam_topic(topic: Any) -> bool:
    """Return True when a syllabus row describes an exam itself.

    The topic is split into short segments; an exam word counts only in a segment
    with no exclude word, so "期中考（考前複習請看講義）" is an exam but
    "期中考檢討" is not.
    """
    text = re.sub(r"\s+", " ", str(topic or "")).strip().lower()
    if not text:
        return False
    # Attach a short review label to the preceding exam. Longer study notes
    # such as （考前複習請看講義） stay separate from the exam title.
    text = _REVIEW_LABEL.sub(r" \1，", text)
    for segment in re.split(_SYLLABUS_SEGMENT_SPLIT, text):
        if not any(re.search(pattern, segment) for pattern in SYLLABUS_EXAM_PATTERNS):
            continue
        # A separate report can share the date. Keep any review words before it.
        segment = _ADDITIONAL_REPORT.sub("", segment)
        if any(re.search(pattern, segment) for pattern in SYLLABUS_EXAM_EXCLUDE_PATTERNS):
            continue
        return True
    return False


def matches_course_keyword(course_label: str, keyword: str) -> bool:
    if not keyword:
        return True
    left = re.sub(r"\s+", "", str(course_label or "")).lower()
    right = re.sub(r"\s+", "", str(keyword or "")).lower()
    return right in left


def normalize_title_token(text: Any) -> str:
    return re.sub(r"\s+", " ", str(text or "").strip()).casefold()


def assignment_items(payload: dict[str, Any] | None) -> list[Any]:
    assignments = (payload or {}).get("assignments") or {}
    if isinstance(assignments, dict):
        items = assignments.get("assignments") or []
        return items if isinstance(items, list) else []
    if isinstance(assignments, list):
        return assignments
    return []


def is_assignment_completed(item: Any) -> bool:
    if not isinstance(item, dict):
        return False
    if item.get("is_completed") is True:
        return True
    category = str(item.get("category") or "").strip().lower()
    if category == "submitted":
        return True
    submitted_files = item.get("submitted_files") or []
    return bool(submitted_files)


def current_semester_tag(now: datetime | None = None) -> str:
    taipei_tz = timezone(timedelta(hours=8))
    now = now or datetime.now(taipei_tz)
    year = now.year
    month = now.month

    if month >= 9:
        roc_year = year - 1911
        term = "上"
    elif month == 1:
        roc_year = year - 1912
        term = "上"
    elif 2 <= month <= 6:
        roc_year = year - 1912
        term = "下"
    else:
        roc_year = year - 1911
        term = "上"

    return f"{roc_year}{term}"


def extract_semester_tag(display_name: str | None) -> str | None:
    match = re.match(r"^[\s【\[]*(\d{2,3}[上下])", (display_name or "").strip())
    return match.group(1) if match else None


def strip_semester_prefix(display_name: str | None) -> str:
    cleaned = re.sub(r"^[\s【\[]*\d{2,3}[上下][】\]]?", "", (display_name or "").strip())
    cleaned = cleaned.replace("_", " ")
    return re.sub(r"\s+", " ", cleaned).strip()


def course_name_for_display(course_name: str | None) -> str:
    text = strip_semester_prefix(course_name) if course_name else "-"
    matches = list(re.finditer(r"[\u4e00-\u9fff]", text))
    if matches:
        end = matches[-1].end()
        while end < len(text) and text[end] in ")）】] ":
            end += 1
        text = text[:end]
    text = re.sub(r"\s+", " ", text).strip(" -_|,")
    return text or "-"


def shorten_course_name(course_name: str | None, max_len: int = 28) -> str:
    text = course_name_for_display(course_name)
    if len(text) <= max_len:
        return text
    return text[: max_len - 1].rstrip() + "…"


def shorten_title(title: str | None, max_len: int = 32) -> str:
    text = re.sub(r"\s+", " ", (title or "").strip())
    if len(text) <= max_len:
        return text
    return text[: max_len - 1].rstrip() + "…"


def is_meaningful_grade(score: Any) -> bool:
    text = str(score or "").strip()
    return bool(text) and text != "-"


def normalize_due_at(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None

    taipei_tz = timezone(timedelta(hours=8))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=taipei_tz)
    else:
        dt = dt.astimezone(taipei_tz)
    return dt


def parse_due_at_sort_key(value: Any) -> datetime:
    raw = str(value or "").strip()
    if not raw:
        return datetime.max.replace(tzinfo=timezone.utc)
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return datetime.max.replace(tzinfo=timezone.utc)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone(timedelta(hours=8))).astimezone(timezone.utc)
    return dt.astimezone(timezone.utc)


def is_discord_user_key(user_key: Any) -> bool:
    return str(user_key or "").startswith("discord:")


def discord_bold(text: Any, user_key: Any = None) -> str:
    raw = str(text or "").strip()
    if not raw:
        return ""
    return f"**{raw}**" if is_discord_user_key(user_key) else raw


def discord_relative_due_tag(value: Any, user_key: Any = None) -> str:
    if not is_discord_user_key(user_key):
        return ""
    dt = normalize_due_at(value)
    if dt is None:
        return ""
    return f" <t:{int(dt.timestamp())}:R>"


def discord_full_due_tag(value: Any, user_key: Any = None) -> str:
    if not is_discord_user_key(user_key):
        return ""
    dt = normalize_due_at(value)
    if dt is None:
        return ""
    return f"<t:{int(dt.timestamp())}:F>"


def format_due_at_for_display(value: Any, user_key: Any = None) -> str:
    if not value:
        return "N/A"

    dt = normalize_due_at(value)
    if dt is None:
        return str(value)

    if is_discord_user_key(user_key):
        return f"{discord_full_due_tag(value, user_key)} · {discord_relative_due_tag(value, user_key).strip()}"

    weekdays = ["一", "二", "三", "四", "五", "六", "日"]
    return dt.strftime("%m/%d") + f" ({weekdays[dt.weekday()]}) " + dt.strftime("%H:%M") + discord_relative_due_tag(value, user_key)


def format_due_at_full(value: Any, user_key: Any = None) -> str:
    if not value:
        return "N/A"
    dt = normalize_due_at(value)
    if dt is None:
        return str(value)
    if is_discord_user_key(user_key):
        return f"{discord_full_due_tag(value, user_key)} · {discord_relative_due_tag(value, user_key).strip()}"
    return dt.strftime("%Y/%m/%d %H:%M") + discord_relative_due_tag(value, user_key)


def format_event_type_label(event_type: str) -> str:
    mapping = {
        "calendar": "行事曆",
        "homework": "作業",
        "exam": "考試",
    }
    return mapping.get(event_type, event_type)
