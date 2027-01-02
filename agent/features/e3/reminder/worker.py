from __future__ import annotations

import fcntl
import json
import logging
import multiprocessing
import os
import threading
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Optional

import requests

from agent.core.config import e3_reminder_poll_seconds, e3_sync_interval_minutes, e3_sync_max_workers, reminder_worker_lock_file

from ..services.client import fetch_courses, get_runtime_root, login_and_sync, make_user_key
from ..services.upload import process_due_upload_queue
from ..data.db import (
    get_e3_account_by_user_id,
    get_active_homework_events,
    get_events_due_between,
    get_grade_items,
    get_muted_notifications_json,
    get_new_homework_candidates,
    has_cached_e3_events,
    has_cached_homework_identity,
    get_line_user_id_by_user_id,
    list_reminder_targets,
    list_sync_targets,
    log_notification,
    mark_new_homework_announced,
    mark_missing_events_inactive,
    notification_sent,
    notification_succeeded,
    update_login_state,
    upsert_event,
    upsert_grade_item,
)
from ..services.events import assignment_statuses, extract_events_from_fetch_all, matches_completed_assignment
from .payloads import (
    DEFAULT_LOOKAHEAD_HOURS,
    build_digest_payload,
    build_empty_digest_payload,
    extract_grade_items,
    format_countdown_payload,
    format_grade_payload,
    format_new_homework_payload,
    is_syllabus_exam_row,
    load_countdown_hours,
    load_schedule,
    notification_enabled,
    taipei_now,
)
from ..services.secrets import decrypt_secret
from ..services.monitoring import read_sync_status, utc_now_iso, write_reminder_worker_status

_STARTED = False
_LOCK = threading.Lock()
_WORKER_LOCK_HANDLE: Optional[Any] = None
PRE_REMINDER_SYNC_MINUTES = 10
REMINDER_CATCHUP_MINUTES = 30
TRANSIENT_SYNC_ERROR_MARKERS = (
    "temporary failure in name resolution",
    "nameresolutionerror",
    "failed to resolve",
    "nodename nor servname provided",
    "name or service not known",
    "no route to host",
    "network is unreachable",
    "connection refused",
    "connection reset",
    "connection aborted",
    "connection timed out",
    "read timed out",
    "connect timeout",
    "max retries exceeded",
    "remote end closed connection",
)


def _row_value(row: Any, key: str, default: Any = None) -> Any:
    if row is None:
        return default
    if isinstance(row, dict):
        value = row.get(key, default)
    else:
        try:
            value = row[key]
        except (KeyError, IndexError, TypeError):
            return default
    return default if value is None else value


def _build_assignment_completion_lookup(user_key: str, logger):
    try:
        return assignment_statuses(fetch_courses(make_user_key(user_key)))
    except Exception:
        logger.exception("e3_assignment_completion_lookup_failed")
        return None


def _needs_assignment_check(row: Any) -> bool:
    payload = _homework_payload(row)
    return (_row_value(row, "event_type") == "homework"
            or payload.get("source") == "calendar_upcoming"
            or "category" in payload)


def _filter_actionable_events(rows: list[Any], completion_lookup) -> list[Any]:
    actionable = []
    for row in rows:
        if _needs_assignment_check(row):
            if completion_lookup is None or _is_terminal_homework_event(row):
                continue
            if matches_completed_assignment(
                completion_lookup, _row_value(row, "course_id"), _row_value(row, "title"),
                _row_value(row, "due_at"), _row_value(row, "event_type"),
            ):
                continue
        actionable.append(row)
    return actionable


def _parse_iso_timestamp(value: Any):
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None


def _exception_chain(exc: BaseException):
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        yield current
        current = current.__cause__ or current.__context__


def _looks_transient_error_text(value: Any) -> bool:
    lowered = str(value or "").strip().lower()
    if not lowered:
        return False
    return any(marker in lowered for marker in TRANSIENT_SYNC_ERROR_MARKERS)


