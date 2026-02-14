# Voice Translation API
# Controller 기능

import os
import uuid
import shutil
import urllib.parse
import logging
from fastapi import APIRouter, UploadFile, File, Form, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from app.core.config import settings
from app.core.security import get_current_user
from app.services import audio_service, stt_service, translation_service, voice_service

router = APIRouter()
logger = logging.getLogger(__name__)


class TextToSpeechRequest(BaseModel):
    text: str


@router.post("/process")
def process_voice_translation(
    target_lang: str = Form(...),
    audio: UploadFile = File(...),
    current_user: dict = Depends(get_current_user) # Spring JWT 검증
):
    """
    [Main Logic]
    1. Audio Upload -> 2. STT -> 3. Translate -> 4. Voice Clone -> 5. TTS Stream
    """
    user_id = current_user["id"]

    # 1. 파일 임시 저장
    filename = audio.filename or "audio.webm"
    ext = os.path.splitext(filename)[1].lower() or ".webm"
    request_id = uuid.uuid4().hex[:8]
    temp_path = os.path.join(settings.UPLOAD_DIR, f"{user_id}_{request_id}_temp{ext}")
    wav_path = None

    with open(temp_path, "wb") as buffer:
        shutil.copyfileobj(audio.file, buffer)

    try:
        # 2. 오디오 변환 (WebM -> Wav)
        if ext == ".webm":
            wav_path = audio_service.convert_webm_to_wav(temp_path)
            voice_sample_path = wav_path
        else:
            voice_sample_path = temp_path

        # 3. STT (Speech to Text)
        source_text = stt_service.transcribe_audio(voice_sample_path)
        if not source_text:
            raise HTTPException(status_code=400, detail="음성을 인식할 수 없습니다.")

        # 4. Translation (GPT)
        translated_text = translation_service.translate_text(source_text, target_lang)
        back_translated_text = translation_service.back_translate_text_to_korean(translated_text)

        # 5. Voice Cloning (ElevenLabs) - 기존 ID 재사용 or 생성
        voice_id = voice_service.get_or_create_voice_id(user_id, voice_sample_path)

        # 6. TTS Streaming
        audio_stream = voice_service.stream_speech(translated_text, voice_id)
        logger.info(
            "TTS start: user_id=%s, voice_id=%s, source_len=%d, translated_len=%d, back_translated_len=%d",
            user_id,
            voice_id,
            len(source_text),
            len(translated_text),
            len(back_translated_text) if back_translated_text else 0,
        )

        # 응답 헤더에 메타데이터 포함 (URL Encoding 필수)
        headers = {
            "X-Source-Text": urllib.parse.quote(source_text),
            "X-Translated-Text": urllib.parse.quote(translated_text),
            "X-Back-Translated-Text": urllib.parse.quote(back_translated_text) if back_translated_text else "",
            "X-Voice-ID": voice_id
        }

        return StreamingResponse(
            audio_stream, 
            media_type="audio/mpeg",
            headers=headers
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Error processing voice")
        raise HTTPException(status_code=500, detail=str(e))

    finally:
        try:
            if os.path.exists(temp_path):
                os.remove(temp_path)
            if wav_path and os.path.exists(wav_path):
                os.remove(wav_path)
        except Exception:
            logger.warning("Temporary file cleanup failed", exc_info=True)


@router.post("/text")
def process_text_to_my_voice(
    payload: TextToSpeechRequest,
    current_user: dict = Depends(get_current_user),
):
    user_id = current_user["id"]
    text = payload.text.strip()

    if not text:
        raise HTTPException(status_code=400, detail="text 값이 비어 있습니다.")

    voice_id = voice_service.get_voice_id_for_user(user_id)
    if not voice_id:
        raise HTTPException(
            status_code=409,
            detail="등록된 voice_id가 없습니다. 먼저 /process로 음성을 등록해주세요.",
        )

    logger.info(
        "Text TTS start: user_id=%s, voice_id=%s, text_len=%d",
        user_id,
        voice_id,
        len(text),
    )

    audio_stream = voice_service.stream_speech(text, voice_id)
    headers = {
        "X-Source-Text": urllib.parse.quote(text),
        "X-Voice-ID": voice_id,
    }

    return StreamingResponse(audio_stream, media_type="audio/mpeg", headers=headers)
