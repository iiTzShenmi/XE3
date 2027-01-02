# How XE3 reads an E3 assignment

Suppose E3 shows **Lab 1** under **進行中作業**. Where does XE3 get the deadline, and how does it decide whether the student has submitted it? The deadline comes from a table cell. Completion can also depend on a second page.

All examples below use synthetic data. You can read the whole flow on GitHub without signing in.

## 1. Find the course

Discord `/e3 login` starts a [fresh headless browser](../agent/features/e3/scraper/get_course/headless_portal.py) at the [NYCU Portal entry for E3](https://portal.nycu.edu.tw/portal/newe3p). It submits the form once and stops on interactive verification. XE3 checks the authenticated dashboard in the browser and again over HTTP, then confirms current courses before replacing the session. This command runs independently of `E3_INTERACTIVE_LOGIN`.

For refreshes and scheduled checks, [the session code](../agent/features/e3/scraper/get_course/get_user_data.py) tries saved cookies at `/my/`. An expired Portal session requires explicit renewal. Other accounts can fall back to one browser login using the configured mode.

**For NYCU members on a personal desktop**, set `E3_INTERACTIVE_LOGIN=portal` before starting XE3. For example, in Bash run `export E3_INTERACTIVE_LOGIN=portal` in the terminal you use to start XE3. Valid cached sessions are still reused. When sign-in is needed, Chrome opens the [NYCU Portal entry for E3](https://portal.nycu.edu.tw/#/redirect/newe3p). Enter your credentials and complete any verification directly in Chrome, then wait for the E3 dashboard. Portal mode checks both the original tab and any new tab for up to three minutes. XE3 checks the dashboard again before saving the session.

Use `E3_INTERACTIVE_LOGIN=1` for manual sign-in starting at the E3 login page or `0` for the default automated direct login. Keep verification codes out of chat and configuration files. The setting requires a graphical session and is unsuitable for a shared bot or headless server.

[extract_course()](../agent/features/e3/scraper/get_course/extract_course.py) looks for a course link inside each current-course block. With the semester filter set to `115-1`, this block matches.

```html
<div class="layer2_right_current_course_stu_link">
  <a class="course-link" href="/course/view.php?id=42">115-1 Data Lab</a>
</div>
```

The parser takes the ID from the URL, checks the semester against the link text and makes the name safe for a directory. The resulting entry in `courses_current.json` is shown below.

```json
{"42": "115-1_Data_Lab"}
```

If a course is missing, check the semester filter and the two CSS classes before investigating the assignment parser.

## 2. Read the assignment list

[update_all.py](../agent/features/e3/scraper/update_all.py) loops over the course IDs. For course 42, [fetch_assignments()](../agent/features/e3/scraper/fetch_data/__fetch_assignments.py) requests this path using the authenticated session.

```text
/local/courseextension/index.php?courseid=42&scope=assignment&lang=zh_tw
```

```html
<h4>進行中作業</h4>
<table class="generaltable">
  <tbody><tr>
    <td>Lab 1</td>
    <td>2026-09-01 09:00</td>
    <td>2026-09-08 17:00</td>
    <td>未繳交</td>
    <td><a href="https://example.org/mod/assign/view.php?id=7">View</a></td>
  </tr></tbody>
</table>
```

Beautiful Soup reads the heading and looks for a `generaltable` among the next five tables. The parser skips unrecognized headings and rows with fewer than five cells.

| HTML source | JSON field | Example |
|---|---|---|
| Section heading | `category` | 進行中作業 → `in_progress` |
| First cell | `title` | Lab 1 |
| Second and third cells | `start_time`, `due_time` | Original date strings |
| Fourth cell | `status` | 未繳交 |
| Link in the fifth cell | `url` | Assignment details, ID 7 |

## 3. Check the detail page

When the row contains a link, the parser follows it to read the description, attachments and submission evidence. Suppose the detail page contains this row.

```html
<table><tr><th>繳交狀態</th><td>未繳交</td></tr></table>
```

The helper `_submission_status_completed()` checks labeled rows, then falls back to the page text. It looks for positive phrases such as 繳交狀態 paired with 已繳交, and checks for negative phrases such as 未繳交. The submitted section or detected student submission files can also set `is_completed` to true.

For the examples above, the record in `42_115-1_Data_Lab/homework/assignments.json` contains these fields.

```json
{
  "title": "Lab 1",
  "start_time": "2026-09-01 09:00",
  "due_time": "2026-09-08 17:00",
  "status": "未繳交",
  "category": "in_progress",
  "url": "https://example.org/mod/assign/view.php?id=7",
  "is_completed": false
}
```

Change only the detail value to **已繳交** and the flag becomes true while the list's `status` remains **未繳交**. If the detail request fails, the parser can still save the list row. A false flag alone cannot prove the assignment is outstanding.

Within a course, duplicate titles collapse into a single record. The parser prefers submitted, then in progress, overdue and upcoming, in that order. Two distinct assignments with the same title can therefore appear as one.

## 4. Follow the saved data

[The service client](../agent/features/e3/services/client.py) selects a per-user workspace. Its `_read_all_courses_data()` function loads the JSON files into course records. Two fetchers read the same assignment URL for different purposes.

| To find | Parser | Course cache |
|---|---|---|
| Individual deadlines, descriptions and completion | [Assignments](../agent/features/e3/scraper/fetch_data/__fetch_assignments.py) | `homework/assignments.json` |
| Homework overview and counts | [Homework page](../agent/features/e3/scraper/fetch_data/__fetch_homework.py) | `homework_page.json` |
| Announcement posts and comments | [News](../agent/features/e3/scraper/fetch_data/__fetch_news.py) | `news.json` |
| Grade report rows | [Grades](../agent/features/e3/scraper/fetch_data/__fetch_grades.py) | `grades.json` |
| Forum data | [Forums](../agent/features/e3/scraper/fetch_data/__fetch_forums.py) | `forums.json` |
| Class schedule | [Timetable](../agent/features/e3/scraper/fetch_data/__fetch_timetable.py) | `timetable.json` |
| Syllabus | [Course outline](../agent/features/e3/scraper/fetch_data/__fetch_course_outline.py) | `course_outline.json` |

[Handout links](../agent/features/e3/scraper/fetch_data/__fetch_handouts.py) and assignment file links go into the workspace's [file_links_db.json catalog](../agent/features/e3/scraper/db_manager.py).

## Why a recent sync can still show old data

[The refresh logic](../agent/features/e3/scraper/update_all.py) checks each output file's modification time. By [default](../agent/features/e3/scraper/config.py), dynamic data such as assignments becomes due after 60 minutes. Timetables and outlines become due after 24 hours. These intervals determine eligibility when sync runs. Missing files and forced refreshes bypass the age check.

For Lab 1, inspect the `42:assignments` result in `last_run.json`. A fresh cache can produce `skipped` even if another endpoint updated. If a fetch ran but the list is empty, check the heading, table class and cell count in the HTML. A successful HTTP request alone tells you nothing about whether those selectors matched.

## Renew the Vault owner's session from Windows

The Vault helper runs Chromium on Vault and forwards its window to your PC. Use a personal Windows desktop with a WSL terminal, working Linux GUI support (WSLg), OpenSSH and xauth. Use your own SSH alias in place of `vault`. The server needs SSH X11 forwarding, xauth, Snap Chromium with its matching driver, and an existing linked account identified by `DISCORD_NOTIFY_USER_ID`. The launcher uses the repository virtual environment or the Vault Python 3.12 installation. Run these commands in WSL.

```bash
ssh -Xt vault 'cd ~/xe3 && ./scripts/vault-portal --check'
ssh -Xt vault 'cd ~/xe3 && ./scripts/vault-portal'
```

Only proceed with the second command if the display check window appeared. Sign in to NYCU as the account linked to the configured Discord owner. Complete verification in Chromium within three minutes. After the E3 dashboard opens, the browser closes. Confirm in the terminal only if you used the correct account. XE3 relies on your confirmation for account identity.

The helper validates the dashboard using a separate HTTP request and replaces only the owner's session file under the sync lock. After releasing the lock, it refreshes the owner's courses, events and grades. A successful refresh clears the account error that would otherwise block periodic sync. It leaves the stored password unchanged. If the Portal session expires, the worker stops before attempting a direct password login. If the site invalidates the session later, repeat the second command.
