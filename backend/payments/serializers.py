from rest_framework import serializers

from .models import PaymentAttempt


class PaymentAttemptSerializer(serializers.ModelSerializer):
    class Meta:
        model = PaymentAttempt
        fields = (
            "merchant_reference",
            "provider",
            "provider_reference",
            "amount_units",
            "currency",
            "received_amount_units",
            "received_currency",
            "status",
            "failure_code",
            "initiation_message",
            "refund_required",
            "created_at",
            "completed_at",
        )
