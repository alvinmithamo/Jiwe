import uuid

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q


class Order(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending payment"
        PAID = "paid", "Paid"
        EXPIRED = "expired", "Expired"
        CANCELLED = "cancelled", "Cancelled"
        REFUNDED = "refunded", "Refunded"

    reference = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    buyer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="orders",
    )
    offer = models.ForeignKey(
        "catalog.RentalOffer",
        on_delete=models.PROTECT,
        related_name="orders",
    )
    amount_units = models.PositiveBigIntegerField(
        validators=[MinValueValidator(1)]
    )
    currency = models.CharField(max_length=3, default="KES")
    access_duration_hours = models.PositiveIntegerField(default=48)
    producer_revenue_bps = models.PositiveSmallIntegerField(default=8500)
    status = models.CharField(
        max_length=12,
        choices=Status.choices,
        default=Status.PENDING,
    )
    idempotency_key = models.CharField(max_length=128, null=True, blank=True)
    payment_deadline_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=Q(amount_units__gt=0),
                name="orders_amount_positive",
            ),
            models.CheckConstraint(
                condition=Q(access_duration_hours__gt=0),
                name="orders_access_duration_positive",
            ),
            models.CheckConstraint(
                condition=Q(producer_revenue_bps__lte=10000),
                name="orders_producer_revenue_bps_valid",
            ),
            models.UniqueConstraint(
                fields=["buyer", "idempotency_key"],
                condition=Q(idempotency_key__isnull=False),
                name="orders_buyer_idempotency_unique",
            ),
        ]
        indexes = [
            models.Index(fields=["buyer", "status", "created_at"]),
            models.Index(fields=["status", "payment_deadline_at"]),
        ]

    def __str__(self):
        return str(self.reference)


class Purchase(models.Model):
    order = models.OneToOneField(
        Order,
        on_delete=models.PROTECT,
        related_name="purchase",
    )
    payment_attempt = models.OneToOneField(
        "payments.PaymentAttempt",
        on_delete=models.PROTECT,
        related_name="purchase",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    watch_window_started_at = models.DateTimeField(null=True, blank=True)
    watch_window_expires_at = models.DateTimeField(null=True, blank=True)
    access_duration_hours = models.PositiveIntegerField()
    refunded_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(access_duration_hours__gt=0),
                name="orders_purchase_access_duration_positive",
            ),
            models.CheckConstraint(
                condition=(
                    Q(
                        watch_window_started_at__isnull=True,
                        watch_window_expires_at__isnull=True,
                    )
                    | Q(
                        watch_window_started_at__isnull=False,
                        watch_window_expires_at__gt=models.F(
                            "watch_window_started_at"
                        ),
                    )
                ),
                name="orders_purchase_watch_window_consistent",
            ),
        ]

    def __str__(self):
        return f"Purchase for {self.order.reference}"
