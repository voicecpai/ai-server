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


# voice_id 저장용 SQLite DB 연결을 만들고 디렉터리를 준비한다.
def _connect() -> sqlite3.Connection:
    db_dir = os.path.dirname(settings.VOICE_DB_PATH)
    if db_dir:
        os.makedirs(db_dir, exist_ok=True)
    conn = sqlite3.connect(settings.VOICE_DB_PATH)
    return conn


# 사용자별 voice_id를 저장할 테이블을 생성한다.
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


# 구버전 JSON voice 매핑 파일이 있으면 SQLite 테이블로 옮긴다.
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


# voice 저장소를 최초 한 번만 초기화한다.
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


# 사용자에게 연결된 voice_id를 조회한다.
def get_voice_id(user_id: str) -> str | None:
    init_voice_store()

    with _connect() as conn:
        row = conn.execute(
            f"SELECT voice_id FROM {TABLE_NAME} WHERE user_id = ?",
            (user_id,),
        ).fetchone()
        return row[0] if row else None


# 사용자별 voice_id를 저장하거나 갱신한다.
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


# 사용자에게 저장된 voice_id를 삭제한다.
def delete_voice_id(user_id: str) -> None:
    init_voice_store()

    with _connect() as conn:
        conn.execute(
            f"DELETE FROM {TABLE_NAME} WHERE user_id = ?",
            (user_id,),
        )
        conn.commit()
