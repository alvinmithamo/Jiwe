from rest_framework import serializers

from .models import Order


class OrderCreateSerializer(serializers.Serializer):
    offer_id = serializers.IntegerField(min_value=1)


class OrderSerializer(serializers.ModelSerializer):
    payment_attempts = serializers.SerializerMethodField()

    class Meta:
        model = Order
        fields = (
            "reference",
            "amount_units",
            "currency",
            "access_duration_hours",
            "producer_revenue_bps",
            "status",
            "payment_deadline_at",
            "created_at",
            "paid_at",
            "payment_attempts",
        )

    def get_payment_attempts(self, order: Order) -> list[dict]:
        from payments.serializers import PaymentAttemptSerializer

        attempts = order.payment_attempts.order_by("-created_at")
        return PaymentAttemptSerializer(attempts, many=True).data
