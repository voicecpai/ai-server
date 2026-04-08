import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

os.environ.setdefault("OPENAI_API_KEY", "test-openai-key")

from app.services import stt_service


class STTServiceTests(unittest.TestCase):
    def test_transcribe_audio_requires_openai_api_key(self):
        with tempfile.NamedTemporaryFile(delete=False) as audio_file:
            audio_file.write(b"fake-audio")
            audio_path = audio_file.name

        try:
            with patch.object(stt_service.settings, "OPENAI_API_KEY", ""):
                with self.assertRaisesRegex(RuntimeError, "OPENAI_API_KEY is not configured"):
                    stt_service.transcribe_audio(audio_path)
        finally:
            os.remove(audio_path)

    def test_transcribe_audio_wraps_upstream_error_message(self):
        with tempfile.NamedTemporaryFile(delete=False) as audio_file:
            audio_file.write(b"fake-audio")
            audio_path = audio_file.name

        mock_client = Mock()
        mock_client.audio.transcriptions.create.side_effect = Exception("invalid api key")

        try:
            with patch("app.services.stt_service._get_client", return_value=mock_client):
                with self.assertRaisesRegex(RuntimeError, "STT transcription failed: invalid api key"):
                    stt_service.transcribe_audio(audio_path)
        finally:
            os.remove(audio_path)

    def test_transcribe_audio_returns_trimmed_text_and_language(self):
        with tempfile.NamedTemporaryFile(delete=False) as audio_file:
            audio_file.write(b"fake-audio")
            audio_path = audio_file.name

        mock_client = Mock()
        mock_client.audio.transcriptions.create.return_value = SimpleNamespace(
            text="  hello world  ",
            language="en",
        )

        try:
            with patch("app.services.stt_service._get_client", return_value=mock_client):
                result = stt_service.transcribe_audio(audio_path)
        finally:
            os.remove(audio_path)

        self.assertEqual(result.text, "hello world")
        self.assertEqual(result.detected_language, "en")


if __name__ == "__main__":
    unittest.main()
