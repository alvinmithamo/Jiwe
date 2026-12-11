import json
import logging

from django.db import OperationalError
from django.test import TestCase
from django.test.utils import override_settings
from unittest.mock import patch

from .logging import JsonFormatter


@override_settings(
    PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"]
)
class HealthCheckTests(TestCase):
    def test_health_check_reports_ok_when_database_is_available(self):
        response = self.client.get("/api/health/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})

    @patch(
        "config.views.connection.ensure_connection",
        side_effect=OperationalError("database unavailable"),
    )
    def test_health_check_returns_unavailable_without_exposing_error(
        self, ensure_connection
    ):
        with self.assertLogs("config.views", level="ERROR"):
            response = self.client.get("/api/health/")

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json(), {"status": "unavailable"})


class JsonFormatterTests(TestCase):
    def test_formats_log_record_as_json(self):
        record = logging.LogRecord(
            name="jiwe.test",
            level=logging.INFO,
            pathname=__file__,
            lineno=1,
            msg="test log",
            args=(),
            exc_info=None,
        )

        result = json.loads(JsonFormatter().format(record))

        self.assertEqual(result["level"], "INFO")
        self.assertEqual(result["logger"], "jiwe.test")
        self.assertEqual(result["message"], "test log")
        self.assertIn("timestamp", result)