def _is_transient_sync_error(exc: BaseException) -> bool:
    for item in _exception_chain(exc):
        if isinstance(item, (requests.ConnectionError, requests.Timeout, TimeoutError, ConnectionError)):
            return True
        if _looks_transient_error_text(item):
            return True
    return False


def _login_status_allows_cached_reminders(row: Any) -> bool:
    status = str(_row_value(row, "login_status", "")).strip()
    if status == "ok":
        return True
    return status == "error" and _looks_transient_error_text(_row_value(row, "last_error", ""))


def _scheduled_digest_succeeded(user_id: int, dedupe_key: str) -> bool:
    return notification_succeeded(user_id, "scheduled_digest", dedupe_key) or notification_succeeded(
        user_id,
        "scheduled_digest",
        f"{dedupe_key}|empty",
    )


def _assignment_courses(*groups) -> frozenset[str]:
    return frozenset(
        str(event["course_id"])
        for group in groups for event in group
        if _needs_assignment_check(event) and _row_value(event, "course_id")
    )


def _needs_assignment_lookup(rows: list[Any]) -> bool:
    return any(_needs_assignment_check(row) for row in rows or [])


def _homework_payload(row: Any) -> dict[str, Any]:
    raw = _row_value(row, "payload_json", "")
    if isinstance(raw, dict):
        return raw
    try:
        parsed = json.loads(str(raw or ""))
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _parse_homework_time(value: Any) -> datetime | None:
    parsed = _parse_iso_timestamp(value)
    if parsed is None:
        text = str(value or "").strip()
        for pattern in ("%Y/%m/%d %H:%M", "%Y-%m-%d %H:%M", "%Y/%m/%d", "%Y-%m-%d"):
            try:
                parsed = datetime.strptime(text, pattern)
                break
            except ValueError:
                continue
    if parsed is None:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone(timedelta(hours=8)))
    return parsed.astimezone(timezone(timedelta(hours=8)))


def _is_open_homework_event(row: Any, now: datetime) -> bool:
    if str(_row_value(row, "event_type", "")).strip() != "homework":
        return False
    due_at = _parse_homework_time(_row_value(row, "due_at"))
    if due_at is None or due_at <= now:
        return False

    payload = _homework_payload(row)
    if payload.get("is_completed") is True or payload.get("submitted_files"):
        return False
    category = str(payload.get("category") or "").strip().casefold()
    if category in {"submitted", "overdue", "closed"}:
        return False
    if category == "in_progress":
        return True

    start_at = _parse_homework_time(
        payload.get("start_time") or payload.get("start") or payload.get("available_from")
    )
    return bool(start_at and start_at <= now)


def _filter_open_homeworks(rows: list[Any], now: datetime) -> list[Any]:
    return [row for row in rows if _is_open_homework_event(row, now)]


def _is_terminal_homework_event(row: Any) -> bool:
    payload = _homework_payload(row)
    if payload.get("is_completed") is True or payload.get("submitted_files"):
        return True
    category = str(payload.get("category") or "").strip().casefold()
    return category in {"submitted", "overdue", "closed"}


def _merge_event_rows(*groups: list[Any], limit: int = 20) -> list[Any]:
    merged: list[Any] = []
    seen: set[str] = set()
    for rows in groups:
        for row in rows:
            event_uid = str(_row_value(row, "event_uid", "")).strip()
            if not event_uid or event_uid in seen:
                continue
            seen.add(event_uid)
            merged.append(row)
            if len(merged) >= limit:
                return merged
    return merged


def _load_pending_new_homeworks(user_id: int, start_iso: str, now: datetime) -> list[Any]:
    pending: list[Any] = []
    for event_row in get_new_homework_candidates(user_id, start_iso, limit=100):
        event_uid = str(event_row["event_uid"])
        if _is_terminal_homework_event(event_row):
            mark_new_homework_announced(user_id, event_uid)
            continue
        if not _is_open_homework_event(event_row, now):
            continue
        if notification_succeeded(user_id, "homework_opened", event_uid):
            mark_new_homework_announced(user_id, event_uid)
            continue
        pending.append(event_row)
        if len(pending) >= 10:
            break
    return pending


