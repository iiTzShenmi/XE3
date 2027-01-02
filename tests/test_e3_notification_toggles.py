from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from agent.features.e3 import handler
from agent.features.e3.data import db
from agent.features.e3.reminder import worker
from agent.features.e3.reminder.payloads import load_muted_notifications
from agent.platforms.discord.components_v2 import validate_layout
from agent.platforms.discord.payload_sender import send_payload
from agent.platforms.discord.views import DiscordViewCallbacks, ReminderNotifySelect, notify_command_for_types


TAIPEI_TZ = timezone(timedelta(hours=8))
ALL_TYPES = ["new_homework", "grade", "syllabus_exam"]


class _Logger:
    def error(self, *_args, **_kwargs):
        return None

    def exception(self, *_args, **_kwargs):
        return None


async def _noop(*_args):
    return None


@pytest.fixture
def callbacks() -> DiscordViewCallbacks:
    return DiscordViewCallbacks(
        run_command=_noop,
        run_uri_action=_noop,
        run_test_reminder=_noop,
        run_login_modal=_noop,
        schedule_command_for_slots=lambda slots: "",
    )


@pytest.fixture
def temp_db(monkeypatch, tmp_path):
    monkeypatch.setenv("AGENT_DB_PATH", str(tmp_path / "agent.db"))
    monkeypatch.setattr(db._DB_LOCAL, "conn", None, raising=False)
    db.init_db()
    yield
    conn = getattr(db._DB_LOCAL, "conn", None)
    if conn is not None:
        conn.close()
    db._DB_LOCAL.conn = None


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (None, []),
        ("", []),
        ("oops", []),
        ('["grade"]', ["grade"]),
        ('["syllabus_exam", "unknown", "new_homework"]', ["new_homework", "syllabus_exam"]),
    ],
)
def test_load_muted_notifications(raw, expected):
    assert load_muted_notifications({"muted_notifications_json": raw}) == expected


@pytest.mark.parametrize(
    ("text", "muted_before", "expected"),
    [
        ("all", ["grade"], []),
        ("none", [], ALL_TYPES),
        ("grade off", [], ["grade"]),
        ("成績 關", ["syllabus_exam"], ["grade", "syllabus_exam"]),
        ("grade on", ["grade", "new_homework"], ["new_homework"]),
        ("new_homework,grade", [], ["syllabus_exam"]),
        ("課綱", [], ["new_homework", "grade"]),
        ("weather off", [], None),
        ("", [], None),
    ],
)
def test_parse_notify_choice(text, muted_before, expected):
    assert handler._parse_notify_choice(text.split(), muted_before) == expected


def test_muted_notifications_roundtrip_and_sync_targets(temp_db):
    now = "2026-10-01T00:00:00+00:00"
    with db.get_conn() as conn:
        for user_id in (1, 2):
            conn.execute(
                "INSERT INTO users (id, line_user_id, created_at, updated_at) VALUES (?, ?, ?, ?)",
                (user_id, f"discord:{user_id}", now, now),
            )
            conn.execute(
                "INSERT INTO e3_accounts (user_id, e3_account, encrypted_password, created_at, updated_at) "
                "VALUES (?, 'student', 'secret', ?, ?)",
                (user_id, now, now),
            )

    assert db.get_muted_notifications_json(1) is None
    db.update_muted_notifications(1, ["grade"])
    assert load_muted_notifications(db.get_reminder_prefs(1)) == ["grade"]
    assert json.loads(db.get_muted_notifications_json(1)) == ["grade"]

    targets = {row["user_id"]: row for row in db.list_sync_targets()}
    assert set(targets) == {1, 2}
    assert load_muted_notifications(targets[1]) == ["grade"]
    assert load_muted_notifications(targets[2]) == []


def _reminder_row(now, muted_json):
    return {
        "user_id": 1,
        "line_user_id": "discord:123",
        "login_status": "ok",
        "last_error": None,
        "account_updated_at": now.astimezone(timezone.utc).isoformat(),
        "schedule_json": '["09:00", "21:00"]',
        "countdown_json": "[2]",
        "muted_notifications_json": muted_json,
    }


def _event(now, uid, title, *, source=None, hours=2, event_type="exam"):
    return {
        "event_uid": uid,
        "event_type": event_type,
        "course_id": "course-1",
        "course_name": "測試課程",
        "title": title,
        "due_at": (now + timedelta(hours=hours)).astimezone(timezone.utc).isoformat(),
        "payload_json": json.dumps({"source": source} if source else {}),
    }


