import os
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from agent.features.e3.scraper.update_all import _is_due, _run_fetch
from agent.features.e3.reminder.worker import _recently_synced
from agent.features.e3.scraper.get_course.get_user_data import get_user_data


class IncrementalSyncTest(unittest.TestCase):
    def test_fresh_file_is_skipped_and_stale_file_is_due(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "news.json"
            path.write_text("[]", encoding="utf-8")
            self.assertFalse(_is_due(path, 60))
            old = time.time() - 61 * 60
            os.utime(path, (old, old))
            self.assertTrue(_is_due(path, 60))
            self.assertTrue(_is_due(path, 60, force=True))

    def test_fetcher_false_result_is_reported_as_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "missing.json"
            result = _run_fetch("course:grades", missing, 60, lambda: False)
        self.assertEqual(result["status"], "failed")

    def test_periodic_sync_uses_account_age_instead_of_clock_minute(self):
        now = datetime.now(timezone.utc)
        fresh = {"account_updated_at": (now - timedelta(minutes=59)).isoformat()}
        stale = {"account_updated_at": (now - timedelta(minutes=61)).isoformat()}
        self.assertTrue(_recently_synced(fresh, now, minutes=60))
        self.assertFalse(_recently_synced(stale, now, minutes=60))

    def test_dashboard_failure_is_distinct_from_zero_courses(self):
        with patch(
            "agent.features.e3.scraper.get_course.get_user_data.ensure_authenticated_session",
            return_value=(None, None),
        ):
            self.assertIsNone(get_user_data("account", "password"))


if __name__ == "__main__":
    unittest.main()


def test_reminder_only_forces_selected_assignment_endpoint(monkeypatch, tmp_path):
    from agent.features.e3.scraper import update_all

    monkeypatch.setattr(update_all, "load_courses", lambda: {"1": "one", "2": "two"})
    monkeypatch.setattr(update_all.config, "BASE_DIR", str(tmp_path))
    monkeypatch.setattr(update_all, "save_json", lambda *args: None)
    forced = []
    def capture(name, *args, force=False):
        if force:
            forced.append(name)
        return {"name": name, "status": "skipped"}
    monkeypatch.setattr(update_all, "_run_fetch", capture)
    update_all.__update_course_data(session=object(), cookies={"a": "b"}, assignment_courses={"2"})
    assert forced == ["2:assignments"]


def test_targeted_refresh_reaches_scraper_and_records_endpoint(monkeypatch, tmp_path):
    from agent.features.e3.scraper import update_all
    from agent.features.e3.scraper.get_course import get_user_data as scraper
    from agent.features.e3.services import client
    import json

    monkeypatch.setattr(client, "get_runtime_root", lambda: tmp_path)
    monkeypatch.setattr(scraper, "ensure_authenticated_session", lambda *a: (object(), {"cookie": "fixture"}))
    def index():
        courses = {"1": f"【{client.current_semester_tag()}】demo"}
        Path(scraper.config.COURSES_FILE).write_text(json.dumps(courses))
        return courses

    monkeypatch.setattr(scraper, "extract_course", index)
    monkeypatch.setattr(update_all, "_is_due", lambda *a, force=False: force)
    calls = []
    monkeypatch.setattr(update_all, "fetch_assignments", lambda cid, *a: calls.append(cid) or True)
    result = client.login_and_sync("demo", "fixture", "demo", update_data=True,
                                   assignment_courses=frozenset({"1"}))
    assert calls == ["1"]
    assert result["registered_course_ids"] == ["1"]
    endpoints = result["sync_status"]["last_run"]["endpoints"]
    assert [e["name"] for e in endpoints if e["status"] == "updated"] == ["1:assignments"]
