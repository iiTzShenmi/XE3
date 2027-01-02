from __future__ import annotations

import re
from typing import Any

from ..utils.common import course_name_for_display
from .grading_policy import match_policy_category, parse_grading_policy

# Rows NYCU E3 adds to every gradebook; they are totals, not graded work, and are not always
# flagged as calculated.
E3_SUMMARY_ROW_NAMES = {"依配分計算後得分", "全班微調後分數", "個人微調分數", "課程總分"}
# Extra credit is added on top of the total, so it takes no share of the 100%.
EXTRA_CREDIT_PATTERNS = [r"bonus", r"加分", r"extra\s*credit"]
# When E3 hides an item's range, a maximum written in its name wins, e.g. "出席次數(最高5分)".
RANGE_IN_NAME_PATTERNS = [
    r"最高\s*(\d+(?:\.\d+)?)\s*分",
    r"滿分\s*(\d+(?:\.\d+)?)",
    r"(?:max|out of)\s*(\d+(?:\.\d+)?)",
]
DEFAULT_RANGE_MAX = 100.0


def _parse_float(value: Any) -> float | None:
    text = str(value or "").strip().replace(",", "")
    if not text or text == "-":
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _parse_weight_percent(value: Any) -> float | None:
    text = str(value or "").strip()
    if not text or text == "-":
        return None
    match = re.search(r"(-?\d+(?:\.\d+)?)", text.replace(",", ""))
    if not match:
        return None
    try:
        return float(match.group(1))
    except ValueError:
        return None


def _parse_range_max(value: Any) -> float | None:
    text = str(value or "").strip()
    if not text or text == "-":
        return None
    matches = re.findall(r"(-?\d+(?:\.\d+)?)", text.replace(",", ""))
    if not matches:
        return None
    try:
        numbers = [float(match) for match in matches]
    except ValueError:
        return None
    if not numbers:
        return None
    return max(numbers)


def _is_missing(value: Any) -> bool:
    return str(value or "").strip() in {"", "-"}


def _range_from_name(item_name: str) -> float | None:
    lowered = item_name.lower()
    for pattern in RANGE_IN_NAME_PATTERNS:
        match = re.search(pattern, lowered)
        if match:
            value = float(match.group(1))
            return value if value > 0 else None
    return None


def _grade_items_from_payload(payload: dict[str, Any]) -> list[dict[str, Any]]:
    grades_payload = (payload or {}).get("grades") or {}
    items = grades_payload.get("grade_items") if isinstance(grades_payload, dict) else None
    if not isinstance(items, list):
        return []

    parsed_items: list[dict[str, Any]] = []
    for row in items:
        if not isinstance(row, dict):
            continue
        if row.get("is_category") or row.get("is_calculated"):
            continue
        item_name = str(row.get("item_name") or "").strip()
        if item_name in E3_SUMMARY_ROW_NAMES:
            continue
        if any(re.search(pattern, item_name.lower()) for pattern in EXTRA_CREDIT_PATTERNS):
            continue
        if _is_missing(row.get("range")):
            range_max = _range_from_name(item_name) or DEFAULT_RANGE_MAX
        else:
            range_max = _parse_range_max(row.get("range"))  # None for pass/fail ranges
        if range_max is None or range_max <= 0:
            continue
        score = _parse_float(row.get("score"))
        weight = _parse_weight_percent(row.get("weight"))
        parsed_items.append(
            {
                "item_name": item_name or "未命名項目",
                "weight": weight,
                "range_max": range_max,
                "score": score,
                "weight_source": "explicit" if weight is not None else "assumed",
            }
        )
    return parsed_items


