import uuid

from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q


class Payout(models.Model):
    class Status(models.TextChoices):
        REQUESTED = "requested", "Requested"
        APPROVED = "approved", "Approved"
        PROCESSING = "processing", "Processing"
        PAID = "paid", "Paid"
        FAILED = "failed", "Failed"
        CANCELLED = "cancelled", "Cancelled"

    reference = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    producer = models.ForeignKey(
        "producers.ProducerProfile",
        on_delete=models.PROTECT,
        related_name="payouts",
    )
    amount_units = models.PositiveBigIntegerField(
        validators=[MinValueValidator(1)]
    )
    currency = models.CharField(max_length=3, default="KES")
    status = models.CharField(
        max_length=12,
        choices=Status.choices,
        default=Status.REQUESTED,
    )
    idempotency_key = models.CharField(max_length=128, unique=True)
    provider_reference = models.CharField(max_length=160, blank=True)
    failure_reason = models.CharField(max_length=250, blank=True)
    requested_at = models.DateTimeField(auto_now_add=True)
    processed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-requested_at"]
        constraints = [
            models.CheckConstraint(
                condition=Q(amount_units__gt=0),
                name="payouts_amount_positive",
            ),
        ]
        indexes = [
            models.Index(fields=["producer", "status", "requested_at"]),
        ]

    def __str__(self):
        return str(self.reference)
