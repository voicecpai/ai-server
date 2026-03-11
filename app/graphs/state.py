from __future__ import annotations

from typing import Any, Literal, TypedDict


class VoiceWorkflowState(TypedDict, total=False):
    request_id: str
    route: Literal["process", "text", "text_translate"]
    user_id: str

    input_text: str
    target_lang: str
    domain: str | None
    glossary_terms: list[dict[str, Any]]

    original_filename: str
    original_ext: str
    temp_path: str
    wav_path: str | None
    voice_sample_path: str | None

    source_text: str
    detected_source_language: str | None
    translated_text: str
    back_translated_text: str

    voice_id: str | None
    voice_id_source: Literal["cache", "cloned", "recreated"] | None
    response_headers: dict[str, str]

    audio_bytes: bytes

    should_convert_audio: bool
    should_back_translate: bool
    needs_voice_clone: bool
    stale_voice_detected: bool
    should_recreate_stale_voice: bool

    status: Literal["running", "completed", "failed"]
    error_code: str | None
    error_message: str | None
    logs: list[str]
    metrics: dict[str, Any]