def _assign_missing_weights(items: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    explicit_items = [dict(item) for item in items if item.get("weight") is not None]
    missing_items = [dict(item) for item in items if item.get("weight") is None]

    explicit_weight_total = sum(float(item["weight"]) for item in explicit_items)
    if not missing_items:
        return explicit_items, {
            "explicit_weight_total": explicit_weight_total,
            "assumed_weight_count": 0,
            "assumed_weight_each": None,
            "assumption_mode": "explicit_only",
        }

    remaining_weight = 100.0 - explicit_weight_total
    if explicit_weight_total < 0 or remaining_weight < 0:
        return [], {
            "explicit_weight_total": explicit_weight_total,
            "assumed_weight_count": len(missing_items),
            "assumed_weight_each": None,
            "assumption_mode": "invalid_overweight",
        }

    assumed_each = remaining_weight / len(missing_items)
    assigned_items = explicit_items
    for item in missing_items:
        item["weight"] = assumed_each
        assigned_items.append(item)

    assumption_mode = "all_equal" if explicit_weight_total == 0 else "remaining_equal"
    return assigned_items, {
        "explicit_weight_total": explicit_weight_total,
        "assumed_weight_count": len(missing_items),
        "assumed_weight_each": assumed_each,
        "assumption_mode": assumption_mode,
    }


def _grading_policy_text(payload: dict[str, Any]) -> str:
    timetable = (payload or {}).get("timetable") or {}
    outline = timetable.get("course_outline_data") if isinstance(timetable, dict) else None
    if not isinstance(outline, dict):
        return ""
    for key in ("description_normalized", "description"):
        description = outline.get(key)
        if isinstance(description, dict) and description.get("crs_exam_score"):
            return str(description["crs_exam_score"])
    return ""


def _assign_policy_weights(
    items: list[dict[str, Any]], categories: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Share each syllabus category's weight equally among the E3 items that belong to it.

    A category with no E3 item yet becomes one pending item worth its whole weight; E3 items
    that fit no category are left out and reported.
    """
    members: list[list[dict[str, Any]]] = [[] for _ in categories]
    unmatched = []
    for item in items:
        index = match_policy_category(item["item_name"], categories)
        if index is None:
            unmatched.append(item["item_name"])
        else:
            members[index].append(dict(item))

    weighted: list[dict[str, Any]] = []
    summary = []
    pending = []
    for category, group in zip(categories, members):
        summary.append({"label": category["label"], "weight": category["weight"], "item_count": len(group)})
        if not group:
            pending.append(category["label"])
            weighted.append(
                {
                    "item_name": f"{category['label']}（E3 尚未公布）",
                    "weight": category["weight"],
                    "range_max": DEFAULT_RANGE_MAX,
                    "score": None,
                    "weight_source": "syllabus_pending",
                }
            )
            continue
        share = category["weight"] / len(group)
        for item in group:
            item["weight"] = share
            item["weight_source"] = "syllabus"
            weighted.append(item)

    return weighted, {
        "weight_basis": "syllabus",
        "policy_categories": summary,
        "pending_categories": pending,
        "unmatched_items": unmatched,
        "explicit_weight_total": 0.0,
        "assumed_weight_count": 0,
        "assumed_weight_each": None,
        "assumption_mode": "syllabus",
    }


def calculate_grade_target(payload: dict[str, Any], target_grade: float) -> dict[str, Any]:
    grade_items = _grade_items_from_payload(payload)
    course_id = str((payload or {}).get("_course_id") or "").strip()
    course_name = course_name_for_display((payload or {}).get("course_name") or (payload or {}).get("_folder_name") or "")

    # Weights the teacher set in E3 come first; then the syllabus; then an equal split.
    policy = [] if any(item["weight"] is not None for item in grade_items) else parse_grading_policy(_grading_policy_text(payload))

    if not grade_items and not policy:
        return {
            "ok": False,
            "reason": "no_weight_data",
            "course_id": course_id,
            "course_name": course_name,
        }

    if policy:
        weighted_items, weight_meta = _assign_policy_weights(grade_items, policy)
    else:
        weighted_items, weight_meta = _assign_missing_weights(grade_items)
        weight_meta["weight_basis"] = "e3" if weight_meta["explicit_weight_total"] > 0 else "assumed"
    if not weighted_items:
        return {
            "ok": False,
            "reason": "invalid_weight_data",
            "course_id": course_id,
            "course_name": course_name,
            **weight_meta,
        }

    total_weight = sum(float(item["weight"]) for item in weighted_items)
    completed_items = [item for item in weighted_items if item["score"] is not None]
    remaining_items = [item for item in weighted_items if item["score"] is None]

    earned_weighted = 0.0
    completed_weight = 0.0
    for item in completed_items:
        earned_weighted += float(item["score"]) / float(item["range_max"]) * float(item["weight"])
        completed_weight += float(item["weight"])

    remaining_weight = max(0.0, total_weight - completed_weight)
    target_weighted = (float(target_grade) / 100.0) * total_weight
    required_weighted = target_weighted - earned_weighted

    if remaining_weight <= 0:
        return {
            "ok": True,
            "course_id": course_id,
            "course_name": course_name,
            "target_grade": float(target_grade),
            "total_weight": total_weight,
            "earned_weighted": earned_weighted,
            "completed_weight": completed_weight,
            "remaining_weight": remaining_weight,
            "required_weighted": required_weighted,
            "required_average": None,
            "remaining_items": remaining_items,
            "status": "complete",
            **weight_meta,
        }

    required_average = required_weighted / remaining_weight * 100.0
    per_item_targets = []
    for item in remaining_items:
        needed_score = max(0.0, required_average) / 100.0 * float(item["range_max"])
        per_item_targets.append(
            {
                "item_name": item["item_name"],
                "weight": item["weight"],
                "range_max": item["range_max"],
                "needed_score": needed_score,
            }
        )

    status = "reachable"
    if required_average <= 0:
        status = "already_reached"
    elif required_average > 100:
        status = "impossible"

    return {
        "ok": True,
        "course_id": course_id,
        "course_name": course_name,
        "target_grade": float(target_grade),
        "total_weight": total_weight,
        "earned_weighted": earned_weighted,
        "completed_weight": completed_weight,
        "remaining_weight": remaining_weight,
        "required_weighted": required_weighted,
        "required_average": required_average,
        "remaining_items": remaining_items,
        "per_item_targets": per_item_targets,
        "weighted_item_count": len(weighted_items),
        "status": status,
        **weight_meta,
    }
