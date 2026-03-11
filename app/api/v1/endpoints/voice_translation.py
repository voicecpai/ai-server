from __future__ import annotations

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
from app.graphs.errors import get_status_code_for_error_code
from app.graphs.runner import run_voice_process_workflow
from app.services import translation_service, voice_service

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


# graph 실행 결과를 FastAPI 오디오 응답 또는 HTTP 에러로 변환한다.
def _build_process_http_response(result: dict) -> Response:
    if result.get("status") != "completed":
        raise HTTPException(
            status_code=get_status_code_for_error_code(result.get("error_code")),
            detail=result.get("error_message") or "요청 처리에 실패했습니다.",
        )

    source_text = result.get("source_text", "")
    translated_text = result.get("translated_text", "")
    back_translated_text = result.get("back_translated_text", "")
    voice_id = result.get("voice_id", "")
    audio_bytes = result.get("audio_bytes", b"")

    logger.info(
        "TTS completed: user_id=%s, voice_id=%s, source_len=%d, translated_len=%d, back_translated_len=%d, audio_bytes=%d",
        result.get("user_id"),
        voice_id,
        len(source_text),
        len(translated_text),
        len(back_translated_text) if back_translated_text else 0,
        len(audio_bytes),
    )

    headers = result.get("response_headers") or {
        "X-Source-Text": urllib.parse.quote(source_text),
        "X-Translated-Text": urllib.parse.quote(translated_text),
        "X-Back-Translated-Text": urllib.parse.quote(back_translated_text) if back_translated_text else "",
        "X-Voice-ID": voice_id,
    }

    return Response(content=audio_bytes, media_type="audio/mpeg", headers=headers)


# endpoint 레벨에서 temp 파일/WAV 파일 정리를 한 번 더 보장한다.
def _cleanup_process_files(temp_path: str, ext: str) -> None:
    wav_path = os.path.join(
        settings.UPLOAD_DIR,
        f"{os.path.splitext(os.path.basename(temp_path))[0]}.wav",
    )

    try:
        if os.path.exists(temp_path):
            os.remove(temp_path)
        if ext == ".webm" and os.path.exists(wav_path):
            os.remove(wav_path)
    except Exception:
        logger.warning("Temporary file cleanup failed", exc_info=True)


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
    glossary_terms = _parse_glossary_json(glossary_json)

    filename = audio.filename or "audio.webm"
    ext = os.path.splitext(filename)[1].lower() or ".webm"
    request_id = uuid.uuid4().hex[:8]
    temp_path = os.path.join(settings.UPLOAD_DIR, f"{user_id}_{request_id}_temp{ext}")

    with open(temp_path, "wb") as buffer:
        shutil.copyfileobj(audio.file, buffer)

    try:
        result = run_voice_process_workflow(
            {
                "request_id": request_id,
                "route": "process",
                "user_id": user_id,
                "target_lang": target_lang,
                "domain": domain,
                "glossary_terms": glossary_terms,
                "original_filename": filename,
                "original_ext": ext,
                "temp_path": temp_path,
                "should_back_translate": True,
                "status": "running",
            }
        )
        return _build_process_http_response(result)
    finally:
        _cleanup_process_files(temp_path, ext)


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
