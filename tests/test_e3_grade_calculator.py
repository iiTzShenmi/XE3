from __future__ import annotations

import json

import pytest

from agent.features.e3 import handler
from agent.features.e3.services.grade_calculator import calculate_grade_target
from agent.features.e3.services.grading_policy import grading_kinds, match_policy_category, parse_grading_policy


def _policy(text):
    return [(item["label"], item["weight"]) for item in parse_grading_policy(text)]


# ---- Reading the syllabus grading policy ----

@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "(1) Quiz: 15% (6 quizzes)\n(說明：擇優 5 次計分)\n(2) Attendance: 5%\n(3) Midterms: 40% ( Ch 1~3)\n(4) Final exam:40% (Ch 4~6)",
            [("Quiz", 15), ("Attendance", 5), ("Midterms", 40), ("Final exam", 40)],
        ),
        (
            "(1) 20% 報告\n書面報告一份。\n(2) 30% 作業、隨堂測驗\n合佔學期總分30%，預計每單項佔1%\n(3) 25% 期中考\n(4) 25% 期末考",
            [("報告", 20), ("作業、隨堂測驗", 30), ("期中考", 25), ("期末考", 25)],
        ),
        (
            "Midterm project (10%); Homework (20%); discussion &amp; reading (40%); final project (oral presentation) (30%)",
            [("Midterm project", 10), ("Homework", 20), ("discussion & reading", 40), ("final project", 30)],
        ),
        (
            "40%\t作業、隨堂測驗。每堂課都有作業。\n30%\t期中考。上機考。\n30%\t期末考。",
            [("作業、隨堂測驗", 40), ("期中考", 30), ("期末考", 30)],
        ),
        (
            "1) 期中考30%\u30002) 期末考30%\u30003) 出席/課堂表現 等20%\u30004) 作業20%\n★缺課 4 次不給學分",
            [("期中考", 30), ("期末考", 30), ("出席/課堂表現", 20), ("作業", 20)],
        ),
        ("隨堂測驗 10 ％；10 次小考\n作業 50 %\n期末考 40 %", [("隨堂測驗", 10), ("作業", 50), ("期末考", 40)]),
    ],
)
def test_grading_policy_formats(text, expected):
    assert _policy(text) == expected


def test_policy_written_in_two_languages_is_read_once():
    text = "評量：\n技能測驗：60%\n出席：40%\nAssessment:\nSkill test: 60%\nAttendance: 40%"
    assert _policy(text) == [("技能測驗", 60), ("出席", 40)]


@pytest.mark.parametrize(
    "text",
    [
        "以作業為主",
        "期中 30%\n期末 30%",  # adds up to 60%
        "出席率低於 80% 不及格\n期中 50%\n期末 50%",  # a rule, not a weight
        "考試（期中考兩次、期末考一次；各佔三分之一）",
        "",
        None,
    ],
)
def test_untrustworthy_policies_are_ignored(text):
    assert parse_grading_policy(text) == []


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("期中報告", {"midterm", "project"}),
        ("Midterms", {"midterm", "exam"}),
        ("Final Exam", {"final", "exam"}),
        ("第三次小考", {"quiz"}),
        ("參考書目", set()),
        ("Week3_HW", {"homework"}),
        ("Lab02", {"homework"}),
        ("出席次數", {"attendance"}),
    ],
)
def test_grading_kinds(text, expected):
    assert grading_kinds(text) == expected


@pytest.mark.parametrize(
    ("item_name", "expected_label"),
    [
        ("Homework 03", "作業、隨堂測驗"),
        ("Quiz 2", "作業、隨堂測驗"),
        ("Mid-term Exam", "期中考"),
        ("期末考 (12/24)", "期末考"),
        ("期中報告", "Midterm project"),
        ("期中加期末 總分", None),
        ("Chapter review", None),
    ],
)
def test_items_match_policy_categories(item_name, expected_label):
    categories = parse_grading_policy("作業、隨堂測驗 30%\nMidterm project 10%\n期中考 30%\n期末考 30%")
    index = match_policy_category(item_name, categories)
    assert (categories[index]["label"] if index is not None else None) == expected_label


