"""Durable Idempotency-Key support for retryable write endpoints.

The helper reserves a row keyed by (user, method, path, key) before running the
handler. A completed response is replayed from the database for the TTL window;
a different payload with the same key returns 409 instead of silently mixing
requests. Handlers remain responsible for their own business transaction.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Optional

from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import IdempotencyRecord

_KEY_RE = re.compile(r"^[A-Za-z0-9._:-]{8,128}$")
DEFAULT_TTL_HOURS = 24.0


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _ttl_hours() -> float:
    try:
        return max(0.01, float(os.getenv("IDEMPOTENCY_TTL_HOURS", str(DEFAULT_TTL_HOURS))))
    except (TypeError, ValueError):
        return DEFAULT_TTL_HOURS


def _request_hash(method: str, path: str, payload: Any) -> str:
    canonical = json.dumps(
        {"method": method, "path": path, "payload": payload},
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _lookup(
    db: Session, user_id: int, method: str, path: str, key: str
) -> Optional[IdempotencyRecord]:
    return (
        db.query(IdempotencyRecord)
        .filter(
            IdempotencyRecord.user_id == user_id,
            IdempotencyRecord.method == method,
            IdempotencyRecord.path == path,
            IdempotencyRecord.idempotency_key == key,
        )
        .first()
    )


def _replay_or_error(record: IdempotencyRecord, request_hash: str) -> JSONResponse:
    if record.request_hash != request_hash:
        raise HTTPException(
            status_code=409,
            detail=(
                "Idempotency-Key was already used with a different request payload. "
                "Use a new key for a different request."
            ),
        )
    if record.status_code == 0 or not record.response_body:
        raise HTTPException(
            status_code=409,
            detail="A request with this Idempotency-Key is still in progress; retry shortly.",
        )
    headers = {"Idempotent-Replayed": "true"}
    return JSONResponse(
        status_code=record.status_code,
        content=json.loads(record.response_body),
        headers=headers,
    )


def execute_idempotent(
    db: Session,
    user_id: int,
    key: Optional[str],
    method: str,
    path: str,
    payload: Any,
    handler: Callable[[], Any],
) -> JSONResponse:
    """Run ``handler`` once per (user, method, path, key) and replay the response.

    The handler's return value must be JSON-serializable (dict/Pydantic model);
    it is encoded with FastAPI's ``jsonable_encoder``. Only status 200 is
    recorded, matching the current retryable JSON endpoints.
    """
    if not key or not _KEY_RE.match(key):
        raise HTTPException(
            status_code=422,
            detail=(
                "Idempotency-Key must be 8-128 characters using letters, digits, "
                "dot, underscore, colon, or hyphen."
            ),
        )

    now = _now()
    expires_at = now + timedelta(hours=_ttl_hours())
    request_hash = _request_hash(method, path, payload)

    # Opportunistic cleanup of expired records (indexed on expires_at).
    db.query(IdempotencyRecord).filter(
        IdempotencyRecord.expires_at < now
    ).delete(synchronize_session=False)
    db.commit()

    existing = _lookup(db, user_id, method, path, key)
    if existing is not None:
        if _as_utc(existing.expires_at) <= now:
            db.delete(existing)
            db.commit()
        else:
            return _replay_or_error(existing, request_hash)

    reservation = IdempotencyRecord(
        user_id=user_id,
        method=method,
        path=path,
        idempotency_key=key,
        request_hash=request_hash,
        status_code=0,
        response_body="",
        expires_at=expires_at,
    )
    db.add(reservation)
    try:
        db.commit()
    except IntegrityError:
        # Another worker reserved the same key between lookup and insert.
        db.rollback()
        existing = _lookup(db, user_id, method, path, key)
        if existing is None:
            raise HTTPException(
                status_code=409,
                detail="Idempotency-Key conflict; retry the request.",
            )
        return _replay_or_error(existing, request_hash)

    try:
        result = handler()
        body = jsonable_encoder(result)
    except Exception:
        # Release the reservation so a transient failure can be retried with the same key.
        db.rollback()
        try:
            pending = _lookup(db, user_id, method, path, key)
            if pending is not None and pending.status_code == 0:
                db.delete(pending)
                db.commit()
        except Exception:
            db.rollback()
        raise

    saved = _lookup(db, user_id, method, path, key)
    if saved is None:
        # Defensive: a handler rollback may have removed the reservation.
        saved = IdempotencyRecord(
            user_id=user_id,
            method=method,
            path=path,
            idempotency_key=key,
            request_hash=request_hash,
            expires_at=expires_at,
        )
        db.add(saved)
    saved.status_code = 200
    saved.response_body = json.dumps(body, default=str)
    db.commit()
    return JSONResponse(status_code=200, content=body)
