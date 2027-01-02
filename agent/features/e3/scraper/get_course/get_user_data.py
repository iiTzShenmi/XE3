import os
import json
import tempfile
from urllib.parse import urlsplit

import requests
from bs4 import BeautifulSoup
from selenium.common.exceptions import NoSuchWindowException, StaleElementReferenceException, TimeoutException, WebDriverException
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from .extract_course import extract_course, parse_courses
from .. import config
from ..http import build_session
from ..utils import save_json

COOKIE_FILE = config.COOKIE_FILE


class E3LoginError(RuntimeError):
    """Safe to display without browser logs or account details."""


def _dashboard_url(url):
    expected = urlsplit(config.E3_MY_URL)
    actual = urlsplit(url)
    return (actual.scheme, actual.netloc) == (expected.scheme, expected.netloc) and (
        actual.path.rstrip("/") in {expected.path.rstrip("/"), expected.path.rstrip("/") + "/index.php"}
    )


def _is_dashboard(url, html):
    if not _dashboard_url(url):
        return False
    page = BeautifulSoup(html, "html.parser")
    if page.select_one("body.notloggedin, body.guestuser, input[type=password], "
                       "input[autocomplete=one-time-code], input[name=otp], form#login"):
        return False
    return bool(page.select_one('a[href*="/login/logout.php"], '
                                '.layer2_right_current_course_stu_link a.course-link'))


def _visible_form(driver):
    for form in driver.find_elements(By.CSS_SELECTOR, "form"):
        fields = [form.find_elements(By.CSS_SELECTOR, selector)
                  for selector in ("#username", "#password", "#loginbtn")]
        if all(group and group[0].is_displayed() and group[0].is_enabled() for group in fields):
            return [group[0] for group in fields]
    return False


def _browser_ready(driver):
    if _dashboard_url(driver.current_url):
        return _is_dashboard(driver.current_url, driver.page_source)
    return False


def _portal_ready(driver, *, check_tab=None):
    # Portal may open E3 in a separate tab. Leave the verified tab selected.
    handles = driver.window_handles
    try:
        original = driver.current_window_handle
    except NoSuchWindowException:
        original = None
    for handle in handles:
        try:
            if handle != original or len(handles) > 1:
                driver.switch_to.window(handle)
            if check_tab:
                check_tab(driver)
            if _browser_ready(driver):
                return True
        except (NoSuchWindowException, StaleElementReferenceException):
            continue
    if original and len(handles) > 1:
        try:
            driver.switch_to.window(original)
        except NoSuchWindowException:
            pass
    return False


NYCU_PORTAL_URL = "https://portal.nycu.edu.tw/#/redirect/newe3p"


def login_and_get_cookies(account, password, *, browser_factory=None):
    mode = os.getenv("E3_INTERACTIVE_LOGIN", "0").strip().lower()
    if mode not in {"0", "1", "portal"}:
        raise E3LoginError("Invalid E3_INTERACTIVE_LOGIN setting.")
    interactive = mode in {"1", "portal"}
    chrome_options = Options()
    chrome_options.add_argument("--disable-blink-features=AutomationControlled")
    chrome_options.add_argument("--disable-notifications")
    chrome_options.add_argument("--window-size=1440,1024")
    if not interactive:
        chrome_options.add_argument("--no-sandbox")
    chrome_options.add_argument("--disable-dev-shm-usage")
    chrome_options.add_argument("--disable-gpu")
    chrome_options.add_argument("--remote-debugging-port=0")
    if config.SELENIUM_HEADLESS and not interactive:
        chrome_options.add_argument("--headless=new")
    else:
        chrome_options.add_argument("--start-maximized")
    driver = None

    try:
        driver = (browser_factory or webdriver.Chrome)(options=chrome_options)
        driver.set_page_load_timeout(config.SELENIUM_PAGE_LOAD_TIMEOUT)
        print("[*] Opening E3 login page...")
        driver.get(NYCU_PORTAL_URL if mode == "portal" else config.E3_LOGIN_URL)

        if interactive:
            print("[*] Complete E3 or NYCU Portal sign-in in Chrome and open the E3 dashboard.")
        else:
            username, secret, submit = WebDriverWait(driver, config.SELENIUM_TIMEOUT).until(_visible_form)
            if urlsplit(driver.current_url).netloc != urlsplit(config.E3_LOGIN_URL).netloc or (
                urlsplit(driver.current_url).scheme != urlsplit(config.E3_LOGIN_URL).scheme
            ):
                raise E3LoginError("Unexpected E3 sign-in origin.")
            username.send_keys(account)
            secret.send_keys(password)
            submit.click()

        wait = 180 if interactive or not config.SELENIUM_HEADLESS else config.SELENIUM_TIMEOUT
        WebDriverWait(driver, wait).until(_portal_ready if mode == "portal" else _browser_ready)
        return {c["name"]: c["value"] for c in driver.get_cookies()}
    except TimeoutException:
        raise E3LoginError("E3 sign-in incomplete. Check the NYCU Portal or verification prompt.") from None
    except WebDriverException as exc:
        raise E3LoginError(f"E3 browser failure ({type(exc).__name__}).") from None
    finally:
        if driver is not None:
            driver.quit()


def load_cookies():
    try:
        with open(COOKIE_FILE, "r", encoding="utf-8") as f:
            cookies = json.load(f)
            if isinstance(cookies, dict):
                return cookies
            else:
                print("[!] Invalid cookies.json format, re-login...")
                return {}
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def build_authenticated_session(cookies=None):
    return build_session(cookies, referer=config.E3_BASE_URL + "/")


