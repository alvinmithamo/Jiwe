import sys

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.utils.module_loading import import_string


class SMSDeliveryError(Exception):
    pass


class ConsoleSMSBackend:
    def send(self, phone, message):
        sys.stdout.write(f"SMS to {phone}: {message}\n")


def send_otp_sms(phone, code):
    backend_path = getattr(settings, "OTP_SMS_BACKEND", None)
    if not backend_path:
        raise ImproperlyConfigured(
            "Configure DJANGO_OTP_SMS_BACKEND before sending OTP messages."
        )

    backend_class = import_string(backend_path)
    backend_class().send(
        phone,
        f"Your Jiwe sign-in code is {code}. It expires in "
        f"{settings.OTP_CODE_TTL_SECONDS // 60} minutes.",
    )
