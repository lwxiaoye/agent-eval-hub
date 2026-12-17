from __future__ import annotations

import uuid
from datetime import datetime, timezone


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _short_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


def _case_key(dataset_id: str, case_id: str) -> str:
    ds = (dataset_id or "").strip()
    cid = (case_id or "").strip()
    return f"{ds}:{cid}" if ds else cid
