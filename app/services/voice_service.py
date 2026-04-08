from __future__ import annotations

# ElevenLabs Cloning
import os
import threading
import uuid
import logging
import json

import requests

from app.core.config import settings
from app.services import voice_store

VOICE_DB_LOCK = threading.Lock()
logger = logging.getLogger(__name__)

VOICE_NOT_FOUND_STATUS = "voice_not_found"
VOICE_LIMIT_REACHED_STATUS = "voice_limit_reached"


class VoiceNotFoundError(Exception):
    pass


class TTSServiceError(Exception):
    pass


class VoiceLimitReachedError(Exception):
    pass


# 사용자별로 저장된 voice_id를 조회한다.
def get_voice_id_for_user(user_id: str) -> str | None:
    return voice_store.get_voice_id(user_id)


# stale voice 정리나 재등록을 위해 저장된 voice_id를 삭제한다.
def delete_voice_id_for_user(user_id: str) -> None:
    voice_store.delete_voice_id(user_id)


# 기존 voice가 있으면 재사용하고, 없으면 새로 cloning한다.
def get_or_create_voice_id(user_id: str, audio_path: str) -> str:
    with VOICE_DB_LOCK:
        existing_voice_id = voice_store.get_voice_id(user_id)
        if existing_voice_id:
            return existing_voice_id

        return _clone_voice_and_persist(user_id, audio_path)


# stale voice 복구를 위해 기존 voice를 지우고 다시 생성한다.
def recreate_voice_id(user_id: str, audio_path: str) -> str:
    with VOICE_DB_LOCK:
        voice_store.delete_voice_id(user_id)
        return _clone_voice_and_persist(user_id, audio_path)


# ElevenLabs cloning API를 호출하고 성공한 voice_id를 영속화한다.
def _clone_voice_and_persist(user_id: str, audio_path: str) -> str:
    headers = {"xi-api-key": settings.ELEVENLABS_API_KEY}
    url = "https://api.elevenlabs.io/v1/voices/add"
    voice_name = f"User_{user_id}_{uuid.uuid4().hex[:4]}"

    with open(audio_path, "rb") as f:
        files = {"files": (os.path.basename(audio_path), f, "audio/wav")}
        data = {"name": voice_name, "description": "FastAPI Auto Clone"}
        response = requests.post(
            url, headers=headers, data=data, files=files, timeout=(10, 120)
        )

    if response.status_code != 200:
        status, detail_message = _extract_detail_status_and_message(response)
        raw_message = _extract_tts_error_message(response)
        if status == VOICE_LIMIT_REACHED_STATUS:
            raise VoiceLimitReachedError(detail_message or raw_message)
        raise Exception(f"Voice Cloning Failed: {raw_message}")

    voice_id = response.json().get("voice_id")
    if not voice_id:
        raise Exception(f"Voice Cloning Failed: invalid response {response.text}")

    voice_store.upsert_voice_id(user_id, voice_id)
    return voice_id


# TTS 실패 응답이 voice_id 유실 때문인지 판별한다.
def _is_voice_not_found_response(response: requests.Response) -> bool:
    try:
        payload = response.json()
    except ValueError:
        return VOICE_NOT_FOUND_STATUS in (response.text or "")

    detail = payload.get("detail")
    if isinstance(detail, dict):
        status = detail.get("status")
        return status == VOICE_NOT_FOUND_STATUS
    if isinstance(detail, str):
        return VOICE_NOT_FOUND_STATUS in detail
    return False


# ElevenLabs 오류 응답에서 status와 메시지를 구조적으로 꺼낸다.
def _extract_detail_status_and_message(response: requests.Response) -> tuple[str | None, str | None]:
    try:
        payload = response.json()
    except ValueError:
        return None, None

    detail = payload.get("detail")
    if isinstance(detail, dict):
        status = detail.get("status")
        message = detail.get("message")
        return status, message
    if isinstance(detail, str):
        return None, detail
    return None, None


# 에러 응답 본문을 사람이 읽기 쉬운 문자열로 정리한다.
def _extract_tts_error_message(response: requests.Response) -> str:
    raw = response.text or ""
    try:
        parsed = json.loads(raw)
        return json.dumps(parsed, ensure_ascii=False)
    except Exception:
        return raw


# voice_id와 입력 텍스트로 ElevenLabs 스트리밍 TTS를 생성한다.
def stream_speech(text: str, voice_id: str):
    headers = {
        "xi-api-key": settings.ELEVENLABS_API_KEY,
        "Content-Type": "application/json",
    }
    # Turbo v2.5 모델 사용 속도가 빠름
    url = f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}/stream?optimize_streaming_latency=3"

    payload = {
        "text": text,
        "model_id": "eleven_turbo_v2_5",
        "voice_settings": {"stability": 0.5, "similarity_boost": 0.75},
    }

    with requests.post(
        url, headers=headers, json=payload, stream=True, timeout=(10, 300)
    ) as response:
        if response.status_code != 200:
            error_message = _extract_tts_error_message(response)
            if _is_voice_not_found_response(response):
                raise VoiceNotFoundError(f"TTS Error: {error_message}")
            raise TTSServiceError(f"TTS Error: {error_message}")

        logger.info(
            "ElevenLabs TTS response: status=%s, content-type=%s, content-length=%s",
            response.status_code,
            response.headers.get("content-type"),
            response.headers.get("content-length"),
        )

        chunk_iter = response.iter_content(chunk_size=1024)
        first_chunk = next((chunk for chunk in chunk_iter if chunk), None)
        if not first_chunk:
            raise TTSServiceError("TTS Error: empty audio stream from ElevenLabs")

        total_bytes = len(first_chunk)
        yield first_chunk

        for chunk in chunk_iter:
            if not chunk:
                continue
            total_bytes += len(chunk)
            yield chunk

        logger.info("ElevenLabs TTS stream completed: voice_id=%s, total_bytes=%d", voice_id, total_bytes)
