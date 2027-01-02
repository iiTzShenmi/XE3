import json
import logging
import threading
from unittest.mock import AsyncMock, MagicMock, Mock

import discord
import pytest
import requests
from selenium.common.exceptions import TimeoutException, WebDriverException

from agent.features.e3 import handler
from agent.features.e3.data import db
from agent.features.e3.scraper import update_all
from agent.features.e3.scraper.get_course import get_user_data as login, headless_portal as portal
from agent.features.e3.services import client
from agent.platforms.discord import bot


DASHBOARD = '<a href="/login/logout.php">Logout</a>'


@pytest.fixture
def browser(monkeypatch):
    driver = MagicMock(current_url=portal.START, current_window_handle="portal", window_handles=["portal"])
    driver.__enter__.return_value = driver
    monkeypatch.setattr(portal, "_browser", lambda: driver)
    form, user, secret, button = Mock(), Mock(), Mock(), Mock()
    form.get_attribute.return_value = portal.START
    secret.find_elements.return_value = [form]
    button.get_dom_attribute.return_value = None
    driver.find_elements.side_effect = lambda by, css: [secret] if css == 'input[type="password"]' else []
    form.find_elements.side_effect = lambda by, css: [user] if 'username' in css else [button]

    def switch(handle):
        driver.current_window_handle = handle
        driver.current_url = portal.START if handle == "portal" else login.config.E3_MY_URL
        driver.page_source = "" if handle == "portal" else DASHBOARD

    driver.switch_to.window.side_effect = switch
    button.click.side_effect = lambda: driver.window_handles.append("e3")
    driver.get_cookies.return_value = [{"name": "demo", "value": "fresh"}]
    return driver, form, user, secret, button


def test_always_headless(monkeypatch):
    monkeypatch.setenv("E3_INTERACTIVE_LOGIN", "portal")
    chrome = Mock()
    monkeypatch.setattr(portal.webdriver, "Chrome", chrome)
    portal._browser()
    options = chrome.call_args.kwargs["options"]
    assert "--headless=new" in options.arguments
    assert "--no-sandbox" not in options.arguments
    assert not options.experimental_options["prefs"]["profile.password_manager_enabled"]


def test_single_submit_and_new_tab(browser):
    driver, _, user, secret, button = browser
    assert portal.sign_in("demo", " pass word ") == {"demo": "fresh"}
    driver.get.assert_called_once_with("https://portal.nycu.edu.tw/portal/newe3p")
    user.send_keys.assert_called_once_with("demo")
    secret.send_keys.assert_called_once_with(" pass word ")
    button.click.assert_called_once()
    assert driver.current_window_handle == "e3"
    driver.__exit__.assert_called_once()


@pytest.mark.parametrize("case", ["origin", "action", "otp", "captcha", "changed", "buttons", "override"])
def test_unsafe_form_never_submitted(browser, case):
    driver, form, user, secret, button = browser
    if case == "origin":
        driver.current_url = "http://portal.nycu.edu.tw/"
    elif case == "action":
        form.get_attribute.return_value = "https://example.invalid/"
    elif case == "otp":
        driver.find_elements.side_effect = lambda by, css: [Mock()] if "otp" in css else []
    elif case == "captcha":
        frame = Mock(size={"height": 200, "width": 250})
        driver.find_elements.side_effect = lambda by, css: [frame] if "recaptcha" in css else []
    elif case == "changed":
        user.send_keys.side_effect = lambda _: setattr(driver, "current_url", "https://example.invalid/")
    elif case == "buttons":
        form.find_elements.side_effect = lambda by, css: [user] if "username" in css else [button, Mock()]
    else:
        button.get_dom_attribute.return_value = button.get_attribute.return_value = "https://example.invalid/"
    with pytest.raises(login.E3LoginError):
        portal.sign_in("demo", "fixture")
    if case in {"origin", "action", "otp", "captcha", "changed"}:
        secret.send_keys.assert_not_called()
    button.click.assert_not_called()
    driver.get_cookies.assert_not_called()
    driver.__exit__.assert_called_once()


@pytest.mark.parametrize("failure", [TimeoutException, WebDriverException, portal.VerificationRequired])
def test_no_retry_or_secret_on_failure(browser, failure):
    driver, _, _, _, button = browser
    if failure is portal.VerificationRequired:
        def show_otp():
            driver.find_elements.side_effect = lambda by, css: [Mock()] if "otp" in css else []
        button.click.side_effect = show_otp
    else:
        button.click.side_effect = failure("sensitive")
    with pytest.raises(login.E3LoginError) as error:
        portal.sign_in("demo", "fixture")
    if failure is portal.VerificationRequired:
        assert isinstance(error.value, failure)
    assert "sensitive" not in str(error.value)
    button.click.assert_called_once()
    driver.get_cookies.assert_not_called()
    driver.__exit__.assert_called_once()


