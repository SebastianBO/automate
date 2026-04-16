"""
Content Queue — SQLite-backed persistence for content slots.

Tracks every slot from 'pending' through 'posted' (or 'failed').
Acts as the source of truth for the scheduler and pipeline.
"""
from __future__ import annotations

import json
import logging
import sqlite3
from dataclasses import asdict
from datetime import datetime, date
from pathlib import Path
from typing import List, Optional

from ugc.routine_generator import ContentSlot
from ugc.skill_levels import SkillLevel

logger = logging.getLogger(__name__)


class ContentQueue:
    """
    Lightweight SQLite queue for content slots.

    Columns:
      slot_id, platform, scheduled_at (ISO datetime str),
      content_type, niche, skill_level, hook, caption,
      hashtags (JSON), asset_urls (JSON), status, post_id,
      created_at, updated_at, error_msg
    """

    def __init__(self, db_path: str = "./automate.db"):
        self.db_path = db_path
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS content_slots (
                    slot_id       TEXT PRIMARY KEY,
                    platform      TEXT NOT NULL,
                    scheduled_at  TEXT NOT NULL,
                    content_type  TEXT NOT NULL,
                    niche         TEXT NOT NULL,
                    skill_level   TEXT NOT NULL,
                    hook          TEXT,
                    caption       TEXT,
                    hashtags      TEXT,
                    asset_urls    TEXT,
                    status        TEXT NOT NULL DEFAULT 'pending',
                    post_id       TEXT,
                    error_msg     TEXT,
                    created_at    TEXT NOT NULL,
                    updated_at    TEXT NOT NULL
                )
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_status_scheduled
                ON content_slots (status, scheduled_at)
            """)
            conn.commit()

    # ── Write ──────────────────────────────────────────────────────────────────

    def enqueue(self, slot: ContentSlot) -> None:
        """Insert or replace a ContentSlot in the queue."""
        now = datetime.now().isoformat()
        asset_urls = json.dumps([
            a.url for a in slot.assets if a.url
        ])
        hashtags_json = json.dumps(slot.hashtags)

        with self._connect() as conn:
            conn.execute("""
                INSERT OR REPLACE INTO content_slots
                  (slot_id, platform, scheduled_at, content_type, niche, skill_level,
                   hook, caption, hashtags, asset_urls, status, post_id,
                   created_at, updated_at)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """, (
                slot.slot_id,
                slot.platform,
                slot.scheduled_at.isoformat(),
                slot.content_type,
                slot.niche,
                slot.skill_level.value,
                slot.hook,
                slot.caption,
                hashtags_json,
                asset_urls,
                slot.status,
                slot.post_id,
                now, now,
            ))
            conn.commit()

    def enqueue_routine(self, slots: List[ContentSlot]) -> int:
        """Bulk-enqueue a list of slots. Returns count added."""
        for slot in slots:
            self.enqueue(slot)
        logger.info("Enqueued %d slots", len(slots))
        return len(slots)

    def update_status(
        self,
        slot_id: str,
        status: str,
        *,
        post_id: Optional[str] = None,
        error_msg: Optional[str] = None,
    ) -> None:
        with self._connect() as conn:
            conn.execute("""
                UPDATE content_slots
                SET status=?, post_id=?, error_msg=?, updated_at=?
                WHERE slot_id=?
            """, (status, post_id, error_msg, datetime.now().isoformat(), slot_id))
            conn.commit()

    def update_asset_urls(self, slot_id: str, urls: List[str]) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE content_slots SET asset_urls=?, updated_at=? WHERE slot_id=?",
                (json.dumps(urls), datetime.now().isoformat(), slot_id),
            )
            conn.commit()

    # ── Read ───────────────────────────────────────────────────────────────────

    def get_due(self, platform: Optional[str] = None, now: Optional[datetime] = None) -> List[dict]:
        """
        Return all 'generated' slots whose scheduled_at <= now.
        """
        now = now or datetime.now()
        query = """
            SELECT * FROM content_slots
            WHERE status = 'generated' AND scheduled_at <= ?
        """
        params: list = [now.isoformat()]
        if platform:
            query += " AND platform = ?"
            params.append(platform)
        query += " ORDER BY scheduled_at ASC"

        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
        return [dict(r) for r in rows]

    def get_pending(self, platform: Optional[str] = None) -> List[dict]:
        """Return all 'pending' slots (assets not yet generated)."""
        query = "SELECT * FROM content_slots WHERE status = 'pending'"
        params: list = []
        if platform:
            query += " AND platform = ?"
            params.append(platform)
        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
        return [dict(r) for r in rows]

    def get_by_id(self, slot_id: str) -> Optional[dict]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM content_slots WHERE slot_id=?", (slot_id,)
            ).fetchone()
        return dict(row) if row else None

    def get_all(
        self,
        status: Optional[str] = None,
        platform: Optional[str] = None,
        limit: int = 100,
    ) -> List[dict]:
        query = "SELECT * FROM content_slots WHERE 1=1"
        params: list = []
        if status:
            query += " AND status = ?"
            params.append(status)
        if platform:
            query += " AND platform = ?"
            params.append(platform)
        query += f" ORDER BY scheduled_at ASC LIMIT {limit}"
        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
        return [dict(r) for r in rows]

    def stats(self) -> dict:
        with self._connect() as conn:
            rows = conn.execute("""
                SELECT status, COUNT(*) as count FROM content_slots GROUP BY status
            """).fetchall()
        return {r["status"]: r["count"] for r in rows}

    def clear_old(self, days: int = 30) -> int:
        """Remove posted/failed slots older than `days` days."""
        cutoff = datetime.now().isoformat()
        with self._connect() as conn:
            cursor = conn.execute("""
                DELETE FROM content_slots
                WHERE status IN ('posted', 'failed')
                  AND updated_at < date('now', ?)
            """, (f"-{days} days",))
            conn.commit()
        removed = cursor.rowcount
        logger.info("Cleared %d old slots", removed)
        return removed
