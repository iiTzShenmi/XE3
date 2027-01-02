"""One fresh NYCU Portal sign-in for a Discord login modal."""
import subprocess
from pathlib import Path
from urllib.parse import urlsplit

from selenium import webdriver
from selenium.common.exceptions import TimeoutException, WebDriverException
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait

from .get_user_data import E3LoginError, _portal_ready

START = "https://portal.nycu.edu.tw/portal/newe3p"
PORTAL = urlsplit(START)[:2]


class VerificationRequired(E3LoginError):
    """An interactive prompt must be completed outside the bot."""


def _browser():
    options = webdriver.ChromeOptions()
    options.add_argument("--headless=new")
    options.add_argument("--window-size=1440,1024")
    options.add_argument("--disable-background-networking")
    options.add_experimental_option("prefs", {
        "credentials_enable_service": False,
        "profile.password_manager_enabled": False,
    })
    binary = Path("/snap/chromium/current/usr/lib/chromium-browser/chrome")
    executable = "/snap/bin/chromium.chromedriver"
    if binary.is_file() and Path(executable).is_file():
        options.binary_location = str(binary)
    else:
        executable = None
    return webdriver.Chrome(options=options, service=Service(executable, log_output=subprocess.DEVNULL))


def _visible(root, selector):
    return [item for item in root.find_elements(By.CSS_SELECTOR, selector) if item.is_displayed()]


def _check_verification(driver):
    if _visible(driver, 'input[autocomplete="one-time-code"],input[name="otp"],input[id="otp"]') or any(
        frame.size["height"] > 100 and frame.size["width"] > 150
        for frame in _visible(driver, 'iframe[src*="recaptcha"],iframe[src*="hcaptcha"]')
    ):
        raise VerificationRequired("NYCU Portal requires interactive verification.")


def _check_destination(driver, form=None, button=None):
    if urlsplit(driver.current_url)[:2] != PORTAL:
        raise E3LoginError("Unexpected NYCU sign-in origin.")
    _check_verification(driver)
    if form is not None:
        action = form.get_attribute("action")
        if action and urlsplit(action)[:2] != PORTAL:
            raise E3LoginError("Unexpected NYCU form destination.")
    if button is not None and button.get_dom_attribute("formaction") is not None:
        if urlsplit(button.get_attribute("formAction"))[:2] != PORTAL:
            raise E3LoginError("Unexpected NYCU submit destination.")


def _fields(driver):
    _check_destination(driver)
    passwords = _visible(driver, 'input[type="password"]')
    if len(passwords) != 1:
        return False
    forms = passwords[0].find_elements(By.XPATH, "ancestor::form[1]")
    form = forms[0] if forms else None
    users = _visible(form or driver, 'input[type="text"],input[type="email"],'
                     'input:not([type]),input[autocomplete="username"]')
    if len(users) != 1:
        return False
    return form, users[0], passwords[0]


def _submit(driver, account, password):
    driver.set_page_load_timeout(35)
    driver.get(START)
    form, user, secret = WebDriverWait(driver, 20, poll_frequency=0.4).until(_fields)
    _check_destination(driver, form)
    user.send_keys(account)
    _check_destination(driver, form)
    secret.send_keys(password)
    root = form or driver
    buttons = _visible(root, 'button[type="submit"],input[type="submit"]')
    if not buttons:
        buttons = [b for b in _visible(root, "button")
                   if "".join(b.text.lower().split()) in ("登入", "login", "signin")]
    if len(buttons) != 1 or not buttons[0].is_enabled():
        raise E3LoginError("No unique enabled NYCU login button.")
    _check_destination(driver, form, buttons[0])
    buttons[0].click()


def sign_in(account: str, password: str) -> dict[str, str]:
    if not account or not password:
        raise E3LoginError("Missing NYCU credentials.")
    try:
        with _browser() as driver:
            _submit(driver, account, password)
            WebDriverWait(driver, 60).until(lambda d: _portal_ready(d, check_tab=_check_verification))
            cookies = {c["name"]: c["value"] for c in driver.get_cookies()}
            if not cookies:
                raise E3LoginError("E3 sign-in incomplete. No session cookies received.")
            return cookies
    except TimeoutException:
        raise E3LoginError("E3 sign-in incomplete. NYCU Portal timeout.") from None
    except WebDriverException as exc:
        raise E3LoginError(f"E3 browser failure ({type(exc).__name__}).") from None
