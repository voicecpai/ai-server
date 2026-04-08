import os
import unittest
from unittest.mock import patch

os.environ.setdefault("OPENAI_API_KEY", "test-openai-key")
os.environ.setdefault("ELEVENLABS_API_KEY", "test-elevenlabs-key")

from fastapi import HTTPException

from app.core import security
from app.core.config import settings
from app.main import app


class SecurityAndAppTests(unittest.TestCase):
    def test_uploads_directory_is_not_publicly_mounted(self):
        self.assertFalse(any(getattr(route, "path", None) == "/uploads" for route in app.routes))

    def test_resolve_jwt_secret_rejects_missing_secret(self):
        with patch.object(settings, "JWT_SECRET_KEY", ""):
            with patch.object(settings, "JWT_SECRET_IS_BASE64", False):
                with self.assertRaises(HTTPException) as context:
                    security._resolve_jwt_secret()

        self.assertEqual(context.exception.status_code, 500)
        self.assertEqual(context.exception.detail, "JWT secret configuration is missing")
