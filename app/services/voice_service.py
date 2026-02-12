# ElevenLabs Cloning
import json
import os
import tempfile
import threading
import uuid
import logging

import requests

from app.core.config import settings

VOICE_DB_FILE = os.path.join(settings.UPLOAD_DIR, "user_voice_map.json")
VOICE_DB_LOCK = threading.Lock()
logger = logging.getLogger(__name__)


def _load_voice_db():
    if not os.path.exists(VOICE_DB_FILE):
        return {}

    try:
        with open(VOICE_DB_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return {}


def _save_voice_db(data):
    os.makedirs(os.path.dirname(VOICE_DB_FILE), exist_ok=True)

    with tempfile.NamedTemporaryFile(
        "w",
        delete=False,
        encoding="utf-8",
        dir=os.path.dirname(VOICE_DB_FILE),
    ) as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        temp_name = f.name

    os.replace(temp_name, VOICE_DB_FILE)


# Clone
def get_or_create_voice_id(user_id: str, audio_path: str) -> str:
    with VOICE_DB_LOCK:
        db = _load_voice_db()
        if user_id in db:
            return db[user_id]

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
            raise Exception(f"Voice Cloning Failed: {response.text}")

        voice_id = response.json().get("voice_id")
        if not voice_id:
            raise Exception(f"Voice Cloning Failed: invalid response {response.text}")

        db[user_id] = voice_id
        _save_voice_db(db)
        return voice_id


# TTS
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
            raise Exception(f"TTS Error: {response.text}")

        logger.info(
            "ElevenLabs TTS response: status=%s, content-type=%s, content-length=%s",
            response.status_code,
            response.headers.get("content-type"),
            response.headers.get("content-length"),
        )

        chunk_iter = response.iter_content(chunk_size=1024)
        first_chunk = next((chunk for chunk in chunk_iter if chunk), None)
        if not first_chunk:
            raise Exception("TTS Error: empty audio stream from ElevenLabs")

        total_bytes = len(first_chunk)
        yield first_chunk

        for chunk in chunk_iter:
            if not chunk:
                continue
            total_bytes += len(chunk)
            yield chunk

        logger.info("ElevenLabs TTS stream completed: voice_id=%s, total_bytes=%d", voice_id, total_bytes)
