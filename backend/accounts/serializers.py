from django.core.validators import RegexValidator
from rest_framework import serializers

from .models import kenyan_phone_validator


class OtpRequestSerializer(serializers.Serializer):
    phone = serializers.CharField(
        max_length=13,
        validators=[kenyan_phone_validator],
    )


class OtpVerifySerializer(OtpRequestSerializer):
    code = serializers.CharField(
        min_length=6,
        max_length=6,
        validators=[RegexValidator(r"^\d{6}$", "Enter the 6-digit code.")],
        trim_whitespace=False,
    )
