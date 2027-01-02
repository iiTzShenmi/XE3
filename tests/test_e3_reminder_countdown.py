from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import discord
import pytest

from agent.features.e3 import handler
from agent.features.e3.data import db
from agent.features.e3.reminder import worker
from agent.features.e3.reminder.payloads import DEFAULT_COUNTDOWN_HOURS, load_countdown_hours
from agent.platforms.discord.components_v2 import validate_layout
from agent.platforms.discord.payload_sender import send_payload
from agent.platforms.discord.views import DiscordViewCallbacks, ReminderCountdownSelect, countdown_command_for_hours


TAIPEI_TZ = timezone(timedelta(hours=8))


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
    yield tmp_path / "agent.db"
    conn = getattr(db._DB_LOCAL, "conn", None)
    if conn is not None:
        conn.close()
    db._DB_LOCAL.conn = None


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (None, DEFAULT_COUNTDOWN_HOURS),
        ("", DEFAULT_COUNTDOWN_HOURS),
        ("not json", DEFAULT_COUNTDOWN_HOURS),
        ("[]", []),
        ("[2, 24, 7, 2]", [24, 2]),
        ('["6"]', [6]),
    ],
)
def test_load_countdown_hours(raw, expected):
    assert load_countdown_hours({"countdown_json": raw}) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("24,2", [24, 2]),
        ("2 24", [24, 2]),
        ("24h+2h", [24, 2]),
        ("24小時、6小時", [24, 6]),
        ("off", []),
        ("關閉", []),
        ("default", DEFAULT_COUNTDOWN_HOURS),
        ("7", None),
        ("24,7", None),
        ("", None),
    ],
)
def test_parse_countdown_choice(text, expected):
    assert handler._parse_countdown_choice(text.split()) == expected


def test_existing_database_gains_countdown_column(temp_db):
    legacy = sqlite3.connect(temp_db)
    legacy.execute(
        """
        CREATE TABLE reminder_prefs (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          user_id INTEGER NOT NULL UNIQUE,
          enabled INTEGER NOT NULL DEFAULT 1,
          timezone TEXT NOT NULL DEFAULT 'Asia/Taipei',
          schedule_json TEXT NOT NULL DEFAULT '["09:00","21:00"]',
          created_at TEXT NOT NULL,
          updated_at TEXT NOT NULL
        )
        """
    )
    legacy.execute(
        "INSERT INTO reminder_prefs (user_id, created_at, updated_at) VALUES (1, 'now', 'now')"
    )
    legacy.commit()
    legacy.close()

    db.init_db()

    prefs = db.get_reminder_prefs(1)
    assert prefs["countdown_json"] is None
    assert load_countdown_hours(prefs) == DEFAULT_COUNTDOWN_HOURS

    db.update_reminder_countdown(1, [6, 1])
    assert load_countdown_hours(db.get_reminder_prefs(1)) == [6, 1]

    db.update_reminder_countdown(1, [])
    assert load_countdown_hours(db.get_reminder_prefs(1)) == []


def _countdown_row(now, countdown_json):
    return {
        "user_id": 1,
        "line_user_id": "discord:123",
        "login_status": "ok",
        "last_error": None,
        "account_updated_at": now.astimezone(timezone.utc).isoformat(),
        "schedule_json": '["09:00", "21:00"]',
        "countdown_json": countdown_json,
    }


def _run_worker_with_event_due_in(monkeypatch, hours_until_due, countdown_json):
    now = datetime(2026, 10, 1, 14, 0, tzinfo=TAIPEI_TZ)
    due_at = now + timedelta(hours=hours_until_due)
    event = {
        "event_uid": "event-1",
        "event_type": "homework",
        "course_id": "course-1",
        "course_name": "測試課程",
        "title": "Homework 1",
        "due_at": due_at.astimezone(timezone.utc).isoformat(),
    }

    def get_events(_user_id, start_iso, end_iso, limit=10):
        start = datetime.fromisoformat(start_iso)
        end = datetime.fromisoformat(end_iso)
        return [event] if start <= due_at <= end and end - start < timedelta(hours=2) else []

    monkeypatch.setattr(worker, "taipei_now", lambda: now)
    monkeypatch.setattr(worker, "list_reminder_targets", lambda: [_countdown_row(now, countdown_json)])
    # The worker syncs before assignment reminders; keep tests offline.
    monkeypatch.setattr(worker, "sync_user_snapshot", lambda *a, **kw: ([], True))
    monkeypatch.setattr(worker, "process_periodic_syncs", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(worker, "process_due_upload_queue", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(worker, "notification_succeeded", lambda *_args, **_kwargs: False)
    monkeypatch.setattr(worker, "get_active_homework_events", lambda *_args, **_kwargs: [])
    monkeypatch.setattr(worker, "get_new_homework_candidates", lambda *_args, **_kwargs: [])
    monkeypatch.setattr(worker, "_build_assignment_completion_lookup", lambda *_args, **_kwargs: {})
    monkeypatch.setattr(worker, "get_events_due_between", get_events)
    monkeypatch.setattr(worker, "log_notification", lambda *_args, **_kwargs: None)

    pushed = []
    worker.process_due_reminders(lambda _user, payload: pushed.append(payload) or True, _Logger())
    return pushed


def test_default_countdown_sends_24_hour_alert(monkeypatch):
    pushed = _run_worker_with_event_due_in(monkeypatch, 24, None)
    assert len(pushed) == 1
    assert "還剩 24 小時" in str(pushed[0])


def test_default_countdown_no_longer_sends_12_hour_alert(monkeypatch):
    assert _run_worker_with_event_due_in(monkeypatch, 12, None) == []


def test_custom_countdown_sends_selected_hours(monkeypatch):
    pushed = _run_worker_with_event_due_in(monkeypatch, 6, "[6]")
    assert len(pushed) == 1
    assert "還剩 6 小時" in str(pushed[0])


def test_disabled_countdown_sends_nothing(monkeypatch):
    assert _run_worker_with_event_due_in(monkeypatch, 2, "[]") == []


def test_countdown_command_for_hours():
    assert countdown_command_for_hours([2, 24]) == "e3 remind before 24h,2h"
    assert countdown_command_for_hours([]) == "e3 remind before off"


def test_reminder_settings_flex_carries_structured_state():
    flex = handler._build_reminder_settings_flex(True, ["09:00"], "alt", [24, 6])
    assert flex["xe3_meta"]["reminder_enabled"] is True
    assert flex["xe3_meta"]["reminder_schedule"] == ["09:00"]
    assert flex["xe3_meta"]["reminder_countdown_hours"] == [24, 6]


@pytest.mark.asyncio
async def test_discord_reminder_settings_show_countdown_select(callbacks):
    text = handler._format_reminder_summary(True, ["09:00", "21:00"], "Asia/Taipei", [6, 1])
    flex = handler._build_reminder_settings_flex(True, ["09:00", "21:00"], text, [6, 1])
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
    selects = [item for item in view.walk_children() if isinstance(item, ReminderCountdownSelect)]
    assert len(selects) == 1
    assert {option.value for option in selects[0].options if option.default} == {"6", "1"}