@pytest.mark.asyncio
async def test_modal_uses_private_structured_fields(monkeypatch):
    interaction = Mock(spec=discord.Interaction, user=Mock(id=123), followup=AsyncMock())
    interaction.response.defer = AsyncMock()
    interaction.response.is_done.return_value = True
    link = Mock(return_value="result")
    monkeypatch.setattr(bot, "_remember_interaction_target", AsyncMock())
    monkeypatch.setattr(bot, "run_discord_login", link)
    client_bot = Mock()
    modal = bot.E3LoginModal(bot._view_callbacks(client_bot))
    modal.account._value = " demo "
    modal.password._value = " pass word "
    await modal.on_submit(interaction)
    interaction.response.defer.assert_awaited_once_with(thinking=True, ephemeral=True)
    link.assert_called_once_with("demo", " pass word ", bot.logger, "discord:123")
    interaction.followup.send.assert_awaited_once()
    assert interaction.followup.send.await_args.kwargs["ephemeral"] is True


def test_relogin_does_not_launch_headless_portal(monkeypatch):
    monkeypatch.setattr(handler, "upsert_user", lambda _: 1)
    monkeypatch.setattr(handler, "get_e3_account_by_user_id",
                        lambda _: {"encrypted_password": "fixture", "e3_account": "demo"})
    monkeypatch.setattr(handler, "decrypt_secret", lambda _: "fixture")
    monkeypatch.setattr(handler, "update_login_state", Mock())
    sync = Mock(side_effect=login.E3LoginError("Portal renewal required."))
    monkeypatch.setattr(handler, "login_and_sync", sync)
    browser = Mock()
    monkeypatch.setattr(portal, "sign_in", browser)
    reply = handler._relogin(Mock(), "discord:123")
    assert "/e3 login" in reply
    assert "portal_cookies" not in sync.call_args.kwargs
    browser.assert_not_called()


@pytest.mark.parametrize("case", ["new", "renew", "challenge", "redirect", "login_page", "empty", "partial"])
def test_modal_link_and_cache(tmp_path, monkeypatch, case):
    monkeypatch.setattr(db, "_DB_LOCAL", threading.local())
    monkeypatch.setattr(db, "_db_path", lambda: str(tmp_path / "test.db"))
    monkeypatch.setattr(client, "get_runtime_root", lambda: tmp_path)
    monkeypatch.setattr(handler, "encrypt_secret", lambda value: "encrypted")
    monkeypatch.setattr(login.config, "SEMESTER_FILTER", None)
    monkeypatch.setattr(login, "login_and_get_cookies", Mock(side_effect=AssertionError("direct login")))
    db.init_db()
    key = "discord:123"
    uid = db.upsert_user(key)
    workspace = tmp_path / "discord_123"
    workspace.mkdir()
    old = {"cookies.json": '{"demo":"old"}', "e3_my.html": "old", "courses_current.json": '{"1":"old"}',
           ".portal-session": '{"provider":"nycu"}'}
    if case != "new":
        db.upsert_e3_account(uid, "previous", "previous-secret")
        for name, value in old.items():
            (workspace / name).write_text(value)
    signin = Mock(return_value={"demo": "fresh"})
    if case == "challenge":
        signin.side_effect = portal.VerificationRequired("challenge")
    monkeypatch.setattr(portal, "sign_in", signin)
    html = DASHBOARD
    if case == "login_page":
        html += '<input type="password">'
    if case != "empty":
        html += ('<div class="layer2_right_current_course_stu_link">'
                 f'<a class="course-link" href="/course/view.php?id=42">【{client.current_semester_tag()}】demo</a></div>')
    response = Mock(status_code=302 if case == "redirect" else 200, url=login.config.E3_MY_URL, text=html)
    get = Mock(return_value=response)
    monkeypatch.setattr(requests.Session, "get", get)
    update = Mock(return_value={"status": "success", "endpoints": []})
    if case == "partial":
        update.return_value = {"status": "partial", "endpoints": [{"name": "42:grades", "status": "failed"}]}
        monkeypatch.setattr(handler, "_sync_events_for_user", Mock(side_effect=AssertionError("partial events")))
        monkeypatch.setattr(handler, "sync_grade_items", Mock(side_effect=AssertionError("partial grades")))
    monkeypatch.setattr(update_all, "__update_course_data", update)
    monkeypatch.setattr(update_all, "__update_file_links", update)

    reply = handler.run_discord_login("demo", " pass word ", logging.getLogger("test"), key)
    signin.assert_called_once_with("demo", " pass word ")
    row = db.get_e3_account_by_user_id(uid)
    db._DB_LOCAL.conn.close()
    login.login_and_get_cookies.assert_not_called()
    if case == "challenge":
        get.assert_not_called()
        assert "驗證" in reply
    else:
        get.assert_called_once_with(login.config.E3_MY_URL, timeout=15, allow_redirects=False)
    if case in {"new", "renew", "partial"}:
        assert "登入成功" in reply
        assert ("部分資料同步失敗" in reply) == (case == "partial")
        assert row["e3_account"] == "demo" and row["encrypted_password"] == "encrypted"
        assert row["login_status"] == "ok"
        assert update.call_count == 2
        assert json.loads((workspace / "cookies.json").read_text()) == {"demo": "fresh"}
        assert (workspace / "cookies.json").stat().st_mode & 0o077 == 0
        assert (workspace / ".portal-session").is_file()
        assert (workspace / "e3_my.html").read_text() == html
        assert set(json.loads((workspace / "courses_current.json").read_text())) == {"42"}
    else:
        assert "登入成功" not in reply
        assert row["e3_account"] == "previous" and row["encrypted_password"] == "previous-secret"
        assert row["login_status"] == "ok"
        update.assert_not_called()
        for name, value in old.items():
            assert (workspace / name).read_text() == value
