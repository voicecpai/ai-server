# Voice Translation API
# Controller 기능

import os
import uuid
import shutil
import json
import urllib.parse
import logging
from fastapi import APIRouter, UploadFile, File, Form, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel

from app.core.config import settings
from app.core.security import get_current_user
from app.services import audio_service, stt_service, translation_service, voice_service

router = APIRouter()
logger = logging.getLogger(__name__)


class TextToSpeechRequest(BaseModel):
    text: str


class TextTranslateToSpeechRequest(BaseModel):
    text: str
    target_lang: str
    domain: str | None = None
    glossary: list[dict] | None = None


def _collect_audio_bytes(audio_stream) -> bytes:
    try:
        audio_bytes = b"".join(chunk for chunk in audio_stream if chunk)
    except voice_service.VoiceNotFoundError:
        raise
    except voice_service.TTSServiceError as e:
        raise HTTPException(status_code=502, detail=f"TTS 생성 실패: {e}")
    except Exception as e:
        logger.exception("TTS stream interrupted while reading from ElevenLabs")
        raise HTTPException(status_code=502, detail=f"TTS 스트림 수신 실패: {e}")

    if not audio_bytes:
        raise HTTPException(status_code=502, detail="TTS 오디오 생성에 실패했습니다. (empty audio bytes)")

    return audio_bytes


def _parse_glossary_json(glossary_json: str | None) -> list[dict]:
    if not glossary_json:
        return []

    try:
        parsed = json.loads(glossary_json)
    except json.JSONDecodeError as e:
        raise HTTPException(status_code=400, detail=f"glossary_json 파싱 실패: {e}")

    if not isinstance(parsed, list):
        raise HTTPException(status_code=400, detail="glossary_json은 배열 형식이어야 합니다.")

    return [item for item in parsed if isinstance(item, dict)]


