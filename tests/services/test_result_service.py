import os
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from app.services import result_service


class ResultServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.results_dir = self.temp_dir.name
        self.cache_db_path = os.path.join(self.results_dir, "process_cache.db")

        self.results_dir_patcher = patch.object(result_service.settings, "RESULTS_DIR", self.results_dir)
        self.cache_db_patcher = patch.object(result_service, "PROCESS_CACHE_DB_PATH", self.cache_db_path)
        self.results_dir_patcher.start()
        self.cache_db_patcher.start()
        result_service._process_cache_initialized = False

    def tearDown(self):
        result_service._process_cache_initialized = False
        self.cache_db_patcher.stop()
        self.results_dir_patcher.stop()
        self.temp_dir.cleanup()

    def test_store_process_result_persists_audio_metadata_and_cache(self):
        stored_response = result_service.store_process_result(
            {
                "request_id": "req12345",
                "request_fingerprint": "fingerprint-123",
                "user_id": "user-123",
                "voice_id": "voice-abc",
                "source_text": "안녕하세요",
                "translated_text": "Hello",
                "back_translated_text": "안녕하세요",
                "audio_bytes": b"audio-bytes",
            }
        )

        self.assertEqual(stored_response["requestId"], "req12345")
        self.assertEqual(
            stored_response["audio"]["url"],
            "/internal/results/req12345/audio",
        )

        audio_path, mime_type = result_service.get_process_result_audio("req12345", "user-123")
        self.assertEqual(mime_type, "audio/mpeg")
        with open(audio_path, "rb") as audio_file:
            self.assertEqual(audio_file.read(), b"audio-bytes")

        cached_response = result_service.get_cached_process_result(
            fingerprint="fingerprint-123",
            user_id="user-123",
        )
        self.assertEqual(cached_response, stored_response)

    def test_get_cached_process_result_invalidates_entry_when_audio_is_missing(self):
        result_service.store_process_result(
            {
                "request_id": "req54321",
                "request_fingerprint": "fingerprint-456",
                "user_id": "user-123",
                "voice_id": "voice-xyz",
                "source_text": "안녕하세요",
                "translated_text": "Hello",
                "back_translated_text": "안녕하세요",
                "audio_bytes": b"audio-bytes",
            }
        )

        os.remove(result_service._audio_path("req54321"))

        cached_response = result_service.get_cached_process_result(
            fingerprint="fingerprint-456",
            user_id="user-123",
        )

        self.assertIsNone(cached_response)
        with sqlite3.connect(self.cache_db_path) as conn:
            row = conn.execute(
                f"SELECT request_id FROM {result_service.PROCESS_CACHE_TABLE} WHERE fingerprint = ?",
                ("fingerprint-456",),
            ).fetchone()
        self.assertIsNone(row)


if __name__ == "__main__":
    unittest.main()
