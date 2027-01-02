"""Synthetic Moodle and timetable pages, with all HTTP calls stubbed."""
import json
from unittest.mock import Mock

from agent.features.e3.scraper.fetch_data import __fetch_course_outline as outline
from agent.features.e3.scraper.fetch_data import __fetch_timetable as timetable
from agent.features.e3.services.events import _syllabus_exam_events


def test_outline_preserves_section_text(tmp_path, monkeypatch):
    monkeypatch.setattr(outline, "ensure_course_folder", lambda *_: tmp_path)
    session = Mock()
    session.get.return_value = Mock(url="https://example.invalid/course/view.php?id=42", text="""
        <section id="region-main">
          <h3 class="sectionname">Midterm</h3><div class="summary">Exam on 11/04</div>
          <ul><li class="activity modtype_quiz" id="module-7">
            <a class="aalink" href="/mod/quiz/view.php?id=7">Quiz 1</a>
          </li></ul>
        </section>
    """)
    assert outline.fetch_course_outline("42", "Demo", session, {})
    data = json.loads((tmp_path / "course_outline.json").read_text())
    assert data["outline_sections"][0]["title"] == "Midterm"
    assert data["sections"][0]["summary"] == "Exam on 11/04"
    assert "Quiz 1" in data["outline_sections"][0]["text"]
    assert "Exam on 11/04" in data["page_text"]
    assert "exam_candidates" not in data


def test_timetable_preserves_syllabus_and_exam_events(tmp_path, monkeypatch):
    monkeypatch.setattr(timetable, "ensure_course_folder", lambda *_: tmp_path)
    url = "https://timetable.nycu.edu.tw/?CrsNo=42"
    session = Mock()
    session.get.side_effect = [
        Mock(url="https://example.invalid/", text=f'<section id="region-main"><iframe src="{url}"></iframe></section>'),
        Mock(url=url, text="""
            <table id="tbl_object"><tr><td><span name="col_outline">Final exam</span></td></tr></table>
            <table id="tbl_extra"><tr><td>Quiz</td></tr></table>
        """),
    ]
    rows = [
        {"class_date": "2026-11-04", "class_data": "期中考及報告"},
        {"class_date": "2026-11-11", "class_data": "期中考（檢討）"},
    ]
    session.post.side_effect = [
        Mock(text="<div>Outline</div>"),
        Mock(**{"json.return_value": {"cos_cname": "Demo"}}),
        Mock(**{"json.return_value": {"crs_exam_score": "Exam 50%"}}),
        Mock(**{"json.return_value": rows}),
        Mock(**{"json.return_value": []}),
    ]
    assert timetable.fetch_timetable("42", "Demo", session, {})
    data = json.loads((tmp_path / "timetable.json").read_text())
    assert data["course_outline_data"]["syllabus_normalized"] == rows
    assert data["timetable_data"]["course_info"]["outline"] == "Final exam"
    assert data["timetable_data"]["tables"]["tbl_extra"] == [["Quiz"]]
    event, = _syllabus_exam_events("42", "Demo", data)
    assert event["title"] == "課綱考試｜期中考及報告"
    assert "exam_candidates" not in data