# ---- Grade target calculation ----

def _row(name, score="-", weight="-", range_text="0–100", **extra):
    return {"item_name": name, "score": score, "weight": weight, "range": range_text, **extra}


def _payload(rows, grading_text=""):
    return {
        "_course_id": "1",
        "course_name": "Demo",
        "grades": {"grade_items": rows},
        "timetable": {"course_outline_data": {"description_normalized": {"crs_exam_score": grading_text}}},
    }


SYLLABUS = "作業 40%\n期中考 30%\n期末考 30%"
SYLLABUS_ROWS = [
    _row("HW1", score="80.00"),
    _row("HW2", score="100.00"),
    _row("Mid-term Exam", score="60.00"),
    _row("Bonus", score="3.00", range_text="0–3"),
    _row("Chapter review", score="90.00"),
    _row("依配分計算後得分", score="55.00", range_text="-"),
    _row("課程總分", score="55.00", is_calculated=True),
]


def test_syllabus_weights_are_used_when_e3_has_none():
    result = calculate_grade_target(_payload(SYLLABUS_ROWS, SYLLABUS), 80)
    assert result["ok"] and result["weight_basis"] == "syllabus"
    assert result["total_weight"] == pytest.approx(100)
    # HW1 and HW2 share 40%; the midterm is 30%; 0.8*20 + 1.0*20 + 0.6*30 = 54.
    assert result["earned_weighted"] == pytest.approx(54)
    assert result["pending_categories"] == ["期末考"]
    assert result["unmatched_items"] == ["Chapter review"]
    # 80 - 54 = 26 of the remaining 30 points.
    assert result["required_average"] == pytest.approx(26 / 30 * 100)
    assert [item["item_name"] for item in result["per_item_targets"]] == ["期末考（E3 尚未公布）"]


def test_e3_weights_win_over_the_syllabus():
    rows = [_row("期中考", score="50.00", weight="50.00 %", range_text="-"), _row("期末考", weight="50.00 %", range_text="-")]
    result = calculate_grade_target(_payload(rows, SYLLABUS), 60)
    assert result["weight_basis"] == "e3"
    assert result["earned_weighted"] == pytest.approx(25)
    assert result["required_average"] == pytest.approx(70)


def test_hidden_range_uses_maximum_in_the_name_or_100():
    rows = [
        _row("出席次數(最高5分)", score="5.00", weight="10.00 %", range_text="-"),
        _row("期末考", score="45.00", weight="90.00 %", range_text="-"),
    ]
    result = calculate_grade_target(_payload(rows), 60)
    assert result["earned_weighted"] == pytest.approx(10 + 0.45 * 90)


def test_pass_fail_items_are_skipped():
    rows = [_row("期中考門檻", score="通過", range_text="不通過–通過")]
    assert calculate_grade_target(_payload(rows), 60) == {
        "ok": False, "reason": "no_weight_data", "course_id": "1", "course_name": "Demo",
    }


def test_syllabus_alone_still_gives_an_estimate():
    result = calculate_grade_target(_payload([], SYLLABUS), 75)
    assert result["ok"] and result["pending_categories"] == ["作業", "期中考", "期末考"]
    assert result["required_average"] == pytest.approx(75)


def test_without_weights_or_syllabus_items_share_equally():
    rows = [_row("HW1", score="100.00"), _row("HW2")]
    result = calculate_grade_target(_payload(rows, "以作業為主"), 80)
    assert result["weight_basis"] == "assumed" and result["assumption_mode"] == "all_equal"
    assert result["required_average"] == pytest.approx(60)


def test_result_message_explains_the_syllabus_weights():
    result = calculate_grade_target(_payload(SYLLABUS_ROWS, SYLLABUS), 80)
    response = handler._format_grade_target_result(result, cache_status=None, line_user_id="discord:1")
    text = json.dumps(response, ensure_ascii=False)
    assert "依課綱的評分方式試算：作業 40%、期中考 30%、期末考 30%" in text
    assert "先當成尚未完成：期末考" in text
    assert "沒有算進去：Chapter review" in text
