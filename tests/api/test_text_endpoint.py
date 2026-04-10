import os
import unittest
from unittest.mock import patch

os.environ.setdefault("OPENAI_API_KEY", "test-openai-key")
os.environ.setdefault("ELEVENLABS_API_KEY", "test-elevenlabs-key")

from fastapi.testclient import TestClient

from app.core.security import get_current_user
from app.main import app
from app.services import voice_service


class TextEndpointTests(unittest.TestCase):
    def setUp(self):
        app.dependency_overrides[get_current_user] = lambda: {"id": "user-123"}
        self.client = TestClient(app)

    def tearDown(self):
        app.dependency_overrides.clear()

    def test_text_returns_audio_for_registered_voice(self):
        with patch(
            "app.api.v1.endpoints.voice_translation.voice_service.get_voice_id_for_user",
            return_value="voice-abc",
        ):
            with patch(
                "app.api.v1.endpoints.voice_translation.voice_service.stream_speech",
                return_value=[b"audio-", b"bytes"],
            ) as stream_mock:
                response = self.client.post(
                    "/api/v1/voice/text",
                    json={"text": "안녕하세요"},
                )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b"audio-bytes")
        self.assertEqual(response.headers["x-voice-id"], "voice-abc")
        stream_mock.assert_called_once_with("안녕하세요", "voice-abc")

    def test_text_clears_stale_voice_and_returns_409(self):
        with patch(
            "app.api.v1.endpoints.voice_translation.voice_service.get_voice_id_for_user",
            return_value="voice-stale",
        ):
            with patch(
                "app.api.v1.endpoints.voice_translation.voice_service.stream_speech",
                side_effect=voice_service.VoiceNotFoundError("missing voice"),
            ):
                with patch(
                    "app.api.v1.endpoints.voice_translation.voice_service.delete_voice_id_for_user",
                ) as delete_mock:
                    response = self.client.post(
                        "/api/v1/voice/text",
                        json={"text": "안녕하세요"},
                    )

        self.assertEqual(response.status_code, 409)
        self.assertEqual(
            response.json()["detail"],
            "등록된 voice_id가 없습니다. 먼저 /process로 음성을 등록해주세요.",
        )
        delete_mock.assert_called_once_with("user-123")

    def test_text_rejects_blank_text(self):
        response = self.client.post(
            "/api/v1/voice/text",
            json={"text": "   "},
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["detail"], "text 값이 비어 있습니다.")


if __name__ == "__main__":
    unittest.main()
