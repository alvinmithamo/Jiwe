import uuid

from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q


class PaymentAttempt(models.Model):
    class Status(models.TextChoices):
        INITIATED = "initiated", "Initiated"
        PENDING = "pending", "Pending"
        SUCCEEDED = "succeeded", "Succeeded"
        FAILED = "failed", "Failed"
        CANCELLED = "cancelled", "Cancelled"
        EXPIRED = "expired", "Expired"
        INITIATION_UNKNOWN = "initiation_unknown", "Initiation outcome unknown"
        REVIEW = "review", "Requires review"
        DUPLICATE = "duplicate", "Duplicate payment"

    order = models.ForeignKey(
        "orders.Order",
        on_delete=models.PROTECT,
        related_name="payment_attempts",
    )
    provider = models.CharField(max_length=40)
    merchant_reference = models.UUIDField(default=uuid.uuid4, unique=True)
    idempotency_key = models.CharField(max_length=128, null=True, blank=True)
    provider_reference = models.CharField(
        max_length=160,
        null=True,
        blank=True,
    )
    amount_units = models.PositiveBigIntegerField(
        validators=[MinValueValidator(1)]
    )
    currency = models.CharField(max_length=3, default="KES")
    received_amount_units = models.PositiveBigIntegerField(null=True, blank=True)
    received_currency = models.CharField(max_length=3, blank=True)
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.INITIATED,
    )
    failure_code = models.CharField(max_length=80, blank=True)
    failure_message = models.CharField(max_length=250, blank=True)
    initiation_message = models.CharField(max_length=240, blank=True)
    refund_required = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=Q(amount_units__gt=0),
                name="payments_attempt_amount_positive",
            ),
            models.UniqueConstraint(
                fields=["provider", "provider_reference"],
                condition=Q(provider_reference__isnull=False),
                name="payments_provider_reference_unique",
            ),
            models.UniqueConstraint(
                fields=["order", "idempotency_key"],
                condition=Q(idempotency_key__isnull=False),
                name="payments_attempt_idempotency_unique",
            ),
        ]
        indexes = [
            models.Index(fields=["order", "status"]),
            models.Index(fields=["provider", "status", "created_at"]),
        ]

    def __str__(self):
        return f"{self.provider} payment for {self.order.reference}"


class WebhookEvent(models.Model):
    provider = models.CharField(max_length=40)
    event_id = models.CharField(max_length=200)
    event_type = models.CharField(max_length=100, blank=True)
    payload_digest = models.CharField(max_length=64)
    merchant_reference = models.UUIDField(null=True, blank=True)
    provider_reference = models.CharField(max_length=160, blank=True)
    status = models.CharField(max_length=20, blank=True)
    amount_units = models.PositiveBigIntegerField(null=True, blank=True)
    currency = models.CharField(max_length=3, blank=True)
    payment_attempt = models.ForeignKey(
        PaymentAttempt,
        on_delete=models.PROTECT,
        related_name="webhook_events",
        null=True,
        blank=True,
    )
    received_at = models.DateTimeField(auto_now_add=True)
    processed_at = models.DateTimeField(null=True, blank=True)
    processing_error = models.CharField(max_length=250, blank=True)

    class Meta:
        ordering = ["-received_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["provider", "event_id"],
                name="payments_webhook_event_unique",
            ),
        ]
        indexes = [
            models.Index(fields=["provider", "processed_at"]),
        ]

    def __str__(self):
        return f"{self.provider}:{self.event_id}"
