# 오디오 변환 담당

import os
from pydub import AudioSegment
from app.core.config import settings

# WebM 업로드 파일을 Whisper와 voice clone에 맞는 WAV로 변환한다.
def convert_webm_to_wav(webm_path: str) -> str:
    try:
        filename = os.path.splitext(os.path.basename(webm_path))[0]
        wav_path = os.path.join(settings.UPLOAD_DIR, f"{filename}.wav")
        
        audio = AudioSegment.from_file(webm_path)
        # OpenAI Whisper 최적화 (Mono, 16kHz)
        audio = audio.set_channels(1).set_frame_rate(16000)
        audio.export(wav_path, format="wav")
        
        return wav_path
    except Exception as e:
        print(f"❌ 오디오 변환 실패: {e}")
        raise RuntimeError("Audio conversion failed") from e
