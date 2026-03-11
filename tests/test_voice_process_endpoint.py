import os
import unittest
import uuid
from unittest.mock import patch

os.environ.setdefault("OPENAI_API_KEY", "test-openai-key")
os.environ.setdefault("ELEVENLABS_API_KEY", "test-elevenlabs-key")

from fastapi.testclient import TestClient

from app.core.config import settings
from app.core.security import get_current_user
from app.main import app


class VoiceProcessEndpointTests(unittest.TestCase):
    def setUp(self):
        app.dependency_overrides[get_current_user] = lambda: {"id": "user-123"}
        self.client = TestClient(app)

    def tearDown(self):
        app.dependency_overrides.clear()

    def test_process_uses_workflow_result_and_cleans_temp_file(self):
        fixed_uuid = uuid.UUID("12345678-1234-5678-1234-567812345678")
        temp_path = os.path.join(settings.UPLOAD_DIR, "user-123_12345678_temp.webm")

        workflow_result = {
            "status": "completed",
            "user_id": "user-123",
            "voice_id": "voice-abc",
            "source_text": "안녕하세요",
            "translated_text": "Hello",
            "back_translated_text": "안녕하세요",
            "audio_bytes": b"mp3-bytes",
            "response_headers": {
                "X-Source-Text": "%EC%95%88%EB%85%95%ED%95%98%EC%84%B8%EC%9A%94",
                "X-Translated-Text": "Hello",
                "X-Back-Translated-Text": "%EC%95%88%EB%85%95%ED%95%98%EC%84%B8%EC%9A%94",
                "X-Voice-ID": "voice-abc",
            },
        }

        with patch("app.api.v1.endpoints.voice_translation.uuid.uuid4", return_value=fixed_uuid):
            with patch(
                "app.api.v1.endpoints.voice_translation.run_voice_process_workflow",
                return_value=workflow_result,
            ) as workflow_mock:
                response = self.client.post(
                    "/api/v1/voice/process",
                    data={"target_lang": "English"},
                    files={"audio": ("sample.webm", b"fake-audio", "audio/webm")},
                )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b"mp3-bytes")
        self.assertEqual(response.headers["content-type"], "audio/mpeg")
        self.assertEqual(response.headers["x-voice-id"], "voice-abc")
        self.assertFalse(os.path.exists(temp_path))
        workflow_mock.assert_called_once()

    def test_process_maps_workflow_failure_to_http_error(self):
        with patch(
            "app.api.v1.endpoints.voice_translation.run_voice_process_workflow",
            return_value={
                "status": "failed",
                "error_code": "TRANSLATION_ERROR",
                "error_message": "번역 실패: upstream timeout",
            },
        ):
            response = self.client.post(
                "/api/v1/voice/process",
                data={"target_lang": "English"},
                files={"audio": ("sample.webm", b"fake-audio", "audio/webm")},
            )

        self.assertEqual(response.status_code, 502)
        self.assertEqual(response.json()["detail"], "번역 실패: upstream timeout")

    def test_process_rejects_invalid_glossary_json(self):
        response = self.client.post(
            "/api/v1/voice/process",
            data={
                "target_lang": "English",
                "glossary_json": "{not-valid-json}",
            },
            files={"audio": ("sample.webm", b"fake-audio", "audio/webm")},
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("glossary_json 파싱 실패", response.json()["detail"])


if __name__ == "__main__":
    unittest.main()
