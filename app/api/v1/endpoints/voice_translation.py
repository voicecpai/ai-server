# Voice Translation API
# Controller 기능

import os
import shutil
import urllib.parse
from fastapi import APIRouter, UploadFile, File, Form, Depends, HTTPException
from fastapi.responses import StreamingResponse

from app.core.config import settings
from app.core.security import get_current_user
from app.services import audio_service, stt_service, translation_service, voice_service

router = APIRouter()

@router.post("/process")
async def process_voice_translation(
    target_lang: str = Form(...),
    audio: UploadFile = File(...),
    current_user: dict = Depends(get_current_user) # Spring JWT 검증
):
    """
    [Main Logic]
    1. Audio Upload -> 2. STT -> 3. Translate -> 4. Voice Clone -> 5. TTS Stream
    """
    user_id = current_user["id"]
    
    # 1. 파일 임시 저장
    ext = os.path.splitext(audio.filename)[1].lower()
    temp_path = os.path.join(settings.UPLOAD_DIR, f"{user_id}_temp{ext}")
    
    with open(temp_path, "wb") as buffer:
        shutil.copyfileobj(audio.file, buffer)

    try:
        # 2. 오디오 변환 (WebM -> Wav)
        if ext == ".webm":
            wav_path = audio_service.convert_webm_to_wav(temp_path)
            voice_sample_path = wav_path
        else:
            voice_sample_path = temp_path

        # 3. STT (Speech to Text)
        source_text = stt_service.transcribe_audio(voice_sample_path)
        if not source_text:
            raise HTTPException(status_code=400, detail="음성을 인식할 수 없습니다.")

        # 4. Translation (GPT)
        translated_text = translation_service.translate_text(source_text, target_lang)

        # 5. Voice Cloning (ElevenLabs) - 기존 ID 재사용 or 생성
        voice_id = voice_service.get_or_create_voice_id(user_id, voice_sample_path)

        # 6. TTS Streaming
        audio_stream = voice_service.stream_speech(translated_text, voice_id)

        # 응답 헤더에 메타데이터 포함 (URL Encoding 필수)
        headers = {
            "X-Source-Text": urllib.parse.quote(source_text),
            "X-Translated-Text": urllib.parse.quote(translated_text),
            "X-Voice-ID": voice_id
        }

        return StreamingResponse(
            audio_stream, 
            media_type="audio/mpeg",
            headers=headers
        )

    except Exception as e:
        print(f"Error processing voice: {e}")
        raise HTTPException(status_code=500, detail=str(e))
        
    finally:
        # (선택) 임시 파일 정리 로직 추가 가능
        pass