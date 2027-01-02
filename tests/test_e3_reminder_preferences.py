import json
import threading
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock

import pytest

from agent.features.e3.data import db
from agent.features.e3.reminder import worker


@pytest.fixture
def account(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "_DB_LOCAL", threading.local())
    monkeypatch.setattr(db, "_db_path", lambda: str(tmp_path / "test.db"))
    db.init_db()
    yield db.upsert_user("discord:123")
    db._DB_LOCAL.conn.close()


def prefs(uid):
    with db.get_conn() as conn:
        return conn.execute("SELECT * FROM reminder_prefs WHERE user_id=?", (uid,)).fetchone()


def test_first_login_and_relogin(account):
    db.upsert_e3_account(account, "demo", "fixture", status="error")
    assert prefs(account) is None
    db.update_login_state(account, "ok")
    row = prefs(account)
    assert row["enabled"] == 1
    assert row["timezone"] == "Asia/Taipei"
    assert json.loads(row["schedule_json"]) == ["09:00", "21:00"]
    assert [x["user_id"] for x in db.list_reminder_targets()] == [account]
    other = db.upsert_user("line-demo")
    db.upsert_e3_account(other, "demo", "fixture")
    assert prefs(other)["enabled"] == 1


def test_legacy_links_are_retained_but_never_selected(account):
    db.upsert_e3_account(account, "demo", "fixture")
    for key in ("U-legacy", "line:123", "Discord:123", "discord:", "other:discord:123"):
        db.upsert_e3_account(db.upsert_user(key), "demo", "fixture")

    for select in (db.list_sync_targets, db.list_reminder_targets):
        assert [row["user_id"] for row in select()] == [account]

    db.update_reminder_enabled(account, False)
    assert not db.list_reminder_targets()
    assert [row["user_id"] for row in db.list_sync_targets()] == [account]


def test_manual_and_periodic_sync_skip_legacy_accounts(account, monkeypatch):
    db.upsert_e3_account(account, "demo", "fixture")
    legacy = db.upsert_user("U-legacy")
    db.upsert_e3_account(legacy, "demo", "legacy-fixture")
    saved = dict(db.get_e3_account_by_user_id(legacy)), dict(prefs(legacy))
    batches = []

    def fake_sync(rows, logger):
        batches.append([row["line_user_id"] for row in rows])
        return [dict(user_id=row["user_id"], user_key=row["line_user_id"], ok=True)
                for row in rows]

    monkeypatch.setattr(worker, "_sync_rows_bounded", fake_sync)
    monkeypatch.setattr(worker, "e3_sync_interval_minutes", lambda: 15)
    logger, push = Mock(), Mock()
    summary = worker.refresh_all_saved_accounts(logger)
    worker.process_periodic_syncs(datetime.now(timezone.utc) + timedelta(hours=1), push, logger)
    assert batches == [["discord:123"], ["discord:123"]]
    assert summary["total"] == summary["ok"] == 1
    assert [row["user_key"] for row in summary["results"]] == ["discord:123"]
    assert saved == (dict(db.get_e3_account_by_user_id(legacy)), dict(prefs(legacy)))
    push.assert_not_called()


@pytest.mark.parametrize("enabled", [True, False])
def test_preserve_all_existing_fields(account, enabled):
    db.update_reminder_schedule(account, ["07:35", "18:25"])
    db.update_reminder_enabled(account, enabled)
    with db.get_conn() as conn:
        conn.execute("UPDATE reminder_prefs SET timezone='UTC' WHERE user_id=?", (account,))
    before = dict(prefs(account))
    db.upsert_e3_account(account, "demo", "fixture")
    db.update_login_state(account, "error", "expired")
    db.update_login_state(account, "ok")
    assert dict(prefs(account)) == before
    assert bool(db.list_reminder_targets()) == enabled


def test_failed_then_successful_portal_recovery(account, monkeypatch):
    import logging
    db.upsert_e3_account(account, "demo", "fixture", status="error")
    row = dict(db.list_sync_targets()[0])
    snapshot = {"registered_course_ids": ["42"], "courses": {"42": {}},
                "sync_status": {"state": "partial"}}
    monkeypatch.setattr(worker, "login_and_sync", lambda *a, **kw: snapshot)
    monkeypatch.setattr(worker, "extract_events_from_fetch_all", lambda *a, **kw: [])
    monkeypatch.setattr(worker, "sync_grade_items", lambda *a: [])
    def recover():
        return worker.sync_user_snapshot(row, logging.getLogger("test"), portal_recovery=True)[1]
    assert not recover()
    assert prefs(account) is None
    snapshot["sync_status"]["state"] = "success"
    assert recover()
    target, = db.list_reminder_targets()
    assert worker._login_status_allows_cached_reminders(target)
    assert worker.load_schedule(target) == ["09:00", "21:00"]


def test_worker_upgrades_existing_preferences_before_first_tick(account, monkeypatch):
    db.upsert_e3_account(account, "demo", "fixture")
    db.update_reminder_schedule(account, ["07:35"])
    with db.get_conn() as conn:
        for column in ("countdown_json", "muted_notifications_json"):
            conn.execute(f"ALTER TABLE reminder_prefs DROP COLUMN {column}")

    def check_first_read():
        assert db.list_sync_targets()[0]["muted_notifications_json"] is None
        row = db.list_reminder_targets()[0]
        assert row["countdown_json"] is None
        assert json.loads(row["schedule_json"]) == ["07:35"]

    thread = Mock()
    thread.start.side_effect = check_first_read
    monkeypatch.setattr(worker, "_STARTED", False)
    monkeypatch.setattr(worker, "acquire_worker_lock", lambda: True)
    monkeypatch.setattr(worker, "write_reminder_worker_status", Mock())
    monkeypatch.setattr(worker.threading, "Thread", Mock(return_value=thread))
    assert worker.start_reminder_worker(Mock(), Mock())
    thread.start.assert_called_once()
