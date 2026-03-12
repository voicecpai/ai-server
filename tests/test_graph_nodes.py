import os
import unittest
from unittest.mock import patch
from urllib.parse import quote

os.environ.setdefault("OPENAI_API_KEY", "test-openai-key")
os.environ.setdefault("ELEVENLABS_API_KEY", "test-elevenlabs-key")

from app.graphs.nodes import back_translate_text, finalize_response_metadata


class GraphNodeTests(unittest.TestCase):
    def test_back_translate_uses_detected_source_language_when_available(self):
        state = {
            "translated_text": "안녕하세요. 테스트 문장입니다.",
            "source_text": "こんにちは。テスト文です。",
            "detected_source_language": "ja",
        }

        with patch(
            "app.graphs.nodes.translation_service.back_translate_text",
            return_value="こんにちは。テスト文です。",
        ) as back_translate_mock:
            result = back_translate_text(state)

        self.assertEqual(result["back_translated_text"], "こんにちは。テスト文です。")
        back_translate_mock.assert_called_once_with(
            "안녕하세요. 테스트 문장입니다.",
            source_text="こんにちは。テスト文です。",
            source_language="ja",
        )

    def test_back_translate_falls_back_to_source_text_when_language_is_missing(self):
        state = {
            "translated_text": "Bonjour.",
            "source_text": "Hello.",
        }

        with patch(
            "app.graphs.nodes.translation_service.back_translate_text",
            return_value="Hello.",
        ) as back_translate_mock:
            result = back_translate_text(state)

        self.assertEqual(result["back_translated_text"], "Hello.")
        back_translate_mock.assert_called_once_with(
            "Bonjour.",
            source_text="Hello.",
            source_language=None,
        )

    def test_finalize_response_metadata_includes_encoded_text_headers(self):
        result = finalize_response_metadata(
            {
                "voice_id": "voice-abc",
                "source_text": "안녕하세요",
                "translated_text": "Hello there",
                "back_translated_text": "안녕하세요",
                "detected_source_language": "ko",
            }
        )

        self.assertEqual(result["status"], "completed")
        self.assertEqual(
            result["response_headers"],
            {
                "X-Voice-ID": "voice-abc",
                "X-Source-Text": quote("안녕하세요", safe=""),
                "X-Translated-Text": quote("Hello there", safe=""),
                "X-Back-Translated-Text": quote("안녕하세요", safe=""),
                "X-Detected-Source-Language": "ko",
            },
        )


if __name__ == "__main__":
    unittest.main()
