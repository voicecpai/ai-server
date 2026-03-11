from __future__ import annotations

import os
import urllib.parse

from app.graphs.errors import (
    AudioConversionError,
    InputValidationError,
    STTWorkflowError,
    TranslationWorkflowError,
    TTSWorkflowError,
    VoiceLimitWorkflowError,
)
from app.graphs.state import VoiceWorkflowState
from app.services import audio_service, stt_service, translation_service, voice_service


def initialize_process_request(state: VoiceWorkflowState) -> VoiceWorkflowState:
    if not state.get("user_id"):
        raise InputValidationError("user_id 값이 필요합니다.")
    if not state.get("temp_path"):
        raise InputValidationError("temp_path 값이 필요합니다.")
    if not state.get("target_lang"):
        raise InputValidationError("target_lang 값이 필요합니다.")

    return {
        "route": "process",
        "status": "running",
        "should_back_translate": state.get("should_back_translate", True),
        "glossary_terms": state.get("glossary_terms", []),
        "logs": state.get("logs", []),
        "metrics": state.get("metrics", {}),
        "stale_voice_detected": False,
        "needs_voice_clone": False,
    }


def detect_audio_format(state: VoiceWorkflowState) -> VoiceWorkflowState:
    temp_path = state["temp_path"]
    original_ext = (state.get("original_ext") or os.path.splitext(temp_path)[1]).lower() or ".webm"
    should_convert_audio = original_ext == ".webm"

    return {
        "original_ext": original_ext,
        "should_convert_audio": should_convert_audio,
        "voice_sample_path": None if should_convert_audio else temp_path,
    }


def convert_audio_if_needed(state: VoiceWorkflowState) -> VoiceWorkflowState:
    try:
        wav_path = audio_service.convert_webm_to_wav(state["temp_path"])
    except Exception as exc:
        raise AudioConversionError(f"오디오 변환 실패: {exc}") from exc

    return {
        "wav_path": wav_path,
        "voice_sample_path": wav_path,
    }


def transcribe_audio(state: VoiceWorkflowState) -> VoiceWorkflowState:
    voice_sample_path = state.get("voice_sample_path") or state.get("temp_path")
    if not voice_sample_path:
        raise InputValidationError("voice_sample_path 값이 필요합니다.")

    try:
        source_text = stt_service.transcribe_audio(voice_sample_path).strip()
    except Exception as exc:
        raise STTWorkflowError(f"음성 인식 실패: {exc}") from exc

    if not source_text:
        raise InputValidationError("음성을 인식할 수 없습니다.")

    return {
        "voice_sample_path": voice_sample_path,
        "source_text": source_text,
    }


def translate_text(state: VoiceWorkflowState) -> VoiceWorkflowState:
    try:
        translated_text = translation_service.translate_text(
            state["source_text"],
            state["target_lang"],
            domain=state.get("domain"),
            glossary_terms=state.get("glossary_terms"),
        )
    except Exception as exc:
        raise TranslationWorkflowError(f"번역 실패: {exc}") from exc

    return {
        "translated_text": translated_text,
    }


def back_translate_text(state: VoiceWorkflowState) -> VoiceWorkflowState:
    try:
        back_translated_text = translation_service.back_translate_text_to_korean(
            state["translated_text"]
        )
    except Exception as exc:
        raise TranslationWorkflowError(f"역번역 실패: {exc}") from exc

    return {
        "back_translated_text": back_translated_text,
    }


def resolve_voice_id(state: VoiceWorkflowState) -> VoiceWorkflowState:
    voice_id = voice_service.get_voice_id_for_user(state["user_id"])
    return {
        "voice_id": voice_id,
        "voice_id_source": "cache" if voice_id else None,
        "needs_voice_clone": not bool(voice_id),
    }


def clone_voice(state: VoiceWorkflowState) -> VoiceWorkflowState:
    voice_sample_path = state.get("voice_sample_path")
    if not voice_sample_path:
        raise InputValidationError("voice cloning에 필요한 voice_sample_path가 없습니다.")

    try:
        voice_id = voice_service.get_or_create_voice_id(state["user_id"], voice_sample_path)
    except voice_service.VoiceLimitReachedError as exc:
        raise VoiceLimitWorkflowError(str(exc)) from exc
    except Exception as exc:
        raise TTSWorkflowError(f"voice cloning 실패: {exc}") from exc

    return {
        "voice_id": voice_id,
        "voice_id_source": "cloned",
        "needs_voice_clone": False,
    }


def synthesize_speech(state: VoiceWorkflowState) -> VoiceWorkflowState:
    voice_id = state.get("voice_id")
    if not voice_id:
        raise InputValidationError("TTS에 필요한 voice_id가 없습니다.")

    try:
        audio_stream = voice_service.stream_speech(state["translated_text"], voice_id)
        audio_bytes = _collect_audio_bytes(audio_stream)
    except voice_service.VoiceNotFoundError:
        return {
            "stale_voice_detected": True,
            "audio_bytes": b"",
        }
    except voice_service.TTSServiceError as exc:
        raise TTSWorkflowError(f"TTS 생성 실패: {exc}") from exc
    except Exception as exc:
        raise TTSWorkflowError(f"TTS 스트림 수신 실패: {exc}") from exc

    if not audio_bytes:
        raise TTSWorkflowError("TTS 오디오 생성에 실패했습니다. (empty audio bytes)")

    return {
        "stale_voice_detected": False,
        "audio_bytes": audio_bytes,
    }


def recreate_voice(state: VoiceWorkflowState) -> VoiceWorkflowState:
    voice_sample_path = state.get("voice_sample_path")
    if not voice_sample_path:
        raise InputValidationError("voice 재생성에 필요한 voice_sample_path가 없습니다.")

    try:
        voice_id = voice_service.recreate_voice_id(state["user_id"], voice_sample_path)
    except voice_service.VoiceLimitReachedError as exc:
        raise VoiceLimitWorkflowError(str(exc)) from exc
    except Exception as exc:
        raise TTSWorkflowError(f"voice 재생성 실패: {exc}") from exc

    return {
        "voice_id": voice_id,
        "voice_id_source": "recreated",
        "stale_voice_detected": False,
    }


def finalize_response_metadata(state: VoiceWorkflowState) -> VoiceWorkflowState:
    headers = {
        "X-Source-Text": urllib.parse.quote(state["source_text"]),
        "X-Translated-Text": urllib.parse.quote(state["translated_text"]),
        "X-Back-Translated-Text": urllib.parse.quote(state.get("back_translated_text", "")),
        "X-Voice-ID": state["voice_id"] or "",
    }

    return {
        "response_headers": headers,
        "status": "completed",
    }


def cleanup_temp_files(state: VoiceWorkflowState) -> VoiceWorkflowState:
    for path_key in ("temp_path", "wav_path"):
        path = state.get(path_key)
        if path and os.path.exists(path):
            os.remove(path)
    return {}


def _collect_audio_bytes(audio_stream) -> bytes:
    try:
        return b"".join(chunk for chunk in audio_stream if chunk)
    except voice_service.VoiceNotFoundError:
        raise
    except voice_service.TTSServiceError:
        raise
    except Exception as exc:
        raise TTSWorkflowError(f"TTS 스트림 수신 실패: {exc}") from exc
