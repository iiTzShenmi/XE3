import json
from unittest.mock import Mock

import pytest
import requests
from selenium.common.exceptions import WebDriverException

from agent.features.e3.scraper.get_course import get_user_data as login


DASHBOARD = '<body id="page-my-index"><a href="/login/logout.php">Logout</a></body>'


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.setattr(login.config, "BASE_DIR", str(tmp_path))
    monkeypatch.setattr(login, "COOKIE_FILE", str(tmp_path / "cookies.json"))
    for key, name in (("E3_MY_HTML", "my.html"), ("COURSES_FILE", "courses.json")):
        monkeypatch.setattr(login.config, key, str(tmp_path / name))
    (tmp_path / "my.html").write_text(DASHBOARD)
    (tmp_path / "courses.json").write_text('{"42": "demo"}')
    (tmp_path / "cookies.json").write_text('{"demo":"old"}')
    return tmp_path


def response(html, url=None, status=200):
    return Mock(status_code=status, text=html, url=url or login.config.E3_MY_URL)


@pytest.mark.parametrize("bad", [
    response('<form id="login"></form>'),
    response(DASHBOARD, 'https://example.invalid/my/'),
    response(DASHBOARD, login.config.E3_LOGIN_URL + '?next=/my/'),
    response('<input autocomplete="one-time-code">' + DASHBOARD),
    response('<body class="notloggedin">Sign in</body>'),
    response(""),
    requests.TooManyRedirects(),
])
def test_failed_refresh_preserves_cache(workspace, monkeypatch, bad):
    before = {p: p.read_bytes() for p in workspace.iterdir()}
    browser = Mock(return_value={"demo": "new"})
    get = Mock(side_effect=[bad, bad])
    monkeypatch.setattr(login, "login_and_get_cookies", browser)
    monkeypatch.setattr(requests.Session, "get", get)
    with pytest.raises(login.E3LoginError):
        login.get_user_data("demo", "fixture")
    browser.assert_called_once()
    assert get.call_count == 2
    assert before == {p: p.read_bytes() for p in workspace.iterdir()}


def test_refresh_then_reuse(workspace, monkeypatch):
    browser = Mock(return_value={"demo": "new"})
    get = Mock(side_effect=[requests.TooManyRedirects(), response(DASHBOARD), response(DASHBOARD)])
    monkeypatch.setattr(login, "login_and_get_cookies", browser)
    monkeypatch.setattr(requests.Session, "get", get)
    for _ in range(2):
        assert login.fetch_e3_my("demo", "fixture") == DASHBOARD
    browser.assert_called_once()
    assert json.loads((workspace / "cookies.json").read_text()) == {"demo": "new"}


@pytest.mark.parametrize("status", [429, 503])
def test_outage_does_not_trigger_login(workspace, monkeypatch, status):
    browser = Mock()
    monkeypatch.setattr(login, "login_and_get_cookies", browser)
    monkeypatch.setattr(requests.Session, "get", Mock(return_value=response("", status=status)))
    with pytest.raises(login.E3LoginError):
        login.fetch_e3_my("demo", "fixture")
    browser.assert_not_called()


def test_browser_failure_is_sanitized(workspace, monkeypatch):
    (workspace / "cookies.json").unlink()
    browser = Mock(side_effect=WebDriverException("private details"))
    monkeypatch.setattr(login.webdriver, "Chrome", browser)
    with pytest.raises(login.E3LoginError, match="browser failure") as error:
        login.fetch_e3_my("demo", "fixture")
    assert "private details" not in str(error.value)
    browser.assert_called_once()


@pytest.mark.parametrize("mode", ["1", "portal"])
def test_interactive_waits_for_verified_dashboard(workspace, monkeypatch, mode):
    monkeypatch.setenv("E3_INTERACTIVE_LOGIN", mode)
    driver = Mock(current_url=login.config.E3_MY_URL, page_source=DASHBOARD)
    driver.window_handles = ["main"]
    driver.current_window_handle = "main"
    driver.get_cookies.return_value = [{"name": "demo", "value": "new"}]
    browser = Mock(return_value=driver)
    monkeypatch.setattr(login.webdriver, "Chrome", browser)
    assert login.login_and_get_cookies("demo", "fixture") == {"demo": "new"}
    assert "--headless=new" not in browser.call_args.kwargs["options"].arguments
    driver.get.assert_called_once_with(
        "https://portal.nycu.edu.tw/#/redirect/newe3p" if mode == "portal" else login.config.E3_LOGIN_URL
    )
    assert "--no-sandbox" not in browser.call_args.kwargs["options"].arguments
    driver.find_elements.assert_not_called()
    driver.quit.assert_called_once()
    assert login.load_cookies() == {"demo": "old"}


def test_portal_redirect_is_not_a_dashboard():
    assert not login._is_dashboard("https://portal.nycu.edu.tw/my/", DASHBOARD)


def test_invalid_mode_never_submits_credentials(monkeypatch):
    monkeypatch.setenv("E3_INTERACTIVE_LOGIN", "portla")
    browser = Mock()
    monkeypatch.setattr(login.webdriver, "Chrome", browser)
    with pytest.raises(login.E3LoginError, match="Invalid"):
        login.login_and_get_cookies("demo", "fixture")
    browser.assert_not_called()


def test_portal_selects_authenticated_tab_only():
    driver = Mock(window_handles=["portal", "e3"], current_window_handle="portal")

    def switch(handle):
        driver.current_window_handle = handle
        driver.current_url = login.NYCU_PORTAL_URL if handle == "portal" else login.config.E3_MY_URL

    driver.switch_to.window.side_effect = switch
    driver.page_source = '<form id="login"></form>'
    assert not login._portal_ready(driver)
    assert driver.current_window_handle == "portal"
    driver.page_source = DASHBOARD
    assert login._portal_ready(driver)
    assert driver.current_window_handle == "e3"
