from __future__ import annotations

from dataclasses import dataclass

# OpenAI Whisper
from openai import OpenAI

from app.core.config import settings

client = OpenAI(api_key=settings.OPENAI_API_KEY)


@dataclass
class TranscriptionResult:
    text: str
    detected_language: str | None = None


def transcribe_audio(file_path: str) -> TranscriptionResult:
    try:
        with open(file_path, "rb") as audio_file:
            transcript = client.audio.transcriptions.create(
                model="whisper-1",
                file=audio_file,
                response_format="verbose_json",
            )
        return TranscriptionResult(
            text=transcript.text.strip(),
            detected_language=getattr(transcript, "language", None),
        )
    except Exception as e:
        print(f"STT Error: {e}")
        raise RuntimeError("STT transcription failed")
