from __future__ import annotations

from dataclasses import dataclass
import logging
import os

# OpenAI Whisper
from openai import OpenAI

from app.core.config import settings

logger = logging.getLogger(__name__)


@dataclass
class TranscriptionResult:
    text: str
    detected_language: str | None = None


# STT 호출 시점에만 OpenAI 클라이언트를 만들고 API 키 설정을 검증한다.
def _get_client() -> OpenAI:
    if not settings.OPENAI_API_KEY:
        raise RuntimeError("OPENAI_API_KEY is not configured")
    return OpenAI(api_key=settings.OPENAI_API_KEY)


# 로컬 오디오 파일을 Whisper에 보내 텍스트와 감지 언어를 추출한다.
def transcribe_audio(file_path: str) -> TranscriptionResult:
    try:
        if not os.path.exists(file_path):
            raise FileNotFoundError(f"Audio file not found: {file_path}")
        if os.path.getsize(file_path) == 0:
            raise ValueError("Audio file is empty")

        with open(file_path, "rb") as audio_file:
            transcript = _get_client().audio.transcriptions.create(
                model="whisper-1",
                file=audio_file,
                response_format="verbose_json",
            )
        return TranscriptionResult(
            text=transcript.text.strip(),
            detected_language=getattr(transcript, "language", None),
        )
    except Exception as exc:
        logger.exception("STT transcription failed: file_path=%s", file_path)
        raise RuntimeError(f"STT transcription failed: {exc}") from exc
