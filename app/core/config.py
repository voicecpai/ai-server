# 환경설정 관리
# 하드코딩된 key 들 관리

import os
from dotenv import load_dotenv

load_dotenv()

class Settings:
    # Spring Boot와 공유하는 JWT 설정
    JWT_SECRET_KEY: str = os.getenv("JWT_SECRET_KEY", "").strip() # Spring의 secret값과 동일해야 함
    # 단일 값(HS256) 또는 콤마 구분(HS256,HS512) 모두 허용
    _jwt_algorithms_raw: str = os.getenv("JWT_ALGORITHMS", os.getenv("JWT_ALGORITHM", "HS256,HS512"))
    JWT_ALGORITHMS: list[str] = [alg.strip() for alg in _jwt_algorithms_raw.split(",") if alg.strip()]
    # 호환용: 기존 코드가 JWT_ALGORITHM을 참조해도 첫 번째 알고리즘을 사용
    JWT_ALGORITHM: str = JWT_ALGORITHMS[0]
    # Spring에서 secret을 Base64로 관리할 때 true
    JWT_SECRET_IS_BASE64: bool = os.getenv("JWT_SECRET_IS_BASE64", "false").lower() in ("1", "true", "yes", "y")
    
    # OpenAI & ElevenLabs
    OPENAI_API_KEY: str = os.getenv("OPENAI_API_KEY")
    ELEVENLABS_API_KEY: str = os.getenv("ELEVENLABS_API_KEY")
    
    # 경로 설정
    BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    UPLOAD_DIR = os.path.join(BASE_DIR, "uploads")
    RESULTS_DIR: str = os.getenv("RESULTS_DIR", os.path.join(BASE_DIR, "internal_results"))
    VOICE_DB_PATH: str = os.getenv("VOICE_DB_PATH", os.path.join(BASE_DIR, "data", "voice_map.db"))
    
    # 디렉토리 자동 생성
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    os.makedirs(RESULTS_DIR, exist_ok=True)
    _voice_db_dir = os.path.dirname(VOICE_DB_PATH)
    if _voice_db_dir:
        os.makedirs(_voice_db_dir, exist_ok=True)

settings = Settings()