def _patch_worker(monkeypatch, now, row, events, new_homeworks=None):
    announced = []
    monkeypatch.setattr(worker, "taipei_now", lambda: now)
    monkeypatch.setattr(worker, "list_reminder_targets", lambda: [row])
    # The worker syncs before assignment reminders; keep tests offline.
    monkeypatch.setattr(worker, "sync_user_snapshot", lambda *a, **kw: ([], True))
    monkeypatch.setattr(worker, "process_periodic_syncs", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(worker, "process_due_upload_queue", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(worker, "notification_succeeded", lambda *_args, **_kwargs: False)
    monkeypatch.setattr(worker, "get_active_homework_events", lambda *_args, **_kwargs: [])
    monkeypatch.setattr(worker, "_load_pending_new_homeworks", lambda *_args, **_kwargs: list(new_homeworks or []))
    monkeypatch.setattr(worker, "mark_new_homework_announced", lambda _user, uid: announced.append(uid))
    monkeypatch.setattr(worker, "_build_assignment_completion_lookup", lambda *_args, **_kwargs: {})
    monkeypatch.setattr(worker, "log_notification", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(worker, "get_events_due_between", lambda *_args, **_kwargs: list(events))
    return announced


def _run(row_muted, events, new_homeworks=None, monkeypatch=None, hour=14):
    now = datetime(2026, 10, 1, hour, 0, tzinfo=TAIPEI_TZ)
    announced = _patch_worker(monkeypatch, now, _reminder_row(now, row_muted), events(now), new_homeworks)
    pushed = []
    worker.process_due_reminders(lambda _user, payload: pushed.append(str(payload)) or True, _Logger())
    return pushed, announced


def _two_exams(now):
    return [
        _event(now, "syllabus-1", "課綱考試｜期中考", source="course_outline_syllabus"),
        _event(now, "calendar-1", "小考 Quiz 3", source="calendar_upcoming"),
    ]


def test_syllabus_exam_countdown_sent_by_default(monkeypatch):
    pushed, _ = _run(None, _two_exams, monkeypatch=monkeypatch)
    assert len(pushed) == 2


def test_muted_syllabus_exam_skips_only_syllabus_countdown(monkeypatch):
    pushed, _ = _run('["syllabus_exam"]', _two_exams, monkeypatch=monkeypatch)
    assert len(pushed) == 1
    assert "小考 Quiz 3" in pushed[0]


def test_muted_syllabus_exam_is_left_out_of_digest(monkeypatch):
    pushed, _ = _run('["syllabus_exam"]', _two_exams, monkeypatch=monkeypatch, hour=9)
    digest = [payload for payload in pushed if "小考 Quiz 3" in payload and "截止倒數" not in payload]
    assert digest
    assert all("課綱考試" not in payload for payload in digest)


def test_muted_new_homework_is_retired_silently(monkeypatch):
    def no_events(_now):
        return []

    now = datetime(2026, 10, 1, 14, 0, tzinfo=TAIPEI_TZ)
    homework = _event(now, "hw-1", "Homework 4", hours=72, event_type="homework")
    pushed, announced = _run('["new_homework"]', no_events, [homework], monkeypatch=monkeypatch)
    assert pushed == []
    assert announced == ["hw-1"]


def _grade_result():
    return {
        "user_id": 1,
        "user_key": "discord:123",
        "grade_changes": [{"course_id": "c1", "course_name": "測試課程", "item_name": "Quiz 1", "score": "90"}],
    }


@pytest.mark.parametrize(("muted_json", "expected_pushes"), [(None, 1), ('["grade"]', 0), ('["new_homework"]', 1)])
def test_grade_push_follows_grade_switch(temp_db, monkeypatch, muted_json, expected_pushes):
    uid = db.upsert_user("discord:123")
    db.update_muted_notifications(uid, json.loads(muted_json or "[]"))
    monkeypatch.setattr(worker, "notification_succeeded", lambda *_args, **_kwargs: False)
    monkeypatch.setattr(worker, "log_notification", lambda *_args, **_kwargs: None)
    pushed = []
    result = dict(_grade_result(), user_id=uid)
    worker._push_grade_changes(result, lambda _user, payload: pushed.append(payload) or True, _Logger())
    assert len(pushed) == expected_pushes


def test_master_switch_keeps_sync_and_restores_preferences(temp_db, monkeypatch):
    key = "discord:123"
    uid = db.upsert_user(key)
    db.upsert_e3_account(uid, "demo", "fixture")
    db.update_reminder_schedule(uid, ["08:30"])
    db.update_reminder_countdown(uid, [6, 1])
    db.update_muted_notifications(uid, ["syllabus_exam"])
    before = db.get_reminder_prefs(uid)
    synced, pushed = [], []
    grade = _grade_result()["grade_changes"][0]
    monkeypatch.setattr(worker, "extract_grade_items", lambda _: [grade])

    def sync(rows, logger):
        assert [row["user_id"] for row in rows] == [uid]
        synced.append(uid)
        changes = worker.sync_grade_items(uid, {})
        return [dict(user_id=uid, user_key=key, ok=True, grade_changes=changes)]

    def push(user, payload):
        pushed.append(user)
        return True

    monkeypatch.setattr(worker, "_sync_rows_bounded", sync)
    monkeypatch.setattr(worker, "e3_sync_interval_minutes", lambda: 15)
    now = datetime.now(TAIPEI_TZ) + timedelta(hours=1)
    handler._handle_remind(["remind", "off"], key)
    assert list(db.list_reminder_targets()) == []
    worker.process_periodic_syncs(now, push, _Logger())
    assert synced == [uid] and pushed == []
    assert db.get_grade_items(uid)[0]["score"] == "90"
    assert not db.notification_succeeded(uid, "grade_posted", "c1|Quiz 1|90")

    handler._handle_remind(["remind", "on"], key)
    after = db.get_reminder_prefs(uid)
    for field in ("enabled", "schedule_json", "countdown_json", "muted_notifications_json"):
        assert after[field] == before[field]
    worker.process_periodic_syncs(now + timedelta(hours=1), push, _Logger())
    assert synced == [uid, uid] and pushed == []  # No replay of the muted grade.
    grade["score"] = "95"
    worker.process_periodic_syncs(now + timedelta(hours=2), push, _Logger())
    assert pushed == [key]


def test_master_switch_checked_between_grade_pushes(temp_db):
    uid = db.upsert_user("discord:123")
    db.update_reminder_enabled(uid, True)
    result = dict(_grade_result(), user_id=uid)
    result["grade_changes"].append(dict(result["grade_changes"][0], item_name="Quiz 2"))
    pushed = []

    def push(user, payload):
        pushed.append(user)
        db.update_reminder_enabled(uid, False)
        return True

    worker._push_grade_changes(result, push, _Logger())
    assert pushed == ["discord:123"]


def test_notify_command_for_types():
    assert notify_command_for_types(ALL_TYPES) == "e3 remind type all"
    assert notify_command_for_types([]) == "e3 remind type none"
    assert notify_command_for_types(["grade", "new_homework"]) == "e3 remind type new_homework,grade"


@pytest.mark.asyncio
async def test_discord_reminder_settings_show_notify_select(callbacks):
    muted = ["grade"]
    text = handler._format_reminder_summary(True, ["09:00"], "Asia/Taipei", [2], muted)
    flex = handler._build_reminder_settings_flex(True, ["09:00"], text, [2], muted)
    assert flex["xe3_meta"]["reminder_notify_types"] == ["new_homework", "syllabus_exam"]
    target = SimpleNamespace(send=AsyncMock())

    await send_payload(
        target,
        handler._line_response(text, messages=[flex]),
        user_id=1,
        callbacks=callbacks,
        send_text_chunks=_noop,
    )

    view = target.send.await_args.kwargs["view"]
    validate_layout(view)
    selects = [item for item in view.walk_children() if isinstance(item, ReminderNotifySelect)]
    assert len(selects) == 1
    assert {option.value for option in selects[0].options if option.default} == {"new_homework", "syllabus_exam"}


SPEC_USER = "U-spec-commands"


def _remind(text):
    return handler._handle_remind(["remind", *text.split()], SPEC_USER)


def _saved_prefs():
    return db.get_reminder_prefs(db.upsert_user(SPEC_USER))


def test_spec_before_command_sets_countdown(temp_db):
    from agent.features.e3.reminder.payloads import load_countdown_hours

    _remind("before 24h,3h")
    assert load_countdown_hours(_saved_prefs()) == [24, 3]


def test_spec_type_command_keeps_only_listed_types(temp_db):
    _remind("type homework,grade")
    assert load_muted_notifications(_saved_prefs()) == ["syllabus_exam"]


@pytest.mark.parametrize("old_name", ["countdown 24h,2h", "notify grade off"])
def test_old_command_names_are_not_accepted(temp_db, old_name):
    reply = _remind(old_name)
    text = reply if isinstance(reply, str) else json.dumps(reply, ensure_ascii=False)
    assert "用法" in text
