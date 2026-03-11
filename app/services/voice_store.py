from __future__ import annotations

import json
import os
import sqlite3
import threading

from app.core.config import settings

TABLE_NAME = "user_voice_map"
LEGACY_JSON_PATH = os.path.join(settings.UPLOAD_DIR, "user_voice_map.json")
_INIT_LOCK = threading.Lock()
_initialized = False


def _connect() -> sqlite3.Connection:
    db_dir = os.path.dirname(settings.VOICE_DB_PATH)
    if db_dir:
        os.makedirs(db_dir, exist_ok=True)
    conn = sqlite3.connect(settings.VOICE_DB_PATH)
    return conn


def _create_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {TABLE_NAME} (
            user_id TEXT PRIMARY KEY,
            voice_id TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )


def _migrate_legacy_json(conn: sqlite3.Connection) -> None:
    if not os.path.exists(LEGACY_JSON_PATH):
        return

    try:
        with open(LEGACY_JSON_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (json.JSONDecodeError, OSError):
        return

    if not isinstance(data, dict):
        return

    rows = [
        (str(user_id), str(voice_id))
        for user_id, voice_id in data.items()
        if user_id and voice_id
    ]
    if not rows:
        return

    conn.executemany(
        f"""
        INSERT INTO {TABLE_NAME} (user_id, voice_id)
        VALUES (?, ?)
        ON CONFLICT(user_id) DO UPDATE SET
            voice_id = excluded.voice_id,
            updated_at = CURRENT_TIMESTAMP
        """,
        rows,
    )


def init_voice_store() -> None:
    global _initialized

    if _initialized:
        return

    with _INIT_LOCK:
        if _initialized:
            return
        with _connect() as conn:
            _create_table(conn)
            _migrate_legacy_json(conn)
            conn.commit()
        _initialized = True


def get_voice_id(user_id: str) -> str | None:
    init_voice_store()

    with _connect() as conn:
        row = conn.execute(
            f"SELECT voice_id FROM {TABLE_NAME} WHERE user_id = ?",
            (user_id,),
        ).fetchone()
        return row[0] if row else None


def upsert_voice_id(user_id: str, voice_id: str) -> None:
    init_voice_store()

    with _connect() as conn:
        conn.execute(
            f"""
            INSERT INTO {TABLE_NAME} (user_id, voice_id)
            VALUES (?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                voice_id = excluded.voice_id,
                updated_at = CURRENT_TIMESTAMP
            """,
            (user_id, voice_id),
        )
        conn.commit()


def delete_voice_id(user_id: str) -> None:
    init_voice_store()

    with _connect() as conn:
        conn.execute(
            f"DELETE FROM {TABLE_NAME} WHERE user_id = ?",
            (user_id,),
        )
        conn.commit()
