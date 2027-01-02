import json
import threading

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
