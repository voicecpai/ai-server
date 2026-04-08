from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.services import voice_service


# Graph 내부 예외를 workflow 상태로 승격하기 위한 공통 에러 타입.
@dataclass
class WorkflowError(Exception):
    code: str
    message: str
    status_code: int

    def __str__(self) -> str:
        return self.message


## 입력 검증 실패를 graph 레벨 에러로 표현한다.
class InputValidationError(WorkflowError):
    def __init__(self, message: str):
        super().__init__("INPUT_VALIDATION_ERROR", message, 400)


## 오디오 전처리 실패를 구분하기 위한 에러다.
class AudioConversionError(WorkflowError):
    def __init__(self, message: str):
        super().__init__("AUDIO_CONVERSION_ERROR", message, 500)


## STT 단계 실패를 구분하기 위한 에러다.
class STTWorkflowError(WorkflowError):
    def __init__(self, message: str):
        super().__init__("STT_ERROR", message, 502)


## 번역 또는 역번역 실패를 구분하기 위한 에러다.
class TranslationWorkflowError(WorkflowError):
    def __init__(self, message: str):
        super().__init__("TRANSLATION_ERROR", message, 502)


## 역번역 기반 품질 평가가 기준 이하일 때 명시적으로 전달한다.
class TranslationQualityWorkflowError(WorkflowError):
    def __init__(self, message: str):
        super().__init__("TRANSLATION_QUALITY_LOW", message, 422)


## ElevenLabs 커스텀 보이스 한도 초과를 명시적으로 전달한다.
class VoiceLimitWorkflowError(WorkflowError):
    def __init__(self, message: str):
        super().__init__("VOICE_LIMIT_REACHED", message, 409)


## 등록된 voice_id가 없어 다시 음성 등록이 필요한 상황을 나타낸다.
class VoiceRegistrationRequiredError(WorkflowError):
    def __init__(self, message: str):
        super().__init__("VOICE_REGISTRATION_REQUIRED", message, 409)


## TTS 생성 또는 스트림 수신 실패를 구분하기 위한 에러다.
class TTSWorkflowError(WorkflowError):
    def __init__(self, message: str):
        super().__init__("TTS_ERROR", message, 502)


# 서비스/인프라 예외를 workflow 에러 코드 체계로 변환한다.
def map_exception_to_workflow_error(exc: Exception) -> WorkflowError:
    if isinstance(exc, WorkflowError):
        return exc
    if isinstance(exc, voice_service.VoiceLimitReachedError):
        return VoiceLimitWorkflowError(str(exc))
    if isinstance(exc, voice_service.TTSServiceError):
        return TTSWorkflowError(str(exc))
    return WorkflowError("INTERNAL_ERROR", str(exc), 500)


# graph 실행 실패를 endpoint가 읽기 쉬운 상태 객체로 바꾼다.
def build_error_state(state: dict[str, Any], exc: Exception) -> dict[str, Any]:
    workflow_error = map_exception_to_workflow_error(exc)
    next_state = dict(state)
    next_state.update(
        {
            "status": "failed",
            "error_code": workflow_error.code,
            "error_message": workflow_error.message,
        }
    )
    return next_state


# workflow 에러 코드를 HTTP status로 매핑한다.
def get_status_code_for_error_code(error_code: str | None) -> int:
    if error_code == "INPUT_VALIDATION_ERROR":
        return 400
    if error_code == "TRANSLATION_QUALITY_LOW":
        return 422
    if error_code in {"VOICE_LIMIT_REACHED", "VOICE_REGISTRATION_REQUIRED"}:
        return 409
    if error_code in {"STT_ERROR", "TRANSLATION_ERROR", "TTS_ERROR"}:
        return 502
    return 500
