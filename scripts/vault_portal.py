"""One-time, owner-only Portal sign-in on Vault through SSH X11 forwarding."""
import argparse
import contextlib
import logging
import os
from pathlib import Path
import sys

from selenium import webdriver
from selenium.webdriver.chrome.service import Service

from agent.core.config import discord_notify_user_id, e3_runtime_root
from agent.features.e3.scraper.get_course import get_user_data as login
from agent.features.e3.scraper.utils import save_json
from agent.features.e3.services.client import _user_sync_lock, make_user_key


def browser(*, options):
    options.binary_location = "/snap/chromium/current/usr/lib/chromium-browser/chrome"
    options.add_argument("--ozone-platform=x11")
    return webdriver.Chrome(service=Service("/snap/bin/chromium.chromedriver"), options=options)


def renew(workspace: Path):
    if not workspace.is_dir() or not (workspace / "cookies.json").is_file():
        raise login.E3LoginError("No existing XE3 owner session workspace.")
    os.environ["E3_INTERACTIVE_LOGIN"] = "portal"
    cookies = login.login_and_get_cookies("", "", browser_factory=browser)
    if not cookies:
        raise login.E3LoginError("No E3 session returned.")
    if input("Did you sign in as the configured Vault owner? Type YES to replace its session: ") != "YES":
        return False
    with _user_sync_lock(workspace), login.build_authenticated_session(cookies) as session:
        response = session.get(login.config.E3_MY_URL, timeout=15, allow_redirects=False)
        if response.status_code != 200 or not login._is_dashboard(response.url, response.text):
            raise login.E3LoginError("E3 did not confirm an authenticated dashboard.")
        save_json(str(workspace / ".portal-session"), {"provider": "nycu"})
        save_json(str(workspace / "cookies.json"), session.cookies.get_dict())
    return True


def refresh_owner():
    """Run after releasing the workspace lock. Never dispatch notifications or uploads."""
    from agent.features.e3.data.db import get_user_id
    from agent.features.e3.reminder.worker import sync_user_snapshot

    owner = discord_notify_user_id()
    if not owner:
        raise login.E3LoginError("No Discord owner configured.")
    key = f"discord:{owner}"
    workspace = e3_runtime_root() / make_user_key(key)
    user_id = get_user_id(key)
    if not user_id or not (workspace / ".portal-session").is_file():
        raise login.E3LoginError("No linked owner Portal session.")
    logger = logging.Logger("vault-portal")
    logger.addHandler(logging.NullHandler())
    with contextlib.redirect_stdout(None):
        _, ok = sync_user_snapshot(
            {"user_id": user_id, "line_user_id": key}, logger,
            persist_failure=False, portal_recovery=True,
        )
    if not ok:
        raise login.E3LoginError("Portal session saved but owner sync failed. Check E3 status.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Test the display without visiting E3")
    args = parser.parse_args()
    if not os.getenv("DISPLAY"):
        sys.exit("No graphical display in this Vault session. From a new Windows WSL terminal "
                 "with GUI support, run ssh -Xt <your-ssh-host>, "
                 "then run ~/xe3/scripts/vault-portal --check on Vault.")
    if not sys.stdin.isatty():
        sys.exit("No interactive terminal. Reconnect with ssh -Xt to allocate a terminal.")
    os.umask(0o077)
    if args.check:
        with browser(options=webdriver.ChromeOptions()) as driver:
            driver.get("data:text/html,<h1>XE3 display check</h1><p>Return to the terminal.</p>")
            input("Press Enter after you see the XE3 display check window. ")
        return
    owner = discord_notify_user_id()
    if not owner:
        sys.exit("No Discord owner configured.")
    if renew(e3_runtime_root() / make_user_key(f"discord:{owner}")):
        print("E3 dashboard verified. Refreshing courses and reminders...")
        refresh_owner()
        print("Owner login, course cache and reminder data refreshed.")
    else:
        print("Cancelled. No local session changed.")


if __name__ == "__main__":
    try:
        main()
    except login.E3LoginError as exc:
        sys.exit(str(exc))
    except (Exception, KeyboardInterrupt) as exc:
        sys.exit(f"Portal sign-in stopped ({type(exc).__name__}).")