def _recently_synced(row: Any, now, minutes: int = PRE_REMINDER_SYNC_MINUTES) -> bool:
    synced_at = _parse_iso_timestamp(_row_value(row, "account_updated_at"))
    if synced_at is None:
        return False
    if getattr(synced_at, "tzinfo", None) is None:
        synced_at = synced_at.replace(tzinfo=timezone.utc)
    else:
        synced_at = synced_at.astimezone(timezone.utc)
    current = now.astimezone(timezone.utc)
    return (current - synced_at) <= timedelta(minutes=minutes)


def _due_schedule_slot(now: datetime, schedule: list[str]) -> tuple[datetime, str] | None:
    catchup = timedelta(minutes=REMINDER_CATCHUP_MINUTES)
    candidates: list[tuple[datetime, str]] = []
    for raw_slot in schedule:
        try:
            hour_text, minute_text = str(raw_slot).strip().split(":", 1)
            hour = int(hour_text)
            minute = int(minute_text)
            if not 0 <= hour <= 23 or not 0 <= minute <= 59:
                continue
        except (TypeError, ValueError):
            continue

        candidate = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if candidate > now:
            candidate -= timedelta(days=1)
        if timedelta(0) <= now - candidate <= catchup:
            candidates.append((candidate, f"{hour:02d}:{minute:02d}"))
    return max(candidates, key=lambda item: item[0]) if candidates else None


def _drop_muted_events(rows: list[Any], target_row: Any) -> list[Any]:
    if notification_enabled(target_row, "syllabus_exam"):
        return rows
    return [event for event in rows if not is_syllabus_exam_row(event)]


def _load_countdown_windows(
    user_id: int,
    now: datetime,
    tolerance_seconds: int,
    countdown_hours: list[int],
) -> dict[int, list[Any]]:
    catchup = timedelta(minutes=REMINDER_CATCHUP_MINUTES)
    windows: dict[int, list[Any]] = {}
    for hours_left in countdown_hours:
        window_start = (now + timedelta(hours=hours_left) - catchup).astimezone(timezone.utc)
        window_end = (now + timedelta(hours=hours_left, seconds=tolerance_seconds)).astimezone(timezone.utc)
        windows[hours_left] = list(
            get_events_due_between(
                user_id,
                window_start.isoformat(),
                window_end.isoformat(),
                limit=10,
            )
        )
    return windows


def sync_grade_items(user_id: int, courses: dict[str, Any]) -> list[dict[str, Any]]:
    existing = {(row["course_id"], row["item_name"]): row["score"] for row in get_grade_items(user_id)}
    changes = []
    for item in extract_grade_items(courses):
        key = (item["course_id"], item["item_name"])
        old_score = existing.get(key)
        if old_score != item["score"]:
            change = dict(item)
            change["old_score"] = old_score
            changes.append(change)
        upsert_grade_item(user_id, item["course_id"], item["course_name"], item["item_name"], item["score"])
    return changes


