import json
from io import BytesIO
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.test.utils import override_settings
from rest_framework.exceptions import Throttled
from rest_framework.test import APIClient

from .models import OtpChallenge, User
from .providers.sendchamp import (
    SendChampConfigurationError,
    SendChampError,
    SendChampSMSBackend,
)
from .services import InvalidOtp, issue_otp, verify_otp
from .sms import SMSDeliveryError


class UserManagerTests(TestCase):
    def test_create_user_uses_phone_and_unusable_password_by_default(self):
        user = User.objects.create_user(" +254712345678 ")

        self.assertEqual(user.phone, "+254712345678")
        self.assertFalse(user.has_usable_password())
        self.assertTrue(user.is_active)
        self.assertFalse(user.is_staff)

    def test_create_user_rejects_non_kenyan_e164_phone(self):
        with self.assertRaises(ValidationError):
            User.objects.create_user("0712345678")

    def test_create_superuser_requires_staff_and_superuser_permissions(self):
        with self.assertRaises(ValueError):
            User.objects.create_superuser(
                "+254712345678",
                "test-password",
                is_staff=False,
            )


@override_settings(
    PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"]
)
class OtpAuthApiTests(TestCase):
    @patch("accounts.services.send_otp_sms")
    def test_request_and_verify_authenticates_with_session(self, send_otp_sms):
        client = APIClient(enforce_csrf_checks=True)
        csrf_token = client.get("/api/auth/csrf/").json()["csrfToken"]
        phone = "+254712345678"

        response = client.post(
            "/api/auth/otp/request/",
            {"phone": phone},
            format="json",
            HTTP_X_CSRFTOKEN=csrf_token,
        )

        self.assertEqual(response.status_code, 202)
        send_otp_sms.assert_called_once()
        code = send_otp_sms.call_args.args[1]
        self.assertEqual(len(code), 6)

        response = client.post(
            "/api/auth/otp/verify/",
            {"phone": phone, "code": code},
            format="json",
            HTTP_X_CSRFTOKEN=csrf_token,
        )

        self.assertEqual(response.status_code, 200)
        user = User.objects.get(phone=phone)
        self.assertEqual(client.session["_auth_user_id"], str(user.pk))
        self.assertIsNotNone(OtpChallenge.objects.get(phone=phone).consumed_at)

    def test_otp_endpoints_require_csrf(self):
        client = APIClient(enforce_csrf_checks=True)

        response = client.post(
            "/api/auth/otp/request/",
            {"phone": "+254712345678"},
            format="json",
        )

        self.assertEqual(response.status_code, 403)

    @patch("accounts.services.send_otp_sms")
    @override_settings(OTP_PHONE_REQUEST_LIMIT=1, OTP_RESEND_COOLDOWN_SECONDS=0)
    def test_otp_requests_are_rate_limited_by_phone(self, send_otp_sms):
        issue_otp("+254712345678", "127.0.0.1")

        with self.assertRaises(Throttled):
            issue_otp("+254712345678", "127.0.0.1")

        send_otp_sms.assert_called_once()

    @patch("accounts.services.send_otp_sms")
    def test_invalid_code_increments_attempts_without_creating_user(
        self, send_otp_sms
    ):
        phone = "+254712345678"
        issue_otp(phone, "127.0.0.1")

        with self.assertRaises(InvalidOtp):
            verify_otp(phone, "000000")

        challenge = OtpChallenge.objects.get(phone=phone)
        self.assertEqual(challenge.attempts, 1)
        self.assertFalse(User.objects.filter(phone=phone).exists())

    @patch("accounts.services.send_otp_sms")
    def test_consumed_code_cannot_be_reused(self, send_otp_sms):
        phone = "+254712345678"
        issue_otp(phone, "127.0.0.1")
        code = send_otp_sms.call_args.args[1]

        verify_otp(phone, code)

        with self.assertRaises(InvalidOtp):
            verify_otp(phone, code)

    @patch(
        "accounts.services.send_otp_sms",
        side_effect=SMSDeliveryError("provider unavailable"),
    )
    def test_delivery_failure_invalidates_the_challenge(self, send_otp_sms):
        phone = "+254712345678"

        with self.assertRaises(SMSDeliveryError):
            issue_otp(phone, "127.0.0.1")

        challenge = OtpChallenge.objects.get(phone=phone)
        self.assertIsNotNone(challenge.invalidated_at)

    @patch("accounts.services.send_otp_sms")
    @override_settings(OTP_MAX_ATTEMPTS=1)
    def test_wrong_code_exhausts_challenge(self, send_otp_sms):
        phone = "+254712345678"
        issue_otp(phone, "127.0.0.1")
        correct_code = send_otp_sms.call_args.args[1]

        with self.assertRaises(InvalidOtp):
            verify_otp(phone, "000000" if correct_code != "000000" else "000001")
        with self.assertRaises(InvalidOtp):
            verify_otp(phone, correct_code)

        challenge = OtpChallenge.objects.get(phone=phone)
        self.assertEqual(challenge.attempts, 1)
        self.assertIsNotNone(challenge.invalidated_at)


class SendChampBackendTests(TestCase):
    @override_settings(
        SENDCHAMP_API_KEY="test-api-key",
        SENDCHAMP_SENDER_NAME="Jiwe",
        SENDCHAMP_SMS_ROUTE="international",
    )
    @patch(
        "accounts.providers.sendchamp.urlopen",
        return_value=BytesIO(b'{"status":"success"}'),
    )
    def test_sends_sms_using_sendchamp_api(self, urlopen):
        SendChampSMSBackend().send("+254712345678", "OTP message")

        request = urlopen.call_args.args[0]
        self.assertEqual(
            request.full_url,
            "https://api.sendchamp.com/api/v1/sms/send",
        )
        self.assertEqual(request.get_header("Authorization"), "Bearer test-api-key")
        self.assertEqual(
            json.loads(request.data),
            {
                "to": ["254712345678"],
                "message": "OTP message",
                "sender_name": "Jiwe",
                "route": "international",
            },
        )

    @override_settings(
        SENDCHAMP_API_KEY="",
        SENDCHAMP_SENDER_NAME="Sendchamp",
        SENDCHAMP_SMS_ROUTE="international",
    )
    def test_requires_sendchamp_api_key(self):
        with self.assertRaises(SendChampConfigurationError):
            SendChampSMSBackend().send("+254712345678", "OTP message")

    @override_settings(
        SENDCHAMP_API_KEY="test-api-key",
        SENDCHAMP_SENDER_NAME="Jiwe",
        SENDCHAMP_SMS_ROUTE="international",
    )
    @patch(
        "accounts.providers.sendchamp.urlopen",
        return_value=BytesIO(b'{"status":"failed"}'),
    )
    def test_rejects_unsuccessful_sendchamp_response(self, urlopen):
        with self.assertRaises(SendChampError):
            SendChampSMSBackend().send("+254712345678", "OTP message")
