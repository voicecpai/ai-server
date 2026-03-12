from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from app.api.v1.endpoints import voice_translation 
from app.core.config import settings

app = FastAPI(title="VoicePlan AI Server")

# CORS 설정 (Spring Boot 서버에서의 요청 허용)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "https://voicetwin-front.vercel.app",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=[
        "X-Detected-Source-Language",
        "X-Voice-ID",
        "Content-Type",
    ],
)

# 정적 파일 (생성된 오디오 접근용)
app.mount("/uploads", StaticFiles(directory=settings.UPLOAD_DIR), name="uploads")

# 라우터 등록
app.include_router(
    voice_translation.router, 
    prefix="/api/v1/voice", 
    tags=["Voice Translation"]
)
app.include_router(
    voice_translation.internal_router,
    tags=["Voice Translation Internal"],
)

@app.get("/health")
def health_check():
    return {"status": "ok", "service": "FastAPI AI Server"}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=True)
