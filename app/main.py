from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from app.api.v1.endpoints import voice_translation 
from app.core.config import settings

app = FastAPI(title="VoicePlan AI Server")

# 정적 파일 (생성된 오디오 접근용)
app.mount("/uploads", StaticFiles(directory=settings.UPLOAD_DIR), name="uploads")

# 라우터 등록
app.include_router(
    voice_translation.router, 
    prefix="/api/v1/voice", 
    tags=["Voice Translation"]
)

@app.get("/health")
def health_check():
    return {"status": "ok", "service": "FastAPI AI Server"}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=True)