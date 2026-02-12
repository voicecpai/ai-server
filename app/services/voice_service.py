# ElevenLabs Cloning
import os
import json
import uuid
import requests
from app.core.config import settings

VOICE_DB_FILE = "user_voice_map.json"

def _load_voice_db():
    if os.path.exists(VOICE_DB_FILE):
        with open(VOICE_DB_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}

def _save_voice_db(data):
    with open(VOICE_DB_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

# Clone
def get_or_create_voice_id(user_id: str, audio_path: str) -> str:
    # 1. DB에서 기존 Voice ID 조회
    db = _load_voice_db()
    if user_id in db:
        return db[user_id]

    # 2. 없으면 새로 등록 (Cloning)
    headers = {"xi-api-key": settings.ELEVENLABS_API_KEY}
    url = "https://api.elevenlabs.io/v1/voices/add"
    voice_name = f"User_{user_id}_{uuid.uuid4().hex[:4]}"

    with open(audio_path, "rb") as f:
        files = {'files': (os.path.basename(audio_path), f, 'audio/wav')}
        data = {'name': voice_name, 'description': 'FastAPI Auto Clone'}
        response = requests.post(url, headers=headers, data=data, files=files)

    if response.status_code != 200:
        raise Exception(f"Voice Cloning Failed: {response.text}")

    voice_id = response.json().get("voice_id")
    
    # 3. DB 저장
    db[user_id] = voice_id
    _save_voice_db(db)
    
    return voice_id

# TTS
def stream_speech(text: str, voice_id: str):
    headers = {
        "xi-api-key": settings.ELEVENLABS_API_KEY,
        "Content-Type": "application/json"
    }
    # Turbo v2.5 모델 사용 속도가 빠름
    url = f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}/stream?optimize_streaming_latency=3"
    
    payload = {
        "text": text,
        "model_id": "eleven_turbo_v2_5", 
        "voice_settings": {"stability": 0.5, "similarity_boost": 0.75}
    }

    response = requests.post(url, headers=headers, json=payload, stream=True)
    
    if response.status_code != 200:
        raise Exception(f"TTS Error: {response.text}")

    for chunk in response.iter_content(chunk_size=1024):
        if chunk:
            yield chunk