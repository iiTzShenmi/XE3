# XE3

XE3 brings NYCU E3 courses, deadlines, announcements and grades to Discord. It reads authenticated E3 pages, saves a separate cache for each user and builds a timeline for reminders.

**[Follow an assignment from HTML to JSON](docs/E3_SCRAPING.md)** using synthetic examples. Start with [course discovery](agent/features/e3/scraper/get_course/extract_course.py), then read the [assignment parser](agent/features/e3/scraper/fetch_data/__fetch_assignments.py) and the [cache reader](agent/features/e3/services/client.py).

## What changed in Portal login

- XE3 checks the E3 dashboard URL and page contents before saving a session. An HTTP 200 sign-in page used to look like a successful sync with zero courses.
- The [Vault helper](scripts/vault_portal.py) verifies the renewed session and refreshes courses, events and grades. This clears the stale account error that could keep an otherwise healthy account out of the reminder schedule.
- If a Vault Portal session expires, XE3 asks for manual renewal and skips direct password retries. An empty Portal course list preserves the previous index. Check the semester filter if you genuinely have no courses.

## Choose a sign-in method

| Where you run XE3 | How to sign in |
| --- | --- |
| Discord, NYCU member | Use `/e3 login` for a fresh headless NYCU Portal sign-in. The form shows the password while typing. Only you see the reply. |
| Personal desktop, NYCU member | Set `E3_INTERACTIVE_LOGIN=portal` before launching XE3. Complete verification in the [NYCU Portal](https://portal.nycu.edu.tw/#/redirect/newe3p) when Chrome opens. |
| Headless Vault, already linked Discord owner | Follow the [SSH display check and renewal guide](docs/E3_SCRAPING.md#renew-the-vault-owners-session-from-windows). Only the configured owner's session is renewed. |
| Account eligible for direct E3 login | The default mode uses the E3 login form. Set `E3_INTERACTIVE_LOGIN=1` on a personal desktop to complete verification manually. |

The Discord modal submits once and stops if Portal requires interactive verification. XE3 checks the E3 dashboard and current courses before replacing the session. The bot stores the linked password encrypted, as with existing links. Use `/e3 login` again to renew an expired session.

The browser runs on the machine hosting XE3. Keep interactive mode off shared bot processes. Refreshes and scheduled checks can reuse valid sessions. They never start the Discord modal's headless Portal flow.

## Run locally

From the repository root, use Python 3.11 or 3.12 and install Chrome or Chromium with a compatible driver for browser login.

```bash
python3 -m venv venv
source venv/bin/activate
python -m pip install -r requirements.txt
```

Create a private `.env` at the repository root. Set only the values needed for your deployment.

| Setting | Purpose |
| --- | --- |
| `E3_ENCRYPTION_KEY` | Stable, private secret for stored credentials. Keep the existing key on upgrades. Deployments that never set it or `FILE_PROXY_SECRET` still fall back to an old `LINE_CHANNEL_SECRET`; keep that value until both are set. |
| `DISCORD_BOT_TOKEN` | Discord bot authentication |
| `DISCORD_NOTIFY_USER_ID` | Discord owner ID for the Vault helper |
| `FILE_PROXY_SECRET`, `PUBLIC_BASE_URL` | Signed file links and the public HTTPS base URL |

Start one entry point from the repository root. Skip this step if a service manager already runs that process.

| Process | Command |
| --- | --- |
| Discord | `python -m apps.discord.main` |
| Web service for signed file links | `python -m apps.web.main` |

Keep credentials, verification codes, cookies, HAR captures and the `data/` directory private. Never paste passwords into chat. Only use a bot deployment you trust with your account.

## Discord quick reference

| Slash command | Purpose |
| --- | --- |
| `/e3 help` | Show available actions |
| `/e3 login` | Link or renew your account through NYCU Portal |
| `/e3 status` | Check account state, sync results and reminder health |
| `/e3 relogin` | Refresh the linked account using its available session |
| `/e3 course`, `/e3 news`, `/e3 grades` | Browse course data |
| `/e3 today`, `/e3 week`, `/e3 timeline` | View deadlines and events |
| `/e3 remind` | Review or change reminder settings |

See the [Discord command registrations](agent/platforms/discord/bot.py) for options and the [web service](agent/platforms/web/app.py) for file links.

## Offline tests

Run in a development checkout with no production credentials or runtime data.

```bash
python -m pip install -r requirements-dev.txt
python -m pytest -q tests
```

The [login tests](tests/test_e3_login.py) cover dashboard validation and failed sign-in. The [Portal tests](tests/test_vault_portal.py) cover renewal, cache protection and recovery of reminder eligibility.
