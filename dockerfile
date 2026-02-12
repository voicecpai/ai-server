# 1. 가볍고 호환성 좋은 Python 3.10 슬림 버전 사용
FROM python:3.10-slim

# 2. 작업 디렉토리 설정 (컨테이너 내부 경로)
WORKDIR /app

# 3. [필수] 오디오 처리를 위한 시스템 패키지(ffmpeg) 설치
# pydub과 whisper는 이 친구가 없으면 작동하지 않습니다.
RUN apt-get update && apt-get install -y \
    ffmpeg \
    git \
    && rm -rf /var/lib/apt/lists/*

# 4. 의존성 파일 먼저 복사 (캐시 효율을 위해)
COPY requirements.txt .

# 5. 파이썬 라이브러리 설치
RUN pip install --no-cache-dir -r requirements.txt

# 6. 나머지 소스 코드 전체 복사
COPY . .

# 7. 실행 명령어 (Uvicorn 실행)
# app 폴더 안의 main.py의 app 객체를 실행
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]