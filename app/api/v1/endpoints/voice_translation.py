from __future__ import annotations

import os
import uuid
import shutil
import json
import logging
from fastapi import APIRouter, UploadFile, File, Form, Depends, HTTPException
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel

from app.core.config import settings
from app.core.security import get_current_user
from app.graphs.errors import get_status_code_for_error_code
from app.graphs.runner import run_text_translate_workflow, run_voice_process_workflow
from app.services import result_service, voice_service

router = APIRouter()
internal_router = APIRouter()
logger = logging.getLogger(__name__)


# 요청 payload 모델 정의
class TextToSpeechRequest(BaseModel):
    text: str


# text/translate 요청의 payload 모델 정의
class TextTranslateToSpeechRequest(BaseModel):
    text: str
    target_lang: str
    domain: str | None = None
    glossary: list[dict] | None = None


class AudioResultResource(BaseModel):
    url: str
    mimeType: str


class VoiceProcessResponse(BaseModel):
    requestId: str
    voiceId: str
    detectedSourceLanguage: str | None = None
    sourceText: str
    translatedText: str
    backTranslatedText: str
    audio: AudioResultResource


# 결과 저장 경로와 상관관계 추적에 사용할 충돌 가능성이 낮은 request_id를 만든다.
def _new_request_id() -> str:
    return uuid.uuid4().hex


# text/translate graph 실행 결과를 FastAPI 오디오 응답 또는 HTTP 에러로 변환한다.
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

# glossary JSON 문자열을 파싱하여 용어집 항목 목록으로 변환한다.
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


# graph 실행 결과를 JSON 계약 또는 HTTP 에러로 변환한다.
def _build_process_json_response(result: dict) -> VoiceProcessResponse:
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

    try:
        stored_result = result_service.store_process_result(result)
    except ValueError as exc:
        logger.exception("Invalid process result payload: request_id=%s", result.get("request_id"))
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    return VoiceProcessResponse.model_validate(stored_result)


# text/translate graph 결과를 FastAPI 오디오 응답 또는 HTTP 에러로 변환한다.
def _build_text_translate_http_response(result: dict) -> Response:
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
        "Text translate TTS completed: user_id=%s, voice_id=%s, text_len=%d, target_lang=%s, translated_len=%d, audio_bytes=%d",
        result.get("user_id"),
        voice_id,
        len(source_text),
        result.get("target_lang"),
        len(translated_text),
        len(audio_bytes),
    )

    headers = result.get("response_headers") or {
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


# /process 요청의 상태 전이와 복구 경로를 LangGraph로 조립한다.
@router.post("/process", response_model=VoiceProcessResponse)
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
    request_id = _new_request_id()
    temp_path = os.path.join(settings.UPLOAD_DIR, f"{user_id}_{request_id}_temp{ext}")

    with open(temp_path, "wb") as buffer:
        shutil.copyfileobj(audio.file, buffer)

# 먼저 요청 지문을 생성하여 캐시된 결과가 있는지 확인한다. 캐시된 결과가 있으면 재사용하고, 없으면 워크플로우를 실행한다.
    try:
        request_fingerprint = result_service.build_process_fingerprint(
            user_id=user_id,
            target_lang=target_lang,
            domain=domain,
            glossary_terms=glossary_terms,
            audio_path=temp_path,
        )
        cached_result = result_service.get_cached_process_result(
            fingerprint=request_fingerprint,
            user_id=user_id,
        )
        if cached_result:
            logger.info(
                "Reusing cached process result: user_id=%s, request_id=%s",
                user_id,
                cached_result.get("requestId"),
            )
            return VoiceProcessResponse.model_validate(cached_result)

        result = run_voice_process_workflow(
            {
                "request_id": request_id,
                "request_fingerprint": request_fingerprint,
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
        return _build_process_json_response(result)
    finally:
        _cleanup_process_files(temp_path, ext)


# /results/{request_id}/audio 엔드포인트에서 처리 결과 오디오 파일을 반환한다. 결과가 없거나 접근 권한이 없는 경우 적절한 HTTP 에러를 반환한다.
@internal_router.get("/internal/results/{request_id}/audio")
def get_process_result_audio(
    request_id: str,
    current_user: dict = Depends(get_current_user),
):
    try:
        audio_path, mime_type = result_service.get_process_result_audio(
            request_id=request_id,
            user_id=current_user["id"],
        )
    except result_service.InvalidResultKeyError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except result_service.ResultNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except result_service.ResultAccessDeniedError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc

    return FileResponse(audio_path, media_type=mime_type)


# text/translate graph 결과를 FastAPI 오디오 응답 또는 HTTP 에러로 변환한다.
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


# /text/translate 요청의 payload 모델 정의
@router.post("/text/translate")
def process_text_translate_to_my_voice(
    payload: TextTranslateToSpeechRequest,
    current_user: dict = Depends(get_current_user),
):
    user_id = current_user["id"]
    result = run_text_translate_workflow(
        {
            "request_id": _new_request_id(),
            "route": "text_translate",
            "user_id": user_id,
            "input_text": payload.text,
            "target_lang": payload.target_lang,
            "domain": payload.domain,
            "glossary_terms": payload.glossary or [],
            "should_back_translate": True,
            "status": "running",
        }
    )
    return _build_text_translate_http_response(result)
