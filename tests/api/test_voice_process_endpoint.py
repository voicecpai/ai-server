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
from app.services import result_service


class VoiceProcessEndpointTests(unittest.TestCase):
    def setUp(self):
        app.dependency_overrides[get_current_user] = lambda: {"id": "user-123"}
        self.client = TestClient(app)

    def tearDown(self):
        app.dependency_overrides.clear()

    def test_process_uses_workflow_result_and_cleans_temp_file(self):
        fixed_uuid = uuid.UUID("12345678-1234-5678-1234-567812345678")
        full_request_id = fixed_uuid.hex
        temp_path = os.path.join(settings.UPLOAD_DIR, f"user-123_{full_request_id}_temp.webm")

        workflow_result = {
            "request_id": full_request_id,
            "status": "completed",
            "user_id": "user-123",
            "voice_id": "voice-abc",
            "source_text": "안녕하세요",
            "detected_source_language": "ko",
            "translated_text": "Hello",
            "back_translated_text": "안녕하세요",
            "audio_bytes": b"mp3-bytes",
        }
        stored_result = {
            "requestId": full_request_id,
            "voiceId": "voice-abc",
            "detectedSourceLanguage": "ko",
            "sourceText": "안녕하세요",
            "translatedText": "Hello",
            "backTranslatedText": "안녕하세요",
            "audio": {
                "url": f"/internal/results/{full_request_id}/audio",
                "mimeType": "audio/mpeg",
            },
        }

        with patch("app.api.v1.endpoints.voice_translation.uuid.uuid4", return_value=fixed_uuid):
            with patch(
                "app.api.v1.endpoints.voice_translation.result_service.build_process_fingerprint",
                return_value="fingerprint-123",
            ) as fingerprint_mock:
                with patch(
                    "app.api.v1.endpoints.voice_translation.result_service.get_cached_process_result",
                    return_value=None,
                ) as cached_result_mock:
                    with patch(
                        "app.api.v1.endpoints.voice_translation.run_voice_process_workflow",
                        return_value=workflow_result,
                    ) as workflow_mock:
                        with patch(
                            "app.api.v1.endpoints.voice_translation.result_service.store_process_result",
                            return_value=stored_result,
                        ) as store_result_mock:
                            response = self.client.post(
                                "/api/v1/voice/process",
                                data={"target_lang": "English"},
                                files={"audio": ("sample.webm", b"fake-audio", "audio/webm")},
                            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["content-type"], "application/json")
        self.assertEqual(response.json(), stored_result)
        self.assertFalse(os.path.exists(temp_path))
        fingerprint_mock.assert_called_once()
        cached_result_mock.assert_called_once_with(fingerprint="fingerprint-123", user_id="user-123")
        workflow_mock.assert_called_once()
        store_result_mock.assert_called_once_with(workflow_result)
        self.assertEqual(workflow_mock.call_args.args[0]["request_id"], full_request_id)
        self.assertEqual(workflow_mock.call_args.args[0]["temp_path"], temp_path)

    def test_process_reuses_cached_result_without_running_workflow(self):
        fixed_uuid = uuid.UUID("12345678-1234-5678-1234-567812345678")
        temp_path = os.path.join(settings.UPLOAD_DIR, f"user-123_{fixed_uuid.hex}_temp.webm")
        cached_result = {
            "requestId": "cached-1234",
            "voiceId": "voice-abc",
            "detectedSourceLanguage": "ko",
            "sourceText": "안녕하세요",
            "translatedText": "Hello",
            "backTranslatedText": "안녕하세요",
            "audio": {
                "url": "/internal/results/cached-1234/audio",
                "mimeType": "audio/mpeg",
            },
        }

        with patch("app.api.v1.endpoints.voice_translation.uuid.uuid4", return_value=fixed_uuid):
            with patch(
                "app.api.v1.endpoints.voice_translation.result_service.build_process_fingerprint",
                return_value="fingerprint-123",
            ) as fingerprint_mock:
                with patch(
                    "app.api.v1.endpoints.voice_translation.result_service.get_cached_process_result",
                    return_value=cached_result,
                ) as cached_result_mock:
                    with patch(
                        "app.api.v1.endpoints.voice_translation.run_voice_process_workflow",
                    ) as workflow_mock:
                        response = self.client.post(
                            "/api/v1/voice/process",
                            data={"target_lang": "English"},
                            files={"audio": ("sample.webm", b"fake-audio", "audio/webm")},
                        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), cached_result)
        self.assertFalse(os.path.exists(temp_path))
        fingerprint_mock.assert_called_once()
        cached_result_mock.assert_called_once_with(fingerprint="fingerprint-123", user_id="user-123")
        workflow_mock.assert_not_called()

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

    def test_text_translate_uses_workflow_result(self):
        fixed_uuid = uuid.UUID("12345678-1234-5678-1234-567812345678")
        workflow_result = {
            "status": "completed",
            "user_id": "user-123",
            "target_lang": "English",
            "voice_id": "voice-abc",
            "source_text": "안녕하세요",
            "translated_text": "Hello",
            "back_translated_text": "안녕하세요",
            "audio_bytes": b"translated-audio",
            "response_headers": {
                "X-Voice-ID": "voice-abc",
                "X-Source-Text": "source",
                "X-Translated-Text": "translated",
                "X-Back-Translated-Text": "back-translated",
            },
        }

        with patch("app.api.v1.endpoints.voice_translation.uuid.uuid4", return_value=fixed_uuid):
            with patch(
                "app.api.v1.endpoints.voice_translation.run_text_translate_workflow",
                return_value=workflow_result,
            ) as workflow_mock:
                response = self.client.post(
                    "/api/v1/voice/text/translate",
                    json={
                        "text": "안녕하세요",
                        "target_lang": "English",
                        "domain": "travel",
                        "glossary": [{"sourceTerm": "안녕하세요", "targetTerm": "Hello"}],
                    },
                )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b"translated-audio")
        self.assertEqual(response.headers["x-voice-id"], "voice-abc")
        self.assertEqual(response.headers["x-source-text"], "source")
        self.assertEqual(response.headers["x-translated-text"], "translated")
        self.assertEqual(response.headers["x-back-translated-text"], "back-translated")
        workflow_mock.assert_called_once()
        self.assertEqual(
            workflow_mock.call_args.args[0]["request_id"],
            fixed_uuid.hex,
        )

    def test_text_translate_maps_voice_registration_error_to_http_409(self):
        with patch(
            "app.api.v1.endpoints.voice_translation.run_text_translate_workflow",
            return_value={
                "status": "failed",
                "error_code": "VOICE_REGISTRATION_REQUIRED",
                "error_message": "등록된 voice_id가 없습니다. 먼저 /process로 음성을 등록해주세요.",
            },
        ):
            response = self.client.post(
                "/api/v1/voice/text/translate",
                json={
                    "text": "안녕하세요",
                    "target_lang": "English",
                },
            )

        self.assertEqual(response.status_code, 409)
        self.assertEqual(
            response.json()["detail"],
            "등록된 voice_id가 없습니다. 먼저 /process로 음성을 등록해주세요.",
        )

    def test_internal_result_audio_returns_file_response(self):
        audio_path = os.path.join(settings.RESULTS_DIR, "test-audio.mp3")
        with open(audio_path, "wb") as audio_file:
            audio_file.write(b"stored-audio")

        try:
            with patch(
                "app.api.v1.endpoints.voice_translation.result_service.get_process_result_audio",
                return_value=(audio_path, "audio/mpeg"),
            ) as audio_mock:
                response = self.client.get("/internal/results/request-123/audio")
        finally:
            if os.path.exists(audio_path):
                os.remove(audio_path)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b"stored-audio")
        self.assertEqual(response.headers["content-type"], "audio/mpeg")
        audio_mock.assert_called_once_with(request_id="request-123", user_id="user-123")

    def test_internal_result_audio_returns_json_error_when_result_is_missing(self):
        with patch(
            "app.api.v1.endpoints.voice_translation.result_service.get_process_result_audio",
            side_effect=result_service.ResultNotFoundError("요청 결과를 찾을 수 없습니다."),
        ):
            response = self.client.get("/internal/results/request-123/audio")

        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["detail"], "요청 결과를 찾을 수 없습니다.")

    def test_internal_result_audio_returns_json_error_when_access_is_denied(self):
        with patch(
            "app.api.v1.endpoints.voice_translation.result_service.get_process_result_audio",
            side_effect=result_service.ResultAccessDeniedError("요청 결과에 접근할 수 없습니다."),
        ):
            response = self.client.get("/internal/results/request-123/audio")

        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["detail"], "요청 결과에 접근할 수 없습니다.")


if __name__ == "__main__":
    unittest.main()