@router.post("/process")
def process_voice_translation(
    target_lang: str = Form(...),
    domain: str | None = Form(default=None),
    glossary_json: str | None = Form(default=None),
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
        try:
            glossary_terms = _parse_glossary_json(glossary_json)
            translated_text = translation_service.translate_text(
                source_text,
                target_lang,
                domain=domain,
                glossary_terms=glossary_terms,
            )
            back_translated_text = translation_service.back_translate_text_to_korean(translated_text)
        except Exception as e:
            logger.exception(
                "Translation failed on /process: user_id=%s, target_lang=%s, domain=%s",
                user_id,
                target_lang,
                domain,
            )
            raise HTTPException(status_code=502, detail=f"번역 실패: {e}")

        # 5. Voice Cloning (ElevenLabs) - 기존 ID 재사용 or 생성
        try:
            voice_id = voice_service.get_or_create_voice_id(user_id, voice_sample_path)
        except voice_service.VoiceLimitReachedError as e:
            raise HTTPException(
                status_code=409,
                detail=f"커스텀 목소리 한도(10개)를 초과했습니다. ElevenLabs에서 기존 목소리를 삭제하거나 요금제를 업그레이드하세요. ({e})",
            )

        # 6. TTS
        try:
            audio_stream = voice_service.stream_speech(translated_text, voice_id)
            audio_bytes = _collect_audio_bytes(audio_stream)
        except voice_service.VoiceNotFoundError:
            logger.warning(
                "Stale voice_id detected on /process. Recreating voice_id. user_id=%s, old_voice_id=%s",
                user_id,
                voice_id,
            )
            try:
                voice_id = voice_service.recreate_voice_id(user_id, voice_sample_path)
            except voice_service.VoiceLimitReachedError as e:
                raise HTTPException(
                    status_code=409,
                    detail=f"커스텀 목소리 한도(10개)를 초과했습니다. ElevenLabs에서 기존 목소리를 삭제하거나 요금제를 업그레이드하세요. ({e})",
                )
            audio_stream = voice_service.stream_speech(translated_text, voice_id)
            audio_bytes = _collect_audio_bytes(audio_stream)
        logger.info(
            "TTS completed: user_id=%s, voice_id=%s, source_len=%d, translated_len=%d, back_translated_len=%d, audio_bytes=%d",
            user_id,
            voice_id,
            len(source_text),
            len(translated_text),
            len(back_translated_text) if back_translated_text else 0,
            len(audio_bytes),
        )

        # 응답 헤더에 메타데이터 포함 (URL Encoding 필수)
        headers = {
            "X-Source-Text": urllib.parse.quote(source_text),
            "X-Translated-Text": urllib.parse.quote(translated_text),
            "X-Back-Translated-Text": urllib.parse.quote(back_translated_text) if back_translated_text else "",
            "X-Voice-ID": voice_id
        }

        return Response(content=audio_bytes, media_type="audio/mpeg", headers=headers)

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

    try:
        audio_stream = voice_service.stream_speech(text, voice_id)
        audio_bytes = _collect_audio_bytes(audio_stream)
    except voice_service.VoiceNotFoundError:
        logger.warning(
            "Stale voice_id detected on /text. Clearing stored voice_id. user_id=%s, old_voice_id=%s",
            user_id,
            voice_id,
        )
        voice_service.delete_voice_id_for_user(user_id)
        raise HTTPException(
            status_code=409,
            detail="등록된 voice_id가 없습니다. 먼저 /process로 음성을 등록해주세요.",
        )
    headers = {
        "X-Source-Text": urllib.parse.quote(text),
        "X-Voice-ID": voice_id,
    }

    logger.info(
        "Text TTS completed: user_id=%s, voice_id=%s, text_len=%d, audio_bytes=%d",
        user_id,
        voice_id,
        len(text),
        len(audio_bytes),
    )

    return Response(content=audio_bytes, media_type="audio/mpeg", headers=headers)


@router.post("/text/translate")
def process_text_translate_to_my_voice(
    payload: TextTranslateToSpeechRequest,
    current_user: dict = Depends(get_current_user),
):
    user_id = current_user["id"]
    text = payload.text.strip() if payload.text else ""
    target_lang = payload.target_lang.strip() if payload.target_lang else ""

    if not text:
        raise HTTPException(status_code=400, detail="text 값이 비어 있습니다.")
    if not target_lang:
        raise HTTPException(status_code=400, detail="target_lang 값이 비어 있습니다.")

    voice_id = voice_service.get_voice_id_for_user(user_id)
    if not voice_id:
        raise HTTPException(
            status_code=409,
            detail="등록된 voice_id가 없습니다. 먼저 /process로 음성을 등록해주세요.",
        )

    try:
        glossary_terms = payload.glossary or []
        translated_text = translation_service.translate_text(
            text,
            target_lang,
            domain=payload.domain,
            glossary_terms=glossary_terms,
        )
        back_translated_text = translation_service.back_translate_text_to_korean(translated_text)
    except Exception as e:
        logger.exception(
            "Translation failed on /text/translate: user_id=%s, target_lang=%s, domain=%s",
            user_id,
            target_lang,
            payload.domain,
        )
        raise HTTPException(status_code=502, detail=f"번역 실패: {e}")

    logger.info(
        "Text translate TTS start: user_id=%s, voice_id=%s, text_len=%d, target_lang=%s, translated_len=%d",
        user_id,
        voice_id,
        len(text),
        target_lang,
        len(translated_text),
    )

    try:
        audio_stream = voice_service.stream_speech(translated_text, voice_id)
        audio_bytes = _collect_audio_bytes(audio_stream)
    except voice_service.VoiceNotFoundError:
        logger.warning(
            "Stale voice_id detected on /text/translate. Clearing stored voice_id. user_id=%s, old_voice_id=%s",
            user_id,
            voice_id,
        )
        voice_service.delete_voice_id_for_user(user_id)
        raise HTTPException(
            status_code=409,
            detail="등록된 voice_id가 없습니다. 먼저 /process로 음성을 등록해주세요.",
        )

    headers = {
        "X-Source-Text": urllib.parse.quote(text),
        "X-Translated-Text": urllib.parse.quote(translated_text),
        "X-Back-Translated-Text": urllib.parse.quote(back_translated_text) if back_translated_text else "",
        "X-Voice-ID": voice_id,
    }

    logger.info(
        "Text translate TTS completed: user_id=%s, voice_id=%s, text_len=%d, target_lang=%s, translated_len=%d, audio_bytes=%d",
        user_id,
        voice_id,
        len(text),
        target_lang,
        len(translated_text),
        len(audio_bytes),
    )

    return Response(content=audio_bytes, media_type="audio/mpeg", headers=headers)
