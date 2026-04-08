from __future__ import annotations

import os

from app.graphs.errors import (
    AudioConversionError,
    InputValidationError,
    STTWorkflowError,
    TranslationWorkflowError,
    TranslationQualityWorkflowError,
    TTSWorkflowError,
    VoiceLimitWorkflowError,
    VoiceRegistrationRequiredError,
)
from app.graphs.state import VoiceWorkflowState
from app.services import audio_service, evaluation_service, stt_service, translation_service, voice_service


# 사용자에게 그대로 보여줄 ElevenLabs 보이스 한도 메시지를 만든다.
def _voice_limit_detail(exc: Exception) -> str:
    return (
        "커스텀 목소리 한도(10개)를 초과했습니다. "
        "ElevenLabs에서 기존 목소리를 삭제하거나 요금제를 업그레이드하세요. "
        f"({exc})"
    )


# /process 요청에서 필수 상태와 기본 플래그를 초기화한다.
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
        "should_recreate_stale_voice": True,
        "translation_retry_count": state.get("translation_retry_count", 0),
        "should_retry_translation": False,
    }


# /text/translate 요청의 필수 입력과 기본 상태를 초기화한다.
def initialize_text_translate_request(state: VoiceWorkflowState) -> VoiceWorkflowState:
    input_text = (state.get("input_text") or "").strip()
    target_lang = (state.get("target_lang") or "").strip()

    if not state.get("user_id"):
        raise InputValidationError("user_id 값이 필요합니다.")
    if not input_text:
        raise InputValidationError("text 값이 비어 있습니다.")
    if not target_lang:
        raise InputValidationError("target_lang 값이 비어 있습니다.")

    return {
        "route": "text_translate",
        "status": "running",
        "input_text": input_text,
        "source_text": input_text,
        "target_lang": target_lang,
        "domain": state.get("domain"),
        "glossary_terms": state.get("glossary_terms", []),
        "should_back_translate": state.get("should_back_translate", True),
        "should_recreate_stale_voice": False,
        "stale_voice_detected": False,
        "logs": state.get("logs", []),
        "metrics": state.get("metrics", {}),
        "translation_retry_count": state.get("translation_retry_count", 0),
        "should_retry_translation": False,
    }


# 업로드된 오디오 확장자를 보고 변환 필요 여부를 결정한다.
def detect_audio_format(state: VoiceWorkflowState) -> VoiceWorkflowState:
    temp_path = state["temp_path"]
    original_ext = (state.get("original_ext") or os.path.splitext(temp_path)[1]).lower() or ".webm"
    should_convert_audio = original_ext == ".webm"

    return {
        "original_ext": original_ext,
        "should_convert_audio": should_convert_audio,
        "voice_sample_path": None if should_convert_audio else temp_path,
    }


# WebM 입력을 Whisper/voice clone에 맞는 WAV로 변환한다.
def convert_audio_if_needed(state: VoiceWorkflowState) -> VoiceWorkflowState:
    try:
        wav_path = audio_service.convert_webm_to_wav(state["temp_path"])
    except Exception as exc:
        raise AudioConversionError(f"오디오 변환 실패: {exc}") from exc

    return {
        "wav_path": wav_path,
        "voice_sample_path": wav_path,
    }


# 음성 샘플에서 원문 텍스트를 추출한다.
def transcribe_audio(state: VoiceWorkflowState) -> VoiceWorkflowState:
    voice_sample_path = state.get("voice_sample_path") or state.get("temp_path")
    if not voice_sample_path:
        raise InputValidationError("voice_sample_path 값이 필요합니다.")

    try:
        transcription_result = stt_service.transcribe_audio(voice_sample_path)
    except Exception as exc:
        raise STTWorkflowError(f"음성 인식 실패: {exc}") from exc

    source_text = transcription_result.text.strip()
    if not source_text:
        raise InputValidationError("음성을 인식할 수 없습니다.")

    return {
        "voice_sample_path": voice_sample_path,
        "source_text": source_text,
        "detected_source_language": transcription_result.detected_language,
    }


# 추출된 원문을 대상 언어로 번역한다.
def translate_text(state: VoiceWorkflowState) -> VoiceWorkflowState:
    try:
        translated_text = translation_service.translate_text(
            state["source_text"],
            state["target_lang"],
            domain=state.get("domain"),
            glossary_terms=state.get("glossary_terms"),
            quality_feedback=state.get("translation_quality_reason"),
            retry_count=state.get("translation_retry_count", 0),
        )
    except Exception as exc:
        raise TranslationWorkflowError(f"번역 실패: {exc}") from exc

    return {
        "translated_text": translated_text,
        "should_retry_translation": False,
    }


# 번역 결과를 원문 언어로 다시 옮겨 품질 확인용 텍스트를 남긴다.
def back_translate_text(state: VoiceWorkflowState) -> VoiceWorkflowState:
    try:
        back_translated_text = translation_service.back_translate_text(
            state["translated_text"],
            source_text=state.get("source_text", ""),
            source_language=state.get("detected_source_language"),
        )
    except Exception as exc:
        raise TranslationWorkflowError(f"역번역 실패: {exc}") from exc

    return {
        "back_translated_text": back_translated_text,
    }


