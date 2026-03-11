from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.services import voice_service


@dataclass
class WorkflowError(Exception):
    code: str
    message: str
    status_code: int

    def __str__(self) -> str:
        return self.message


class InputValidationError(WorkflowError):
    def __init__(self, message: str):
        super().__init__("INPUT_VALIDATION_ERROR", message, 400)


class AudioConversionError(WorkflowError):
    def __init__(self, message: str):
        super().__init__("AUDIO_CONVERSION_ERROR", message, 500)


class STTWorkflowError(WorkflowError):
    def __init__(self, message: str):
        super().__init__("STT_ERROR", message, 502)


class TranslationWorkflowError(WorkflowError):
    def __init__(self, message: str):
        super().__init__("TRANSLATION_ERROR", message, 502)


class VoiceLimitWorkflowError(WorkflowError):
    def __init__(self, message: str):
        super().__init__("VOICE_LIMIT_REACHED", message, 409)


class TTSWorkflowError(WorkflowError):
    def __init__(self, message: str):
        super().__init__("TTS_ERROR", message, 502)


def map_exception_to_workflow_error(exc: Exception) -> WorkflowError:
    if isinstance(exc, WorkflowError):
        return exc
    if isinstance(exc, voice_service.VoiceLimitReachedError):
        return VoiceLimitWorkflowError(str(exc))
    if isinstance(exc, voice_service.TTSServiceError):
        return TTSWorkflowError(str(exc))
    return WorkflowError("INTERNAL_ERROR", str(exc), 500)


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
