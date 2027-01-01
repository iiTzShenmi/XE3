from unittest.mock import Mock

import pytest
import requests

from scripts import vault_portal as portal


@pytest.mark.parametrize("case", ["cancel", "redirect", "login_page", "success"])
def test_owner_session_replacement(tmp_path, monkeypatch, case):
    target = tmp_path / "cookies.json"
    target.write_text('{"fixture":"old"}')
    monkeypatch.setattr(portal.login, "login_and_get_cookies", lambda *a, **kw: {"fixture": "new"})
    monkeypatch.setattr("builtins.input", lambda _: "NO" if case == "cancel" else "YES")
    response = Mock(status_code=303 if case == "redirect" else 200,
                    url=portal.login.config.E3_MY_URL,
                    text='<form id="login"></form>' if case == "login_page"
                    else '<a href="/login/logout.php">Logout</a>')
    get = Mock(return_value=response)
    monkeypatch.setattr(requests.Session, "get", get)
    monkeypatch.setenv("E3_INTERACTIVE_LOGIN", "0")
    if case == "success":
        assert portal.renew(tmp_path)
        assert "new" in target.read_text()
        assert target.stat().st_mode & 0o077 == 0
        get.assert_called_once_with(portal.login.config.E3_MY_URL, timeout=15, allow_redirects=False)
        return
    if case == "cancel":
        assert not portal.renew(tmp_path)
        get.assert_not_called()
    else:
        with pytest.raises(portal.login.E3LoginError):
            portal.renew(tmp_path)
    assert target.read_text() == '{"fixture":"old"}'


def test_expired_portal_preserves_cache_without_browser(tmp_path, monkeypatch):
    login = portal.login
    monkeypatch.setattr(login.config, "BASE_DIR", str(tmp_path))
    monkeypatch.setattr(login, "COOKIE_FILE", str(tmp_path / "cookies.json"))
    (tmp_path / ".portal-session").touch()
    cookies = tmp_path / "cookies.json"
    cookies.write_text('{"demo":"old"}')
    monkeypatch.setattr(requests.Session, "get", Mock(return_value=Mock(
        url=login.config.E3_LOGIN_URL, text="login", status_code=200)))
    browser = Mock()
    monkeypatch.setattr(login, "login_and_get_cookies", browser)
    with pytest.raises(login.E3LoginError, match="Portal renewal required"):
        login.fetch_e3_my("demo", "fixture")
    assert cookies.read_text() == '{"demo":"old"}'
    browser.assert_not_called()


def test_empty_portal_courses_preserve_index(tmp_path, monkeypatch):
    cfg = portal.login.config
    (tmp_path / ".portal-session").touch()
    index = tmp_path / "courses.json"
    index.write_text('{"42":"demo"}')
    dashboard = tmp_path / "dashboard.html"
    dashboard.write_text('<a href="/login/logout.php">Logout</a>')
    monkeypatch.setattr(cfg, "BASE_DIR", str(tmp_path))
    monkeypatch.setattr(cfg, "E3_MY_HTML", str(dashboard))
    monkeypatch.setattr(cfg, "COURSES_FILE", str(index))
    with pytest.raises(RuntimeError, match="no current courses"):
        portal.login.extract_course()
    assert index.read_text() == '{"42":"demo"}'


@pytest.mark.parametrize("state", ["success", "partial"])
def test_portal_recovery_scheduler_gate(monkeypatch, tmp_path, state):
    from agent.features.e3.reminder import worker
    from agent.features.e3.data import db
    monkeypatch.setattr(portal, "discord_notify_user_id", lambda: 123)
    monkeypatch.setattr(portal, "e3_runtime_root", lambda: tmp_path)
    root = tmp_path / "discord_123"
    root.mkdir()
    (root / ".portal-session").touch()
    monkeypatch.setattr(db, "get_user_id", lambda key: 7 if key == "discord:123" else None)
    row = {"login_status": "error", "last_error": "E3 sign-in incomplete",
           "e3_account": "fixture", "encrypted_password": "unused"}
    assert not worker._login_status_allows_cached_reminders(row)
    monkeypatch.setattr(worker, "get_e3_account_by_user_id", lambda uid: row)
    monkeypatch.setattr(worker, "has_cached_e3_events", lambda uid: False)
    monkeypatch.setattr(worker, "login_and_sync", lambda *a, **kw: {
        "registered_course_ids": ["42"], "courses": {"42": {}}, "sync_status": {"state": state}})
    monkeypatch.setattr(worker, "extract_events_from_fetch_all", lambda *a, **kw: [])
    monkeypatch.setattr(worker, "sync_grade_items", lambda *a: [])
    reconcile = Mock()
    monkeypatch.setattr(worker, "mark_missing_events_inactive", reconcile)
    def update(uid, status, error):
        assert uid == 7
        row.update(login_status=status, last_error=error)
    monkeypatch.setattr(worker, "update_login_state", update)
    if state == "success":
        portal.refresh_owner()
        reconcile.assert_called_once()
        assert worker._login_status_allows_cached_reminders(row)
        assert row["last_error"] is None
    else:
        with pytest.raises(portal.login.E3LoginError):
            portal.refresh_owner()
        reconcile.assert_not_called()
        assert row["login_status"] == "error"
