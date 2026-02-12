# OpenAI Whisper
from openai import OpenAI
from app.core.config import settings

client = OpenAI(api_key=settings.OPENAI_API_KEY)

def transcribe_audio(file_path: str) -> str:
    try:
        with open(file_path, "rb") as audio_file:
            transcript = client.audio.transcriptions.create(
                model="whisper-1", 
                file=audio_file,
                language="ko" # 한국어 우선
            )
        return transcript.text
    except Exception as e:
        print(f"STT Error: {e}")
        raise RuntimeError("STT transcription failed")