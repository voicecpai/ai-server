import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("OPENAI_API_KEY", "test-openai-key")
os.environ.setdefault("ELEVENLABS_API_KEY", "test-elevenlabs-key")

from app.graphs.text_translate_graph import build_text_translate_graph
from app.graphs.voice_process_graph import build_voice_process_graph
from app.services import voice_service


class WorkflowGraphTests(unittest.TestCase):
    def test_voice_process_graph_retries_translation_then_completes(self):
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as audio_file:
            audio_file.write(b"fake-audio")
            temp_path = audio_file.name

        evaluation_results = [
            {
                "score": 0.42,
                "level": "low",
                "reason": "용어집 반영이 부족합니다.",
                "passed": False,
                "metrics": {"attempt": 1},
            },
            {
                "score": 0.97,
                "level": "high",
                "reason": "의미 보존이 양호합니다.",
                "passed": True,
                "metrics": {"attempt": 2},
            },
        ]

        try:
            with patch(
                "app.graphs.nodes.stt_service.transcribe_audio",
                return_value=SimpleNamespace(text="안녕하세요", detected_language="ko"),
            ):
                with patch(
                    "app.graphs.nodes.translation_service.translate_text",
                    side_effect=["Hello there", "Hello again"],
                ) as translate_mock:
                    with patch(
                        "app.graphs.nodes.translation_service.back_translate_text",
                        side_effect=["부정확한 역번역", "안녕하세요"],
                    ):
                        with patch(
                            "app.graphs.nodes.evaluation_service.evaluate_translation_quality",
                            side_effect=evaluation_results,
                        ):
                            with patch(
                                "app.graphs.nodes.voice_service.get_voice_id_for_user",
                                return_value="voice-abc",
                            ):
                                with patch(
                                    "app.graphs.nodes.voice_service.stream_speech",
                                    return_value=[b"audio-", b"bytes"],
                                ):
                                    result = build_voice_process_graph().invoke(
                                        {
                                            "user_id": "user-123",
                                            "target_lang": "English",
                                            "temp_path": temp_path,
                                            "original_ext": ".wav",
                                        }
                                    )
        finally:
            if os.path.exists(temp_path):
                os.remove(temp_path)

        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["translated_text"], "Hello again")
        self.assertEqual(result["translation_retry_count"], 1)
        self.assertEqual(result["voice_id"], "voice-abc")
        self.assertEqual(result["response_headers"]["X-Voice-ID"], "voice-abc")
        self.assertFalse(os.path.exists(temp_path))
        self.assertEqual(translate_mock.call_count, 2)
        self.assertEqual(
            translate_mock.call_args_list[1].kwargs["quality_feedback"],
            "용어집 반영이 부족합니다.",
        )

    def test_text_translate_graph_clears_stale_voice_and_requires_reregistration(self):
        with patch(
            "app.graphs.nodes.voice_service.get_voice_id_for_user",
            return_value="voice-stale",
        ):
            with patch(
                "app.graphs.nodes.translation_service.translate_text",
                return_value="Hello",
            ):
                with patch(
                    "app.graphs.nodes.translation_service.back_translate_text",
                    return_value="안녕하세요",
                ):
                    with patch(
                        "app.graphs.nodes.evaluation_service.evaluate_translation_quality",
                        return_value={
                            "score": 0.91,
                            "level": "high",
                            "reason": "의미 보존이 양호합니다.",
                            "passed": True,
                            "metrics": {},
                        },
                    ):
                        with patch(
                            "app.graphs.nodes.voice_service.stream_speech",
                            side_effect=voice_service.VoiceNotFoundError("voice not found"),
                        ):
                            with patch(
                                "app.graphs.nodes.voice_service.delete_voice_id_for_user",
                            ) as delete_mock:
                                result = build_text_translate_graph().invoke(
                                    {
                                        "user_id": "user-123",
                                        "input_text": "안녕하세요",
                                        "target_lang": "English",
                                    }
                                )

        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["error_code"], "VOICE_REGISTRATION_REQUIRED")
        self.assertEqual(
            result["error_message"],
            "등록된 voice_id가 없습니다. 먼저 /process로 음성을 등록해주세요.",
        )
        delete_mock.assert_called_once_with("user-123")


if __name__ == "__main__":
    unittest.main()
