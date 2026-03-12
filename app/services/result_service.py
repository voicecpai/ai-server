from __future__ import annotations

import json
import os
import re
from typing import Any

from app.core.config import settings

REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]+$")
PROCESS_AUDIO_MIME_TYPE = "audio/mpeg"


class ResultNotFoundError(Exception):
    pass


class ResultAccessDeniedError(Exception):
    pass


class InvalidResultKeyError(Exception):
    pass


def _validate_request_id(request_id: str) -> str:
    if not request_id or not REQUEST_ID_PATTERN.fullmatch(request_id):
        raise InvalidResultKeyError("request_id 형식이 올바르지 않습니다.")
    return request_id


def _request_dir(request_id: str) -> str:
    safe_request_id = _validate_request_id(request_id)
    return os.path.join(settings.RESULTS_DIR, safe_request_id)


def _metadata_path(request_id: str) -> str:
    return os.path.join(_request_dir(request_id), "metadata.json")


def _audio_path(request_id: str) -> str:
    return os.path.join(_request_dir(request_id), "audio.mp3")


def store_process_result(result: dict[str, Any]) -> dict[str, Any]:
    request_id = _validate_request_id(str(result.get("request_id") or ""))
    user_id = str(result.get("user_id") or "").strip()
    audio_bytes = result.get("audio_bytes")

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

    return response_payload


def _load_result_metadata(request_id: str) -> dict[str, Any]:
    metadata_path = _metadata_path(request_id)
    if not os.path.exists(metadata_path):
        raise ResultNotFoundError("요청 결과를 찾을 수 없습니다.")

    with open(metadata_path, "r", encoding="utf-8") as metadata_file:
        return json.load(metadata_file)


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
