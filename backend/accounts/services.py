import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import Throttled

from .models import OtpChallenge, User
from .sms import SMSDeliveryError, send_otp_sms


class InvalidOtp(Exception):
    pass


class ExpiredOtp(Exception):
    pass


def issue_otp(phone, request_ip):
    now = timezone.now()
    window_start = now - timedelta(
        seconds=settings.OTP_REQUEST_WINDOW_SECONDS
    )
    latest = OtpChallenge.objects.filter(phone=phone).order_by("-created_at").first()

    if latest:
        cooldown_ends = latest.created_at + timedelta(
            seconds=settings.OTP_RESEND_COOLDOWN_SECONDS
        )
        if cooldown_ends > now:
            raise Throttled(
                wait=(cooldown_ends - now).total_seconds(),
                detail="Please wait before requesting another code.",
            )

    phone_requests = OtpChallenge.objects.filter(
        phone=phone,
        created_at__gte=window_start,
    ).count()
    if phone_requests >= settings.OTP_PHONE_REQUEST_LIMIT:
        raise Throttled(
            wait=settings.OTP_REQUEST_WINDOW_SECONDS,
            detail="Too many code requests. Try again later.",
        )

    if request_ip:
        ip_requests = OtpChallenge.objects.filter(
            requested_by_ip=request_ip,
            created_at__gte=window_start,
        ).count()
        if ip_requests >= settings.OTP_IP_REQUEST_LIMIT:
            raise Throttled(
                wait=settings.OTP_REQUEST_WINDOW_SECONDS,
                detail="Too many code requests. Try again later.",
            )

    code = f"{secrets.randbelow(1_000_000):06d}"
    challenge = OtpChallenge.objects.create(
        phone=phone,
        code_hash=make_password(code),
        requested_by_ip=request_ip,
        expires_at=now + timedelta(seconds=settings.OTP_CODE_TTL_SECONDS),
    )

    try:
        send_otp_sms(phone, code)
    except SMSDeliveryError:
        challenge.invalidated_at = timezone.now()
        challenge.save(update_fields=["invalidated_at"])
        raise

    return challenge


def verify_otp(phone, code):
    now = timezone.now()
    error = None
    user = None

    with transaction.atomic():
        challenge = (
            OtpChallenge.objects.select_for_update()
            .filter(
                phone=phone,
                consumed_at__isnull=True,
                invalidated_at__isnull=True,
            )
            .order_by("-created_at")
            .first()
        )
        if challenge is None:
            error = InvalidOtp()
        elif challenge.expires_at <= now:
            challenge.invalidated_at = now
            challenge.save(update_fields=["invalidated_at"])
            error = ExpiredOtp()
        elif challenge.attempts >= settings.OTP_MAX_ATTEMPTS:
            challenge.invalidated_at = now
            challenge.save(update_fields=["invalidated_at"])
            error = InvalidOtp()
        elif not check_password(code, challenge.code_hash):
            challenge.attempts += 1
            update_fields = ["attempts"]
            if challenge.attempts >= settings.OTP_MAX_ATTEMPTS:
                challenge.invalidated_at = now
                update_fields.append("invalidated_at")
            challenge.save(update_fields=update_fields)
            error = InvalidOtp()
        else:
            challenge.consumed_at = now
            challenge.save(update_fields=["consumed_at"])
            user, _ = User.objects.get_or_create(phone=phone)

    if error is not None:
        raise error
    if user is None or not user.is_active:
        raise InvalidOtp()
    return user
