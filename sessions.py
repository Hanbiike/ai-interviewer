# -*- coding: utf-8 -*-
"""SQLite-backed interview session storage.

Each row represents one candidate session from email entry to interview end.

Schema
------
sessions(
    id              TEXT PRIMARY KEY,   -- UUID
    email           TEXT NOT NULL,
    block_idx       INTEGER NOT NULL,   -- current block  (0-based)
    question_idx    INTEGER NOT NULL,   -- current question within block (0-based)
    history         TEXT NOT NULL,      -- dialogue for the current question
    follow_up_count INTEGER NOT NULL,   -- follow-up counter for current question
    created_at      TEXT NOT NULL,      -- ISO-8601 UTC
    completed_at    TEXT,               -- NULL until all blocks finished
    phase           TEXT NOT NULL       -- 'small_talk' | 'interview'
)
"""

from __future__ import annotations

import asyncio
import sqlite3
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

from config import SESSIONS_DB_PATH


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------


@dataclass
class Session:
    id: str
    email: str
    block_idx: int = 0
    question_idx: int = 0
    history: str = ""
    follow_up_count: int = 0
    created_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    completed_at: Optional[str] = None
    phase: str = "small_talk"


# ---------------------------------------------------------------------------
# Sync helpers (run in thread pool via asyncio.to_thread)
# ---------------------------------------------------------------------------


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(SESSIONS_DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _ensure_schema_sync() -> None:
    with _connect() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS sessions (
                id              TEXT PRIMARY KEY,
                email           TEXT NOT NULL,
                block_idx       INTEGER NOT NULL DEFAULT 0,
                question_idx    INTEGER NOT NULL DEFAULT 0,
                history         TEXT NOT NULL DEFAULT '',
                follow_up_count INTEGER NOT NULL DEFAULT 0,
                created_at      TEXT NOT NULL,
                completed_at    TEXT,
                phase           TEXT NOT NULL DEFAULT 'small_talk'
            )
            """
        )
        # Migrate existing databases that lack the phase column
        try:
            conn.execute(
                "ALTER TABLE sessions ADD COLUMN phase TEXT NOT NULL DEFAULT 'interview'"
            )
        except Exception:
            pass  # Column already exists
        conn.commit()


def _create_sync(email: str) -> Session:
    s = Session(id=str(uuid.uuid4()), email=email)
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO sessions
              (id, email, block_idx, question_idx, history,
               follow_up_count, created_at, completed_at, phase)
            VALUES (?,?,?,?,?,?,?,?,?)
            """,
            (
                s.id,
                s.email,
                s.block_idx,
                s.question_idx,
                s.history,
                s.follow_up_count,
                s.created_at,
                s.completed_at,
                s.phase,
            ),
        )
        conn.commit()
    return s


def _get_sync(session_id: str) -> Optional[Session]:
    with _connect() as conn:
        row = conn.execute(
            "SELECT * FROM sessions WHERE id = ?", (session_id,)
        ).fetchone()
    if row is None:
        return None
    return Session(**dict(row))


def _update_sync(s: Session) -> None:
    with _connect() as conn:
        conn.execute(
            """
            UPDATE sessions
            SET block_idx=?, question_idx=?, history=?,
                follow_up_count=?, completed_at=?, phase=?
            WHERE id=?
            """,
            (
                s.block_idx,
                s.question_idx,
                s.history,
                s.follow_up_count,
                s.completed_at,
                s.phase,
                s.id,
            ),
        )
        conn.commit()


# ---------------------------------------------------------------------------
# Async public API
# ---------------------------------------------------------------------------


async def ensure_schema() -> None:
    """Create the sessions table if it does not exist."""
    await asyncio.to_thread(_ensure_schema_sync)


async def create_session(email: str) -> Session:
    """Create and persist a new session for *email*."""
    return await asyncio.to_thread(_create_sync, email)


async def get_session(session_id: str) -> Optional[Session]:
    """Return the session with *session_id*, or None if not found."""
    return await asyncio.to_thread(_get_sync, session_id)


async def update_session(session: Session) -> None:
    """Persist updated session fields (everything except id/email/created_at)."""
    await asyncio.to_thread(_update_sync, session)


__all__ = [
    "Session",
    "ensure_schema",
    "create_session",
    "get_session",
    "update_session",
]
