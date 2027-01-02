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


# ---- Exam start time from the course's class periods (cos_time) ----

from agent.features.e3.utils.common import nycu_class_start, parse_nycu_class_times  # noqa: E402


@pytest.mark.parametrize(
    ("cos_time", "expected"),
    [
        ("R234-XX101[GF]", {3: ["2", "3", "4"]}),
        ("F56-XX102[GF],F56-YY305[YM]", {4: ["5", "6"]}),
        ("M34R2-XX115[GF]", {0: ["3", "4"], 3: ["2"]}),
        ("T678-CS-PC3[GF]", {1: ["6", "7", "8"]}),
        ("Wab-XX201[BA],Wn-XX201[BA]", {2: ["n", "a", "b"]}),
        ("Syz-XX[GF]", {5: ["y", "z"]}),
        ("M567-", {0: ["5", "6", "7"]}),
        ("", {}),
        (None, {}),
    ],
)
def test_parse_nycu_class_times(cos_time, expected):
    assert parse_nycu_class_times(cos_time) == expected


@pytest.mark.parametrize(
    ("cos_time", "weekday", "expected"),
    [
        ("R234-XX101[GF]", 3, (9, 0)),
        ("R234-XX101[GF]", 0, None),
        ("M34R2-XX115[GF]", 0, (10, 10)),
        ("Wab-XX201[BA],Wn-XX201[BA]", 2, (12, 20)),
        ("Fcd-XX[GF]", 4, (20, 30)),
        ("", 3, None),
    ],
)
def test_nycu_class_start(cos_time, weekday, expected):
    assert nycu_class_start(cos_time, weekday) == expected


def _exam_events(rows, cos_time):
    payload = {"course_outline_data": {"base_normalized": {"cos_time": cos_time}, "syllabus_normalized": rows}}
    return _syllabus_exam_events("1", "Demo", payload)


def _local_due(event):
    return datetime.fromisoformat(event["due_at"]).astimezone(TAIPEI_TZ).strftime("%Y-%m-%d %H:%M")


def test_exam_starts_at_first_class_period_that_day():
    rows = [{"class_date": "2026-10-29(四)", "class_data": "Midterm (Ch. 1~3)"}]
    events = _exam_events(rows, "R234-XX101[GF]")
    assert [_local_due(e) for e in events] == ["2026-10-29 09:00"]
    assert '"class_time": "09:00"' in events[0]["payload_json"]


def test_exam_on_other_campus_segment_uses_same_weekday():
    rows = [{"class_date": "2026-12-25(五)", "class_data": "期末考 Final Exam"}]
    assert [_local_due(e) for e in _exam_events(rows, "F56-XX102[GF],F56-YY305[YM]")] == ["2026-12-25 13:20"]


def test_topic_date_on_another_class_day_uses_that_days_period():
    # Course meets Monday 3-4 and Thursday 2; the topic moves the exam from Monday to Thursday.
    rows = [{"class_date": "2026-11-02(一)", "class_data": "期中考 11/5"}]
    assert [_local_due(e) for e in _exam_events(rows, "M34R2-XX115[GF]")] == ["2026-11-05 09:00"]


def test_exam_on_a_day_without_class_keeps_midnight():
    rows = [{"class_date": "2026-12-28(一)", "class_data": "期末考 1/4"}]
    events = _exam_events(rows, "R234-XX101[GF]")  # 2027-01-04 is a Monday, no class then
    assert [_local_due(e) for e in events] == ["2027-01-04 00:00"]
    assert '"class_time": null' in events[0]["payload_json"]


def test_missing_class_time_keeps_midnight():
    rows = [{"class_date": "2026-10-29(四)", "class_data": "Midterm"}]
    assert [_local_due(e) for e in _exam_events(rows, "")] == ["2026-10-29 00:00"]


def test_class_time_keeps_the_date_based_event_uid():
    # Events stored before class times existed must be updated in place, not duplicated.
    rows = [{"class_date": "2026-10-29(四)", "class_data": "Midterm"}]
    with_time = _exam_events(rows, "R234-XX101[GF]")
    without_time = _exam_events(rows, "")
    assert _local_due(with_time[0]) != _local_due(without_time[0])
    assert with_time[0]["event_uid"] == without_time[0]["event_uid"]
