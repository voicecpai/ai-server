import os
from fastapi import APIRouter, HTTPException
from app.clients.slack_client import SlackClient

router = APIRouter(prefix="/notify", tags=["Notify"]) # 알림 태그


@router.post("", summary="Slack 알림 전송")
def notify():
    channel_id = os.getenv("SLACK_CHANNEL_ID")
    if not channel_id:
        raise HTTPException(status_code=500, detail="SLACK_CHANNEL_ID is not set")

    slack = SlackClient()
    slack.send_message(
        channel=channel_id,
        text="⏰ 테스트 알림입니다. FastAPI에서 전송되었습니다."
    )

    return {"ok": True}