def sync_user_snapshot(
    row: Any, logger, persist_failure: bool = True, *, assignment_courses: frozenset[str] = frozenset(),
    portal_recovery: bool = False,
) -> tuple[list[dict[str, Any]], bool]:
    account_row = get_e3_account_by_user_id(row["user_id"])
    if not account_row or not account_row["encrypted_password"]:
        return [], False

    try:
        new_homework_alerts_enabled = has_cached_e3_events(row["user_id"])
        password = "" if portal_recovery else decrypt_secret(account_row["encrypted_password"])
        result = login_and_sync(
            account_row["e3_account"],
            password,
            make_user_key(row["line_user_id"]),
            update_data=True,
            update_links=False,
            assignment_courses=assignment_courses,
        )
        if portal_recovery and (
            not result.get("registered_course_ids") or not result.get("courses")
            or result["sync_status"]["state"] != "success"
        ):
            return [], False
        if assignment_courses:
            endpoints = result.get("sync_status", {}).get("last_run", {}).get("endpoints", [])
            refreshed = {item["name"] for item in endpoints if item.get("status") == "updated"}
            # Withdrawn courses must age out instead of blocking all later digests.
            current = assignment_courses.intersection(result.get("registered_course_ids", assignment_courses))
            if any(f"{cid}:assignments" not in refreshed for cid in current):
                return [], False
        courses = result["courses"]
        calendar_events = result.get("calendar_events") or []
        events = extract_events_from_fetch_all(courses, calendar_events=calendar_events)
        active_event_uids = []
        for event in events:
            active_event_uids.append(event["event_uid"])
            is_new_homework = (
                new_homework_alerts_enabled
                and event["event_type"] == "homework"
                and not has_cached_homework_identity(
                    row["user_id"],
                    event.get("course_id"),
                    event["title"],
                )
            )
            upsert_event(
                user_id=row["user_id"],
                event_uid=event["event_uid"],
                event_type=event["event_type"],
                course_id=event.get("course_id"),
                course_name=event.get("course_name"),
                title=event["title"],
                due_at=event["due_at"],
                payload_json=event["payload_json"],
                new_homework_eligible=is_new_homework,
            )
        mark_missing_events_inactive(row["user_id"], active_event_uids)
        grade_changes = sync_grade_items(row["user_id"], courses)
        update_login_state(row["user_id"], "ok", None)
        return grade_changes, True
    except Exception as exc:
        logger.exception("e3_periodic_sync_failed user=%s", row["line_user_id"])
        if persist_failure and not _is_transient_sync_error(exc):
            update_login_state(row["user_id"], "error", str(exc))
        return [], False


def _sync_row_in_process(row: dict[str, Any]) -> dict[str, Any]:
    logger = logging.getLogger("xe3.sync.child")
    started = time.monotonic()
    grade_changes, ok = sync_user_snapshot(row, logger)
    status = read_sync_status(get_runtime_root() / make_user_key(str(row.get("line_user_id") or "")))
    return {
        "user_id": int(row["user_id"]),
        "user_key": str(row["line_user_id"]),
        "ok": bool(ok),
        "grade_changes": grade_changes,
        "duration_seconds": round(time.monotonic() - started, 3),
        "course_count": int(status.get("course_count", 0) or 0),
        "validation_issue_count": int(status.get("validation_issue_count", 0) or 0),
        "endpoint_failure_count": int(status.get("endpoint_failure_count", 0) or 0),
        "error": str(status.get("error") or "")[:300],
    }


def _sync_rows_bounded(rows: list[Any], logger) -> list[dict[str, Any]]:
    row_dicts = [dict(row) for row in rows]
    if not row_dicts:
        return []
    workers = min(e3_sync_max_workers(), len(row_dicts))
    if workers == 1:
        return [_sync_row_in_process(row) for row in row_dicts]

    results_by_user: dict[int, dict[str, Any]] = {}
    context = multiprocessing.get_context("spawn")
    with ProcessPoolExecutor(max_workers=workers, mp_context=context) as executor:
        future_rows = {executor.submit(_sync_row_in_process, row): row for row in row_dicts}
        for future in as_completed(future_rows):
            row = future_rows[future]
            try:
                result = future.result()
            except Exception as exc:
                logger.exception("e3_parallel_sync_worker_failed user=%s", row.get("line_user_id"))
                result = {
                    "user_id": int(row["user_id"]),
                    "user_key": str(row["line_user_id"]),
                    "ok": False,
                    "grade_changes": [],
                    "duration_seconds": 0.0,
                    "course_count": 0,
                    "validation_issue_count": 0,
                    "endpoint_failure_count": 0,
                    "error": str(exc)[:300],
                }
            results_by_user[result["user_id"]] = result
    return [results_by_user[int(row["user_id"])] for row in row_dicts]


