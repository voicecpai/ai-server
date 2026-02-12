# 환경설정 관리
# 하드코딩된 key 들 관리

import os
from dotenv import load_dotenv

load_dotenv()

class Settings:
    # Spring Boot와 공유하는 JWT 설정
    JWT_SECRET_KEY: str = os.getenv("JWT_SECRET_KEY", "RANDOM_SECRET_KEY") # Spring의 secret값과 동일해야 함
    JWT_ALGORITHM: str = "HS256"
    
    # OpenAI & ElevenLabs
    OPENAI_API_KEY: str = os.getenv("OPENAI_API_KEY")
    ELEVENLABS_API_KEY: str = os.getenv("ELEVENLABS_API_KEY")
    
    # 경로 설정
    BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    UPLOAD_DIR = os.path.join(BASE_DIR, "uploads")
    
    # 디렉토리 자동 생성
    os.makedirs(UPLOAD_DIR, exist_ok=True)

settings = Settings()