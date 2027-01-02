from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from agent.features.e3 import handler
from agent.features.e3.data.course_runtime import course_outline_summary
from agent.features.e3.services.events import _syllabus_exam_events
from agent.features.e3.utils.common import is_syllabus_exam_topic


TAIPEI_TZ = timezone(timedelta(hours=8))


@pytest.mark.parametrize(
    "topic",
    [
        "期中考 Midterm Exam",
        "期末考週",
        "隨堂小考 Quiz 2",
        "Midterm",
        "Final Exam",
        "期中考（範圍 ch1-5，考前複習請看講義）",
    ],
)
def test_exam_topics_are_detected(topic):
    assert is_syllabus_exam_topic(topic)


@pytest.mark.parametrize(
    "topic",
    [
        "期中考檢討 Midterm review",
        "期末報告 Final presentation",
        "Final project demo",
        "Chapter 3/4 講解，隨堂測驗卷討論",
        "Quiz 1 準備：閱讀 Ch.2",
        "作業二 HW2 due",
        "Examples of recursion",
        "",
    ],
)
def test_non_exam_topics_are_ignored(topic):
    assert not is_syllabus_exam_topic(topic)


def _exam_dates(rows):
    events = _syllabus_exam_events("1", "Demo", {"course_outline_data": {"syllabus": rows}})
    return [
        datetime.fromisoformat(event["due_at"]).astimezone(TAIPEI_TZ).date().isoformat()
        for event in events
    ]


@pytest.mark.parametrize(("topic", "is_exam"), [
    ("期中考", True),
    ("期中考（含報告）", True),
    ("期中考及報告", True),
    ("期末考與口頭報告", True),
    ("期中考（考前複習請看講義）", True),
    ("期中考檢討", False),
    ("期中考（檢討）", False),
    ("期末考（複習）", False),
    ("期末報告", False),
    ("期中考檢討及報告", False),
    ("Midterm (Review)", False),
    ("期中考（檢討）、隨堂小考", True),
])
def test_exam_decision_matches_events_and_course_views(topic, is_exam):
    rows = [{"class_date": "2026-11-04", "class_data": topic}]
    payload = {"timetable": {"course_outline_data": {"syllabus": rows}}}
    assert is_syllabus_exam_topic(topic) is is_exam
    assert bool(_exam_dates(rows)) is is_exam
    for summarize in (course_outline_summary, handler._course_outline_summary):
        assert bool(summarize(payload)["exam_lines"]) is is_exam


def test_only_real_exam_rows_become_events():
    rows = [
        {"class_date": "2026-11-04", "class_data": "期中考 Midterm Exam"},
        {"class_date": "2026-11-11", "class_data": "期中考檢討 Midterm review"},
        {"class_date": "2026-12-30", "class_data": "期末報告 Final presentation"},
        {"class_date": "2026-09-23", "class_data": "Quiz 1 準備：閱讀 Ch.2"},
    ]
    assert _exam_dates(rows) == ["2026-11-04"]


def test_topic_date_near_class_date_is_used():
    rows = [{"class_date": "2026-11-02", "class_data": "期中考 11/5（週四晚上）"}]
    assert _exam_dates(rows) == ["2026-11-05"]


def test_chapter_number_is_not_mistaken_for_a_date():
    rows = [{"class_date": "2026-10-07", "class_data": "Ch. 3/4 與隨堂小考"}]
    assert _exam_dates(rows) == ["2026-10-07"]


def test_topic_date_across_new_year():
    rows = [{"class_date": "2026-12-28", "class_data": "期末考 1/4"}]
    assert _exam_dates(rows) == ["2027-01-04"]


def test_course_summary_lists_only_real_exams():
    payload = {
        "timetable": {
            "course_outline_data": {
                "syllabus": [
                    {"class_date": "2026-11-04", "class_data": "期中考 Midterm Exam"},
                    {"class_date": "2026-11-11", "class_data": "期中考檢討"},
                    {"class_date": "2026-12-30", "class_data": "期末報告"},
                ]
            }
        }
    }
    summary = course_outline_summary(payload)
    assert len(summary["exam_lines"]) == 1
    assert summary["exam_lines"][0].startswith("2026-11-04")