def _push_grade_changes(result: dict[str, Any], push_fn, logger) -> None:
    user_id = int(result["user_id"])
    user_key = str(result["user_key"])
    # Grade notifications follow only their own switch, not the reminder on/off switch.
    if not notification_enabled({"muted_notifications_json": get_muted_notifications_json(user_id)}, "grade"):
        return
    for change in result.get("grade_changes") or []:
        change_key = f"{change['course_id']}|{change['item_name']}|{change['score']}"
        if notification_succeeded(user_id, "grade_posted", change_key):
            continue
        push_ok = push_fn(user_key, format_grade_payload(change))
        log_notification(user_id, "grade_posted", "sent" if push_ok else "failed", details=change_key)
        if not push_ok:
            logger.error("e3_grade_push_failed user=%s item=%s", user_key, change.get("item_name"))


def maybe_periodic_sync(row: Any, now, push_fn, logger) -> None:
    interval_minutes = e3_sync_interval_minutes()
    if interval_minutes <= 0 or _recently_synced(row, now, minutes=interval_minutes):
        return

    bucket = int(now.timestamp() // (interval_minutes * 60))
    dedupe_key = f"{interval_minutes}m:{bucket}"
    if notification_sent(row["user_id"], "periodic_sync", dedupe_key):
        return

    grade_changes, ok = sync_user_snapshot(row, logger)
    log_notification(row["user_id"], "periodic_sync", "sent" if ok else "failed", details=dedupe_key)
    if not ok:
        return

    if not notification_enabled(row, "grade"):
        return
    for change in grade_changes:
        change_key = f"{change['course_id']}|{change['item_name']}|{change['score']}"
        if notification_succeeded(row["user_id"], "grade_posted", change_key):
            continue
        push_ok = push_fn(row["line_user_id"], format_grade_payload(change))
        log_notification(row["user_id"], "grade_posted", "sent" if push_ok else "failed", details=change_key)


def process_periodic_syncs(now, push_fn, logger, target_predicate=None) -> None:
    interval_minutes = e3_sync_interval_minutes()
    if interval_minutes <= 0:
        return
    bucket = int(now.timestamp() // (interval_minutes * 60))
    dedupe_key = f"{interval_minutes}m:{bucket}"
    due_rows = []
    for row in list_sync_targets():
        if target_predicate and not target_predicate(str(row["line_user_id"])):
            continue
        if not _login_status_allows_cached_reminders(row):
            continue
        if _recently_synced(row, now, minutes=interval_minutes):
            continue
        if notification_sent(row["user_id"], "periodic_sync", dedupe_key):
            continue
        due_rows.append(row)

    for result in _sync_rows_bounded(due_rows, logger):
        log_notification(
            result["user_id"],
            "periodic_sync",
            "sent" if result["ok"] else "failed",
            details=dedupe_key,
        )
        if result["ok"]:
            _push_grade_changes(result, push_fn, logger)


def refresh_all_saved_accounts(logger) -> dict[str, Any]:
    rows = list(list_sync_targets())
    summary: dict[str, Any] = {
        "total": len(rows),
        "ok": 0,
        "failed": 0,
        "grade_changes": 0,
        "results": [],
    }
    for sync_result in _sync_rows_bounded(rows, logger):
        grade_changes = sync_result.get("grade_changes") or []
        ok = bool(sync_result.get("ok"))
        result = {
            "user_key": sync_result["user_key"],
            "ok": ok,
            "grade_changes": len(grade_changes),
            "duration_seconds": sync_result.get("duration_seconds", 0.0),
            "course_count": sync_result.get("course_count", 0),
            "validation_issue_count": sync_result.get("validation_issue_count", 0),
            "endpoint_failure_count": sync_result.get("endpoint_failure_count", 0),
            "error": sync_result.get("error", ""),
        }
        summary["results"].append(result)
        if ok:
            summary["ok"] += 1
            summary["grade_changes"] += len(grade_changes)
        else:
            summary["failed"] += 1
    return summary


def process_due_reminders(push_fn, logger, target_predicate=None) -> None:
    now = taipei_now()
    start_iso = now.astimezone(timezone.utc).isoformat()
    end_iso = (now + timedelta(hours=DEFAULT_LOOKAHEAD_HOURS)).astimezone(timezone.utc).isoformat()
    interval_seconds = e3_reminder_poll_seconds()
    tolerance = max(interval_seconds * 2, 300)

    process_periodic_syncs(now, push_fn, logger, target_predicate=target_predicate)
    process_due_upload_queue(push_fn, logger, target_predicate=target_predicate)

    for row in list_reminder_targets():
        if target_predicate and not target_predicate(str(row["line_user_id"])):
            continue
        if not _login_status_allows_cached_reminders(row):
            continue

        schedule = load_schedule(row)
        countdown_hours = load_countdown_hours(row)
        due_slot = _due_schedule_slot(now, schedule)
        slot_time, slot_text = due_slot if due_slot else (None, "")
        digest_key = f"{slot_time.date().isoformat()} {slot_text}" if slot_time else ""
        digest_enabled = bool(due_slot) and not _scheduled_digest_succeeded(row["user_id"], digest_key)
        countdown_windows = _load_countdown_windows(row["user_id"], now, tolerance, countdown_hours)
        digest_events = list(get_events_due_between(row["user_id"], start_iso, end_iso, limit=8)) if digest_enabled else []
        outstanding_homeworks = (
            _filter_open_homeworks(list(get_active_homework_events(row["user_id"], start_iso, limit=12)), now)
            if digest_enabled
            else []
        )
        new_homework_rows = _load_pending_new_homeworks(row["user_id"], start_iso, now)

        has_countdown_candidates = any(countdown_windows.values())
        needs_fresh_snapshot = digest_enabled or has_countdown_candidates or bool(new_homework_rows)
        sync_ok = True
        if needs_fresh_snapshot:
            pending = [
                event for hours, events in countdown_windows.items() for event in events
                if not notification_succeeded(row["user_id"], "countdown_alert", f"{event['event_uid']}|{hours}h")
            ]
            # Account freshness does not imply that incremental sync fetched assignments.
            assignment_courses = _assignment_courses(digest_events, outstanding_homeworks, new_homework_rows, pending)
            if assignment_courses or not _recently_synced(row, now):
                _, sync_ok = sync_user_snapshot(
                    row, logger, persist_failure=False, assignment_courses=assignment_courses,
                )
                log_notification(
                    row["user_id"],
                    "pre_reminder_sync",
                    "sent" if sync_ok else "failed",
                    details=now.strftime("%Y-%m-%d %H:%M"),
                )
                if sync_ok:
                    countdown_windows = _load_countdown_windows(row["user_id"], now, tolerance, countdown_hours)
                    if digest_enabled:
                        digest_events = list(get_events_due_between(row["user_id"], start_iso, end_iso, limit=8))
                        outstanding_homeworks = _filter_open_homeworks(
                            list(get_active_homework_events(row["user_id"], start_iso, limit=12)),
                            now,
                        )
                    new_homework_rows = _load_pending_new_homeworks(row["user_id"], start_iso, now)
            needs_homework_guard = (
                _needs_assignment_lookup(digest_events)
                or bool(outstanding_homeworks)
                or bool(new_homework_rows)
                or any(_needs_assignment_lookup(rows) for rows in countdown_windows.values())
            )
            if needs_homework_guard:
                completion_lookup = (
                    _build_assignment_completion_lookup(str(row["line_user_id"]), logger) if sync_ok else None
                )
                if completion_lookup is None and (outstanding_homeworks or _needs_assignment_lookup(digest_events)):
                    # Do not consume this digest slot until a retry can verify the assignments.
                    digest_enabled = False
                countdown_windows = {
                    hours_left: _filter_actionable_events(rows, completion_lookup)
                    for hours_left, rows in countdown_windows.items()
                }
                digest_events = _filter_actionable_events(digest_events, completion_lookup)
                outstanding_homeworks = _filter_actionable_events(outstanding_homeworks, completion_lookup)
                new_homework_rows = _filter_actionable_events(new_homework_rows, completion_lookup)

        if new_homework_rows and not notification_enabled(row, "new_homework"):
            # Muted: retire the candidates silently so re-enabling does not replay old homework.
            for event_row in new_homework_rows:
                mark_new_homework_announced(row["user_id"], str(event_row["event_uid"]))
            new_homework_rows = []

        if new_homework_rows:
            ok = push_fn(
                row["line_user_id"],
                format_new_homework_payload(new_homework_rows, row["line_user_id"]),
            )
            for event_row in new_homework_rows:
                event_uid = str(event_row["event_uid"])
                log_notification(
                    row["user_id"],
                    "homework_opened",
                    "sent" if ok else "failed",
                    details=event_uid,
                    event_uid=event_uid,
                )
                if ok:
                    mark_new_homework_announced(row["user_id"], event_uid)
            if not ok:
                logger.error(
                    "e3_new_homework_push_failed user=%s events=%s",
                    row["line_user_id"],
                    [str(event_row["event_uid"]) for event_row in new_homework_rows],
                )

        for hours_left in countdown_hours:
            countdown_rows = _drop_muted_events(countdown_windows.get(hours_left) or [], row)
            for event_row in countdown_rows:
                countdown_key = f"{event_row['event_uid']}|{hours_left}h"
                if notification_succeeded(row["user_id"], "countdown_alert", countdown_key):
                    continue
                ok = push_fn(row["line_user_id"], format_countdown_payload(event_row, hours_left, row["line_user_id"]))
                log_notification(
                    row["user_id"],
                    "countdown_alert",
                    "sent" if ok else "failed",
                    details=countdown_key,
                    event_uid=event_row["event_uid"],
                )

        if not digest_enabled:
            continue

        dedupe_key = digest_key
        if _scheduled_digest_succeeded(row["user_id"], dedupe_key):
            continue

        events = _merge_event_rows(_drop_muted_events(digest_events, row), outstanding_homeworks, limit=16)
        if not events:
            payload = build_empty_digest_payload(slot_text, row["line_user_id"])
            ok = push_fn(row["line_user_id"], payload)
            log_notification(
                row["user_id"],
                "scheduled_digest",
                "sent" if ok else "failed",
                details=f"{dedupe_key}|empty",
            )
            if not ok:
                logger.error("e3_reminder_push_failed user=%s slot=%s empty_digest=1", row["line_user_id"], slot_text)
            continue

        payload = build_digest_payload(events, slot_text, row["line_user_id"])
        ok = push_fn(row["line_user_id"], payload)
        log_notification(
            row["user_id"],
            "scheduled_digest",
            "sent" if ok else "failed",
            details=dedupe_key,
        )
        if not ok:
            logger.error("e3_reminder_push_failed user=%s slot=%s", row["line_user_id"], slot_text)


def worker_loop(push_fn: Callable[[str, Any], bool], logger, interval_seconds: int, target_predicate=None) -> None:
    last_success_at = ""
    while True:
        started_at = utc_now_iso()
        write_reminder_worker_status(
            {
                "state": "running",
                "pid": os.getpid(),
                "thread": threading.current_thread().name,
                "interval_seconds": interval_seconds,
                "last_tick_at": started_at,
                "last_success_at": last_success_at,
            }
        )
        try:
            process_due_reminders(push_fn, logger, target_predicate=target_predicate)
            last_success_at = utc_now_iso()
            write_reminder_worker_status(
                {
                    "state": "idle",
                    "pid": os.getpid(),
                    "thread": threading.current_thread().name,
                    "interval_seconds": interval_seconds,
                    "last_tick_at": started_at,
                    "last_success_at": last_success_at,
                }
            )
        except Exception as exc:
            logger.exception("e3_reminder_loop_failed")
            write_reminder_worker_status(
                {
                    "state": "degraded",
                    "pid": os.getpid(),
                    "thread": threading.current_thread().name,
                    "interval_seconds": interval_seconds,
                    "last_tick_at": started_at,
                    "last_success_at": last_success_at,
                    "last_error": str(exc)[:500],
                }
            )
        time.sleep(interval_seconds)


def acquire_worker_lock() -> bool:
    global _WORKER_LOCK_HANDLE
    lock_path = reminder_worker_lock_file()
    handle = lock_path.open("a+", encoding="utf-8")
    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        handle.close()
        return False
    _WORKER_LOCK_HANDLE = handle
    return True


def start_reminder_worker(push_fn: Callable[[str, Any], bool], logger, target_predicate=None) -> bool:
    global _STARTED
    with _LOCK:
        if _STARTED:
            return False
        if not acquire_worker_lock():
            logger.info("e3_reminder_worker_skipped reason=lock_held")
            return False
        _STARTED = True

    interval_seconds = e3_reminder_poll_seconds()
    write_reminder_worker_status(
        {
            "state": "starting",
            "pid": os.getpid(),
            "thread": "e3-reminder-worker",
            "interval_seconds": interval_seconds,
            "started_at": utc_now_iso(),
        }
    )
    worker = threading.Thread(
        target=worker_loop,
        args=(push_fn, logger, interval_seconds, target_predicate),
        daemon=True,
        name="e3-reminder-worker",
    )
    worker.start()
    return True


def build_test_reminder_payloads(user_id: int) -> list[Any]:
    user_key = get_line_user_id_by_user_id(user_id) or "discord:test"

    class _NullLogger:
        def exception(self, *args, **kwargs):
            return None

    now = taipei_now()
    start_iso = now.astimezone(timezone.utc).isoformat()
    end_iso = (now + timedelta(hours=DEFAULT_LOOKAHEAD_HOURS)).astimezone(timezone.utc).isoformat()
    courses = _assignment_courses(
        get_events_due_between(user_id, start_iso, end_iso, limit=8),
        get_active_homework_events(user_id, start_iso, limit=12),
    )
    _, synced = sync_user_snapshot(
        {"user_id": user_id, "line_user_id": user_key}, _NullLogger(),
        persist_failure=False, assignment_courses=courses,
    )
    completion_lookup = _build_assignment_completion_lookup(user_key, _NullLogger()) if synced else None
    if completion_lookup is None:
        return ["目前無法確認最新繳交狀態，請稍後再試。"]
    due_events = _drop_muted_events(
        _filter_actionable_events(
            list(get_events_due_between(user_id, start_iso, end_iso, limit=8)),
            completion_lookup,
        ),
        {"muted_notifications_json": get_muted_notifications_json(user_id)},
    )
    outstanding_homeworks = _filter_actionable_events(
        _filter_open_homeworks(
            list(get_active_homework_events(user_id, start_iso, limit=12)),
            now,
        ),
        completion_lookup,
    )
    events = _merge_event_rows(due_events, outstanding_homeworks, limit=16)
    if not events:
        return [
            build_empty_digest_payload("09:00", user_key=user_key),
            build_empty_digest_payload("21:00", user_key=user_key),
        ]
    return [
        build_digest_payload(events, "09:00", user_key=user_key) or "",
        build_digest_payload(events, "21:00", user_key=user_key) or "",
    ]
