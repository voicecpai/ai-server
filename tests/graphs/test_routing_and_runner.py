import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("OPENAI_API_KEY", "test-openai-key")
os.environ.setdefault("ELEVENLABS_API_KEY", "test-elevenlabs-key")

from app.graphs import routing, runner


class RoutingTests(unittest.TestCase):
    def test_route_after_audio_detection_chooses_conversion_when_needed(self):
        self.assertEqual(
            routing.route_after_audio_detection({"should_convert_audio": True}),
            "convert_audio_if_needed",
        )

    def test_route_after_process_translation_can_skip_back_translation(self):
        self.assertEqual(
            routing.route_after_process_translation({"should_back_translate": False}),
            "resolve_voice_id",
        )

    def test_route_after_quality_evaluation_retries_when_requested(self):
        self.assertEqual(
            routing.route_after_quality_evaluation({"should_retry_translation": True}),
            "translate_text",
        )

    def test_route_after_tts_can_finalize_without_recovery(self):
        self.assertEqual(
            routing.route_after_tts({"stale_voice_detected": False}),
            "finalize_response_metadata",
        )

    def test_route_after_tts_can_recreate_or_clear_stale_voice(self):
        self.assertEqual(
            routing.route_after_tts(
                {"stale_voice_detected": True, "should_recreate_stale_voice": True}
            ),
            "recreate_voice",
        )
        self.assertEqual(
            routing.route_after_tts(
                {"stale_voice_detected": True, "should_recreate_stale_voice": False}
            ),
            "clear_stale_voice",
        )


class RunnerTests(unittest.TestCase):
    def test_run_voice_process_workflow_returns_graph_result_and_cleans_up(self):
        graph = SimpleNamespace(invoke=lambda state: {"status": "completed", "request_id": state["request_id"]})

        with patch("app.graphs.runner._get_voice_process_graph", return_value=graph):
            with patch("app.graphs.runner.cleanup_temp_files") as cleanup_mock:
                result = runner.run_voice_process_workflow(
                    {"request_id": "req-1", "temp_path": "/tmp/audio.webm"}
                )

        self.assertEqual(result["status"], "completed")
        cleanup_mock.assert_called_once()
        self.assertEqual(cleanup_mock.call_args.args[0]["request_id"], "req-1")

    def test_run_text_translate_workflow_converts_exceptions_to_error_state(self):
        graph = SimpleNamespace(invoke=lambda state: (_ for _ in ()).throw(RuntimeError("boom")))

        with patch("app.graphs.runner._get_text_translate_graph", return_value=graph):
            with patch(
                "app.graphs.runner.build_error_state",
                return_value={"status": "failed", "error_code": "INTERNAL_ERROR", "error_message": "boom"},
            ) as build_error_state_mock:
                result = runner.run_text_translate_workflow(
                    {"request_id": "req-2", "user_id": "user-123"}
                )

        self.assertEqual(
            result,
            {"status": "failed", "error_code": "INTERNAL_ERROR", "error_message": "boom"},
        )
        build_error_state_mock.assert_called_once()


if __name__ == "__main__":
    unittest.main()
