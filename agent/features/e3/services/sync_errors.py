"""Classify failures without saving exception messages or request details."""
from typing import Any

import requests


TRANSIENT_SYNC_ERROR_MARKERS = (
    "transient sync error",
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


def _exception_chain(exc: BaseException):
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        yield current
        current = current.__cause__ or current.__context__


def looks_transient_error_text(value: Any) -> bool:
    lowered = str(value or "").strip().lower()
    if not lowered:
        return False
    return any(marker in lowered for marker in TRANSIENT_SYNC_ERROR_MARKERS)


def is_transient_sync_error(exc: BaseException) -> bool:
    for item in _exception_chain(exc):
        if isinstance(item, (requests.ConnectionError, requests.Timeout, TimeoutError, ConnectionError)):
            return True
        if looks_transient_error_text(item):
            return True
    return False


def sync_error_label(exc: BaseException) -> str:
    # Older account rows contain free text. New rows need only a stable retry
    # marker so a temporary network error does not disable cached reminders.
    kind = type(exc).__name__
    return f"Transient sync error ({kind})" if is_transient_sync_error(exc) else kind
