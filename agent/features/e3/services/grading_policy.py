"""Read a course's grading policy from the free-text syllabus field (crs_exam_score).

Teachers write it in many ways, e.g. "Midterms: 40%", "25% 期中考", "Midterm project (10%)",
"1) 期中考30%　2) 期末考30%", sometimes once in Chinese and once in English. Only lines with
a single percentage are read; the result is trusted only when the weights add up to about 100%.
"""

from __future__ import annotations

import html
import re
from typing import Any

# A policy is trusted only when its weights add up to this range (percent).
POLICY_TOTAL_MIN = 95.0
POLICY_TOTAL_MAX = 105.0
# The same policy written twice (Chinese, then English) adds up to about 200%.
BILINGUAL_TOTAL_MIN = 190.0
BILINGUAL_TOTAL_MAX = 210.0

# Kinds of graded work, found by keywords in a policy label or an E3 grade item name.
# "midterm" and "final" only say when; the other kinds say what.
GRADING_KIND_PATTERNS: dict[str, list[str]] = {
    "midterm": [r"期中", r"mid[\s\-]?terms?"],
    "final": [r"期末", r"(?<![a-z])finals?(?![a-z])"],
    "exam": [r"(?<![小參思])考(?!量|慮|察|核|勤)", r"(?<![a-z])exams?(?![a-z])", r"(?<![a-z])examination"],
    "quiz": [r"小考", r"測驗", r"quiz", r"(?<![a-z])tests?(?![a-z])"],
    "homework": [
        r"作業", r"homework", r"(?<![a-z])hw", r"assignment", r"(?<![a-z])labs?(?![a-z])",
        r"上機(?!考)", r"演練", r"習題", r"練習", r"exercise",
    ],
    "project": [r"專題", r"project", r"報告", r"report", r"presentation", r"簡報", r"心得"],
    "attendance": [r"出席", r"點名", r"attendance", r"缺席", r"缺課"],
    "participation": [r"表現", r"participation", r"discussion", r"討論", r"performance"],
}
TIMING_KINDS = frozenset({"midterm", "final"})
# A label that only says "Midterms" or "期末" means that exam.
DEFAULT_KIND_FOR_TIMING = "exam"

_PERCENT = r"(\d+(?:\.\d+)?)\s*%"
_ENUMERATION_START = r"^\s*[\(（]?\d{1,2}[\)）.、]\s*"
_ENUMERATION_SPLIT = r"\s+(?=[\(（]?\d{1,2}[\)）]\s*\D)"
_LABEL_END = r"[。(（，,]"
_LABEL_TRIM = " \t:：-–—、。；;等佔占"


def grading_kinds(text: Any) -> frozenset[str]:
    """Return the kinds a label or item name mentions; a bare "midterm" also counts as an exam."""
    lowered = str(text or "").lower()
    kinds = {
        kind
        for kind, patterns in GRADING_KIND_PATTERNS.items()
        if any(re.search(pattern, lowered) for pattern in patterns)
    }
    if kinds and kinds <= TIMING_KINDS:
        kinds.add(DEFAULT_KIND_FOR_TIMING)
    return frozenset(kinds)


def _segments(text: str) -> list[str]:
    normalized = html.unescape(text).replace("％", "%").replace("\u3000", " ").replace("\t", " ")
    pieces = []
    for line in re.split(r"\r?\n", normalized):
        for part in re.split(r"[；;]", line):
            pieces.extend(re.split(_ENUMERATION_SPLIT, part))
    return [piece.strip() for piece in pieces if piece.strip()]


def _label(segment: str) -> str:
    text = re.sub(_ENUMERATION_START, "", segment)
    text = re.sub(r"[\(（]?\s*" + _PERCENT + r"\s*[\)）]?", " ", text)
    text = re.split(_LABEL_END, text, maxsplit=1)[0]
    return re.sub(r"\s+", " ", text).strip(_LABEL_TRIM).strip()


def _drop_bilingual_copy(categories: list[dict[str, Any]]) -> list[dict[str, Any]]:
    total = sum(item["weight"] for item in categories)
    if not BILINGUAL_TOTAL_MIN <= total <= BILINGUAL_TOTAL_MAX:
        return categories
    running = 0.0
    for index, item in enumerate(categories[:-1]):
        running += item["weight"]
        if POLICY_TOTAL_MIN <= running <= POLICY_TOTAL_MAX and POLICY_TOTAL_MIN <= total - running <= POLICY_TOTAL_MAX:
            return categories[: index + 1]
    return categories


def parse_grading_policy(text: Any) -> list[dict[str, Any]]:
    """Return [{"label", "weight", "kinds"}], or [] when the text has no trustworthy weights."""
    categories: list[dict[str, Any]] = []
    for segment in _segments(str(text or "")):
        percents = re.findall(_PERCENT, segment)
        if len(percents) != 1:
            continue
        weight = float(percents[0])
        label = _label(segment)
        if not label or not 0 < weight <= 100:
            continue
        categories.append({"label": label, "weight": weight, "kinds": grading_kinds(label)})

    categories = _drop_bilingual_copy(categories)
    total = sum(item["weight"] for item in categories)
    if not POLICY_TOTAL_MIN <= total <= POLICY_TOTAL_MAX:
        return []
    return categories


def _split_kinds(kinds: frozenset[str]) -> tuple[frozenset[str], frozenset[str]]:
    return kinds & TIMING_KINDS, kinds - TIMING_KINDS


def match_policy_category(item_name: Any, categories: list[dict[str, Any]]) -> int | None:
    """Return the index of the category an E3 grade item belongs to, or None.

    The timing must agree ("期中報告" never joins "期末報告" or plain "作業"), and at least one
    kind of work must be shared. Among several, the category with the most shared kinds wins,
    then the more specific one, then the first.
    """
    item_timing, item_work = _split_kinds(grading_kinds(item_name))
    if not item_work:
        return None
    best: tuple[int, int, int] | None = None
    best_index = None
    for index, category in enumerate(categories):
        timing, work = _split_kinds(category["kinds"])
        if timing != item_timing:
            continue
        shared = len(work & item_work)
        if not shared:
            continue
        rank = (shared, -len(work), -index)
        if best is None or rank > best:
            best, best_index = rank, index
    return best_index
