from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import threading
from typing import Any

from app.core.config import settings

REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]+$")
PROCESS_AUDIO_MIME_TYPE = "audio/mpeg"
PROCESS_CACHE_DB_PATH = os.path.join(settings.RESULTS_DIR, "process_cache.db")
PROCESS_CACHE_TABLE = "process_result_cache"
_PROCESS_CACHE_INIT_LOCK = threading.Lock()
_process_cache_initialized = False


class ResultNotFoundError(Exception):
    pass


class ResultAccessDeniedError(Exception):
    pass


class InvalidResultKeyError(Exception):
    pass


# /process 결과 캐시용 SQLite DB 연결을 연다.
def _connect_process_cache() -> sqlite3.Connection:
    return sqlite3.connect(PROCESS_CACHE_DB_PATH)


# fingerprint 캐시 테이블을 최초 한 번만 생성한다.
def _init_process_cache() -> None:
    global _process_cache_initialized

    if _process_cache_initialized:
        return

    with _PROCESS_CACHE_INIT_LOCK:
        if _process_cache_initialized:
            return
        with _connect_process_cache() as conn:
            conn.execute(
                f"""
                CREATE TABLE IF NOT EXISTS {PROCESS_CACHE_TABLE} (
                    fingerprint TEXT PRIMARY KEY,
                    request_id TEXT NOT NULL,
                    user_id TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            conn.commit()
        _process_cache_initialized = True


# 외부에서 받은 request_id가 안전한 형식인지 검증한다.
def _validate_request_id(request_id: str) -> str:
    if not request_id or not REQUEST_ID_PATTERN.fullmatch(request_id):
        raise InvalidResultKeyError("request_id 형식이 올바르지 않습니다.")
    return request_id


# request_id별 결과 디렉터리 경로를 계산한다.
def _request_dir(request_id: str) -> str:
    safe_request_id = _validate_request_id(request_id)
    return os.path.join(settings.RESULTS_DIR, safe_request_id)


# 결과 메타데이터 JSON 파일 경로를 만든다.
def _metadata_path(request_id: str) -> str:
    return os.path.join(_request_dir(request_id), "metadata.json")


# 결과 오디오 mp3 파일 경로를 만든다.
def _audio_path(request_id: str) -> str:
    return os.path.join(_request_dir(request_id), "audio.mp3")


# fingerprint 계산 전에 선택 입력을 일관된 문자열로 정규화한다.
def _normalize_optional_text(value: Any) -> str:
    return str(value or "").strip()


# glossary 항목을 fingerprint에 반영할 수 있게 안정적인 JSON 문자열로 바꾼다.
def _normalize_glossary_terms(glossary_terms: Any) -> str:
    normalized_terms = glossary_terms if isinstance(glossary_terms, list) else []
    return json.dumps(normalized_terms, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


# 동일한 /process 요청 판별을 위한 fingerprint를 생성한다.
def build_process_fingerprint(
    *,
    user_id: str,
    target_lang: str,
    domain: str | None,
    glossary_terms: list[dict] | None,
    audio_path: str,
) -> str:
    digest = hashlib.sha256()
    digest.update(_normalize_optional_text(user_id).encode("utf-8"))
    digest.update(b"\0")
    digest.update(_normalize_optional_text(target_lang).encode("utf-8"))
    digest.update(b"\0")
    digest.update(_normalize_optional_text(domain).encode("utf-8"))
    digest.update(b"\0")
    digest.update(_normalize_glossary_terms(glossary_terms).encode("utf-8"))
    digest.update(b"\0")

    with open(audio_path, "rb") as audio_file:
        while True:
            chunk = audio_file.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)

    return digest.hexdigest()


# 손상되었거나 무효화된 캐시 엔트리를 fingerprint 기준으로 삭제한다.
def _delete_cached_process_result(fingerprint: str) -> None:
    _init_process_cache()

    with _connect_process_cache() as conn:
        conn.execute(
            f"DELETE FROM {PROCESS_CACHE_TABLE} WHERE fingerprint = ?",
            (fingerprint,),
        )
        conn.commit()


# 동일 요청의 기존 처리 결과가 있으면 읽어와 재사용 가능한 응답을 반환한다.
def get_cached_process_result(*, fingerprint: str, user_id: str) -> dict[str, Any] | None:
    _init_process_cache()

    with _connect_process_cache() as conn:
        row = conn.execute(
            f"""
            SELECT request_id
            FROM {PROCESS_CACHE_TABLE}
            WHERE fingerprint = ? AND user_id = ?
            """,
            (fingerprint, user_id),
        ).fetchone()

    if not row:
        return None

    request_id = str(row[0] or "")
    if not request_id:
        _delete_cached_process_result(fingerprint)
        return None

    try:
        metadata = _load_result_metadata(request_id)
    except (ResultNotFoundError, json.JSONDecodeError, OSError):
        _delete_cached_process_result(fingerprint)
        return None

    stored_user_id = str(metadata.get("userId") or "")
    audio_path = str(metadata.get("audioPath") or "")
    response = metadata.get("response")
    if stored_user_id != user_id or not audio_path or not os.path.exists(audio_path) or not isinstance(response, dict):
        _delete_cached_process_result(fingerprint)
        return None

    return response


# 완료된 /process 결과를 파일과 캐시 인덱스로 저장한다.
def store_process_result(result: dict[str, Any]) -> dict[str, Any]:
    request_id = _validate_request_id(str(result.get("request_id") or ""))
    user_id = str(result.get("user_id") or "").strip()
    audio_bytes = result.get("audio_bytes")
    request_fingerprint = str(result.get("request_fingerprint") or "").strip()

    if not user_id:
        raise ValueError("user_id 값이 필요합니다.")
    if not isinstance(audio_bytes, (bytes, bytearray)) or not audio_bytes:
        raise ValueError("audio_bytes 값이 필요합니다.")

    request_dir = _request_dir(request_id)
    os.makedirs(request_dir, exist_ok=True)

    audio_path = _audio_path(request_id)
    with open(audio_path, "wb") as audio_file:
        audio_file.write(audio_bytes)

    response_payload = {
        "requestId": request_id,
        "voiceId": result.get("voice_id") or "",
        "detectedSourceLanguage": result.get("detected_source_language"),
        "sourceText": result.get("source_text") or "",
        "translatedText": result.get("translated_text") or "",
        "backTranslatedText": result.get("back_translated_text") or "",
        "audio": {
            "url": f"/internal/results/{request_id}/audio",
            "mimeType": PROCESS_AUDIO_MIME_TYPE,
        },
    }

    stored_payload = {
        "requestId": request_id,
        "userId": user_id,
        "audioPath": audio_path,
        "audioMimeType": PROCESS_AUDIO_MIME_TYPE,
        "response": response_payload,
    }

    with open(_metadata_path(request_id), "w", encoding="utf-8") as metadata_file:
        json.dump(stored_payload, metadata_file, ensure_ascii=False, indent=2)

    if request_fingerprint:
        _init_process_cache()
        with _connect_process_cache() as conn:
            conn.execute(
                f"""
                INSERT INTO {PROCESS_CACHE_TABLE} (fingerprint, request_id, user_id)
                VALUES (?, ?, ?)
                ON CONFLICT(fingerprint) DO UPDATE SET
                    request_id = excluded.request_id,
                    user_id = excluded.user_id,
                    updated_at = CURRENT_TIMESTAMP
                """,
                (request_fingerprint, request_id, user_id),
            )
            conn.commit()

    return response_payload


# request_id에 해당하는 저장 메타데이터 JSON을 읽어온다.
def _load_result_metadata(request_id: str) -> dict[str, Any]:
    metadata_path = _metadata_path(request_id)
    if not os.path.exists(metadata_path):
        raise ResultNotFoundError("요청 결과를 찾을 수 없습니다.")

    with open(metadata_path, "r", encoding="utf-8") as metadata_file:
        return json.load(metadata_file)


# 요청 사용자 권한을 확인한 뒤 저장된 결과 오디오 경로와 mime type을 반환한다.
def get_process_result_audio(request_id: str, user_id: str) -> tuple[str, str]:
    metadata = _load_result_metadata(request_id)
    stored_user_id = str(metadata.get("userId") or "")
    if stored_user_id != user_id:
        raise ResultAccessDeniedError("요청 결과에 접근할 수 없습니다.")

    audio_path = str(metadata.get("audioPath") or "")
    audio_mime_type = str(metadata.get("audioMimeType") or PROCESS_AUDIO_MIME_TYPE)
    if not audio_path or not os.path.exists(audio_path):
        raise ResultNotFoundError("오디오 결과를 찾을 수 없습니다.")

    return audio_path, audio_mime_type