def fetch_e3_my(account, password):
    """Try cached cookies, then at most one browser login. Validate before writing."""
    portal = os.path.isfile(os.path.join(config.BASE_DIR, ".portal-session"))
    cached = load_cookies()
    for use_cache in ([True, False] if cached else [False]):
        if not use_cache and portal:
            raise E3LoginError("Portal renewal required. Run ~/xe3/scripts/vault-portal via SSH X11.")
        cookies = cached if use_cache else login_and_get_cookies(account, password)
        if not cookies:
            raise E3LoginError("E3 sign-in incomplete. No session cookies received.")
        with build_authenticated_session(cookies) as session:
            try:
                resp = session.get(config.E3_MY_URL, allow_redirects=True, timeout=15.0)
            except requests.TooManyRedirects:
                if use_cache:
                    continue
                raise E3LoginError("E3 sign-in incomplete. Redirect loop.") from None
            if resp.status_code == 200 and _is_dashboard(resp.url, resp.text):
                save_json(COOKIE_FILE, requests.utils.dict_from_cookiejar(session.cookies))
                os.makedirs(config.BASE_DIR, exist_ok=True)
                with open(config.E3_MY_HTML, "w", encoding="utf-8") as f:
                    f.write(resp.text)
                return resp.text
            if resp.status_code not in (200, 401, 403):
                raise E3LoginError(f"E3 dashboard unavailable (HTTP {resp.status_code}).")
    raise E3LoginError("E3 sign-in incomplete. No authenticated dashboard returned.")


def ensure_authenticated_session(account, password):
    """Return a requests.Session authenticated for E3, using Selenium only if cookies must be refreshed."""
    html = fetch_e3_my(account, password)
    if not html:
        return None, None
    cookies = load_cookies()
    session = build_authenticated_session(cookies)
    return session, cookies


def _accept_portal_login(cookies):
    """Verify only the newly submitted session, under the user's workspace lock."""
    if not cookies:
        raise E3LoginError("E3 sign-in incomplete. No session cookies received.")
    with build_authenticated_session(cookies) as session:
        try:
            response = session.get(config.E3_MY_URL, timeout=15, allow_redirects=False)
        except requests.RequestException:
            raise E3LoginError("E3 sign-in incomplete. Dashboard unavailable.") from None
        if response.status_code != 200 or not _is_dashboard(response.url, response.text):
            raise E3LoginError("E3 sign-in incomplete. No authenticated dashboard returned.")
        courses = parse_courses(response.text, config.current_semester_filter())
        if not courses:
            raise E3LoginError("Portal returned no current courses. Check semester and dashboard layout.")
        cookies = session.cookies.get_dict()

    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=config.BASE_DIR, delete=False) as page:
        try:
            page.write(response.text)
            page.flush()
            save_json(os.path.join(config.BASE_DIR, ".portal-session"), {"provider": "nycu"})
            save_json(COOKIE_FILE, cookies)
            save_json(config.COURSES_FILE, courses)
            os.replace(page.name, config.E3_MY_HTML)
        finally:
            if os.path.exists(page.name):
                os.unlink(page.name)
    return build_authenticated_session(cookies), cookies, courses


def get_user_data(account, password, update_data=True, update_links=False, force_full=False, assignment_courses=(),
                  *, portal_cookies=None):
    """
    Fetch dashboard page and extract course list.
    Returns: dict {course_id: course_name} or {}
    
    Args:
        update_data: If True, update course data (news, assignments, grades)
        update_links: If True, update file links database
    """
    if portal_cookies is not None:
        session, cookies, courses = _accept_portal_login(portal_cookies)
    else:
        session, cookies = ensure_authenticated_session(account, password)
        if session:
            courses = extract_course()
    if session:
        reports = []
        if update_data:
            try:
                from ..update_all import __update_course_data
                reports.append(__update_course_data(
                    session=session, cookies=cookies, force=force_full, assignment_courses=assignment_courses,
                ))
            except Exception as e:
                print(f"[!] Warning: Could not update course data: {type(e).__name__}")
                reports.append({"status": "partial", "endpoints": [{"name": "course_data", "status": "failed", "error": type(e).__name__}]})

        if update_links:
            try:
                from ..update_all import __update_file_links
                reports.append(__update_file_links(session=session, cookies=cookies, force=force_full))
            except Exception as e:
                print(f"[!] Warning: Could not update file links: {type(e).__name__}")
                reports.append({"status": "partial", "endpoints": [{"name": "file_links", "status": "failed", "error": type(e).__name__}]})

        reports = [report for report in reports if isinstance(report, dict)]
        if reports:
            endpoints = [item for report in reports for item in report.get("endpoints", [])]
            save_json(config.LAST_RUN_FILE, {
                "status": "success" if all(report.get("status") == "success" for report in reports) else "partial",
                "type": "full" if update_links else "data",
                "started_at": reports[0].get("started_at"),
                "finished_at": reports[-1].get("finished_at"),
                "updated": sum(1 for item in endpoints if item.get("status") == "updated"),
                "skipped": sum(1 for item in endpoints if item.get("status") == "skipped"),
                "failed": sum(1 for item in endpoints if item.get("status") == "failed"),
                "endpoints": endpoints,
            })

        return courses
    return None
