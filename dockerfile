FROM python:3.10-slim

WORKDIR /app

# 시스템 의존성 설치
RUN apt-get update && apt-get install -y \
    ffmpeg \
    git \
    && rm -rf /var/lib/apt/lists/*

# requirements.txt 복사 및 설치
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# 소스 코드 복사 (이때 ai-server 안의 내용이 /app으로 들어감)
COPY . .

# [핵심 수정] PYTHONPATH를 설정하여 'app' 폴더를 모듈로 인식하게 함
ENV PYTHONPATH=/app

# 실행 명령어
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]