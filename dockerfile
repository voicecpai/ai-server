# 1. 가볍고 안정적인 Python 3.10 슬림 버전 사용
FROM python:3.10-slim

# 2. 작업 디렉토리 설정
WORKDIR /app

# 3. [중요] 시스템 의존성 설치 (FFmpeg 필수!)
# pydub과 whisper가 오디오 파일을 다루려면 ffmpeg가 꼭 필요합니다.
RUN apt-get update && apt-get install -y \
    ffmpeg \
    git \
    && rm -rf /var/lib/apt/lists/*

# 4. 의존성 파일 복사 및 설치
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# 5. 소스 코드 전체 복사
COPY . .

# 6. 실행 명령어 (Uvicorn)
# 호스트는 반드시 0.0.0.0 이어야 도커 외부(스프링)에서 접속 가능
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]