# 원문과 역번역을 비교해 품질을 점수화하고, 필요 시 재번역 여부를 결정한다.
def evaluate_translation_quality(state: VoiceWorkflowState) -> VoiceWorkflowState:
    evaluation = evaluation_service.evaluate_translation_quality(
        source_text=state.get("source_text", ""),
        translated_text=state.get("translated_text", ""),
        back_translated_text=state.get("back_translated_text", ""),
        glossary_terms=state.get("glossary_terms"),
    )

    retry_count = state.get("translation_retry_count", 0)
    should_retry = not evaluation["passed"] and retry_count < 1

    if not evaluation["passed"] and not should_retry:
        raise TranslationQualityWorkflowError(
            f"{evaluation['reason']} (score={evaluation['score']:.2f})"
        )

    return {
        "translation_quality_score": evaluation["score"],
        "translation_quality_level": evaluation["level"],
        "translation_quality_reason": evaluation["reason"],
        "translation_quality_passed": evaluation["passed"],
        "should_retry_translation": should_retry,
        "translation_retry_count": retry_count + 1 if should_retry else retry_count,
        "metrics": {
            **state.get("metrics", {}),
            "translation_quality": evaluation.get("metrics", {}),
        },
    }


# 사용자별 저장 voice_id를 조회하고 cloning 필요 여부를 기록한다.
def resolve_voice_id(state: VoiceWorkflowState) -> VoiceWorkflowState:
    voice_id = voice_service.get_voice_id_for_user(state["user_id"])
    return {
        "voice_id": voice_id,
        "voice_id_source": "cache" if voice_id else None,
        "needs_voice_clone": not bool(voice_id),
    }


# voice_id가 반드시 있어야 하는 흐름에서 사용자 보이스 존재를 강제한다.
def require_existing_voice_id(state: VoiceWorkflowState) -> VoiceWorkflowState:
    voice_id = voice_service.get_voice_id_for_user(state["user_id"])
    if not voice_id:
        raise VoiceRegistrationRequiredError(
            "등록된 voice_id가 없습니다. 먼저 /process로 음성을 등록해주세요."
        )

    return {
        "voice_id": voice_id,
        "voice_id_source": "cache",
        "needs_voice_clone": False,
    }


# 등록된 voice가 없을 때 ElevenLabs 커스텀 보이스를 생성한다.
def clone_voice(state: VoiceWorkflowState) -> VoiceWorkflowState:
    voice_sample_path = state.get("voice_sample_path")
    if not voice_sample_path:
        raise InputValidationError("voice cloning에 필요한 voice_sample_path가 없습니다.")

    try:
        voice_id = voice_service.get_or_create_voice_id(state["user_id"], voice_sample_path)
    except voice_service.VoiceLimitReachedError as exc:
        raise VoiceLimitWorkflowError(_voice_limit_detail(exc)) from exc
    except Exception as exc:
        raise TTSWorkflowError(f"voice cloning 실패: {exc}") from exc

    return {
        "voice_id": voice_id,
        "voice_id_source": "cloned",
        "needs_voice_clone": False,
    }


# 번역된 텍스트를 현재 voice_id로 음성 합성한다.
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


# stale voice로 판단되면 저장 voice_id를 재생성한다.
def recreate_voice(state: VoiceWorkflowState) -> VoiceWorkflowState:
    voice_sample_path = state.get("voice_sample_path")
    if not voice_sample_path:
        raise InputValidationError("voice 재생성에 필요한 voice_sample_path가 없습니다.")

    try:
        voice_id = voice_service.recreate_voice_id(state["user_id"], voice_sample_path)
    except voice_service.VoiceLimitReachedError as exc:
        raise VoiceLimitWorkflowError(_voice_limit_detail(exc)) from exc
    except Exception as exc:
        raise TTSWorkflowError(f"voice 재생성 실패: {exc}") from exc

    return {
        "voice_id": voice_id,
        "voice_id_source": "recreated",
        "stale_voice_detected": False,
    }


# endpoint 응답에 필요한 헤더와 완료 상태를 정리한다.
def finalize_response_metadata(state: VoiceWorkflowState) -> VoiceWorkflowState:
    headers = {
        "X-Voice-ID": state["voice_id"] or "",
    }
    if state.get("detected_source_language"):
        headers["X-Detected-Source-Language"] = state["detected_source_language"]

    return {
        "response_headers": headers,
        "status": "completed",
    }


# stale voice를 발견한 텍스트 흐름에서 저장된 voice_id를 제거하고 재등록을 유도한다.
def clear_stale_voice(state: VoiceWorkflowState) -> VoiceWorkflowState:
    if state.get("voice_id"):
        voice_service.delete_voice_id_for_user(state["user_id"])

    return {
        "status": "failed",
        "error_code": "VOICE_REGISTRATION_REQUIRED",
        "error_message": "등록된 voice_id가 없습니다. 먼저 /process로 음성을 등록해주세요.",
        "stale_voice_detected": False,
    }


# workflow 중 생성된 임시 오디오 파일을 정리한다.
def cleanup_temp_files(state: VoiceWorkflowState) -> VoiceWorkflowState:
    for path_key in ("temp_path", "wav_path"):
        path = state.get(path_key)
        if path and os.path.exists(path):
            os.remove(path)
    return {}


# ElevenLabs 스트림 제너레이터를 최종 응답 바이트로 합친다.
def _collect_audio_bytes(audio_stream) -> bytes:
    try:
        return b"".join(chunk for chunk in audio_stream if chunk)
    except voice_service.VoiceNotFoundError:
        raise
    except voice_service.TTSServiceError:
        raise
    except Exception as exc:
        raise TTSWorkflowError(f"TTS 스트림 수신 실패: {exc}") from exc
