# Voice Translation API (FastAPI)

FastAPI 기반의 오디오 처리 서버입니다.  
업로드한 음성을 텍스트로 변환(STT)하고, 목표 언어로 번역한 뒤, 음성 합성(TTS) 결과를 스트리밍으로 반환합니다.

## Features
- 음성 파일 업로드 처리 (`multipart/form-data`)
- STT (OpenAI Whisper, 원문 언어 자동 감지)
- 번역 (OpenAI Chat Completions)
- 음성 클로닝 + TTS 스트리밍 (ElevenLabs)
- JWT Bearer 토큰 기반 인증

## Tech Stack
- Python 3.12+
- FastAPI
- Uvicorn
- Poetry
- OpenAI API
- ElevenLabs API

## API

### Health Check
- `GET /health`

응답 예시:
```json
{
  "status": "ok",
  "service": "FastAPI AI Server"
}
```

### Voice Translation
- `POST /api/v1/voice/process`
- `Authorization: Bearer <JWT>`
- `Content-Type: multipart/form-data`

폼 필드:
- `target_lang` (string): 번역 대상 언어 (예: `English`, `Japanese`)
- `audio` (file): 입력 음성 파일

처리 흐름:
1. 업로드 파일 저장
2. 필요 시 WebM -> WAV 변환
3. STT 및 원문 언어 자동 감지
4. 번역
5. 원문 언어 기준 역번역
6. 사용자 음성 클로닝(최초 1회) 또는 기존 voice ID 재사용
7. TTS 오디오 생성 및 결과 리소스 저장
8. 메타데이터 JSON 응답

응답:
```json
{
  "requestId": "12345678",
  "voiceId": "voice-abc",
  "detectedSourceLanguage": "ko",
  "sourceText": "원문",
  "translatedText": "번역문",
  "backTranslatedText": "역번역문",
  "audio": {
    "url": "/internal/results/12345678/audio",
    "mimeType": "audio/mpeg"
  }
}
```

오디오 조회:
- `GET /internal/results/{requestId}/audio`
- `Authorization: Bearer <JWT>`
- 요청 사용자와 결과를 생성한 사용자가 같아야 접근 가능

### Text To My Voice
- `POST /api/v1/voice/text`
- `Authorization: Bearer <JWT>`
- `Content-Type: application/json`

요청 바디:
```json
{
  "text": "원하는 문장을 입력하세요."
}
```

동작:
1. JWT의 `sub`(user id)로 voice_id 조회
2. voice_id가 있으면 ElevenLabs TTS 스트리밍 반환
3. voice_id가 없으면 `409` 반환 (먼저 `/process`로 등록 필요)

## Project Structure
```text
app/
  main.py
  core/
    config.py
    security.py
  services/
    audio_service.py
    stt_service.py
    translation_service.py
    voice_service.py
  app/api/v1/endpoints/
    voice_translation.py
```

## Docs
- [docs/README.md](docs/README.md)
- [docs/Summary.md](docs/Summary.md)
- [docs/Detail.md](docs/Detail.md)
- [docs/Diagram.md](docs/Diagram.md)
- [docs/State.md](docs/State.md)
- [docs/Langgraph.md](docs/Langgraph.md)

## Setup

### 1) Install dependencies
```bash
poetry install
```

### 2) Create environment file
`.env` 파일을 생성하고 아래 값을 설정하세요.

```env
OPENAI_API_KEY=your_openai_api_key
ELEVENLABS_API_KEY=your_elevenlabs_api_key
JWT_SECRET_KEY=your_jwt_secret_key
```

### 3) Run server
```bash
poetry run uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

## Notes
- JWT secret은 토큰 발급 서버(Spring 등)와 동일해야 합니다.
- 업로드 파일은 `uploads/` 디렉터리에 저장됩니다.
- ElevenLabs voice ID 매핑은 `uploads/voice_map.db`(SQLite)에 저장됩니다.
- 구버전 `uploads/user_voice_map.json`이 있으면 서버 시작 후 최초 조회 시 자동 마이그레이션됩니다.
