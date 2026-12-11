from django.conf import settings
from django.db import models
from django.db.models import Q


class AccessLink(models.Model):
    order = models.OneToOneField(
        "orders.Order",
        on_delete=models.PROTECT,
        related_name="access_link",
    )
    token_hash = models.CharField(max_length=128, unique=True)
    claimed_device_hash = models.CharField(max_length=128, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    encrypted_token = models.CharField(max_length=512, blank=True)
    claimed_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    reset_count = models.PositiveSmallIntegerField(default=0)

    class Meta:
        indexes = [
            models.Index(fields=["expires_at", "revoked_at"]),
        ]
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(claimed_device_hash="", claimed_at__isnull=True)
                    | (
                        ~Q(claimed_device_hash="")
                        & Q(claimed_at__isnull=False)
                    )
                ),
                name="access_claim_state_consistent",
            ),
            models.CheckConstraint(
                condition=(
                    Q(expires_at__isnull=True)
                    | Q(expires_at__gt=models.F("created_at"))
                ),
                name="access_expiry_after_creation",
            ),
            models.CheckConstraint(
                condition=Q(reset_count__lte=2),
                name="access_reset_limit",
            ),
        ]

    def __str__(self):
        return f"Access for order {self.order.reference}"


class DeviceReset(models.Model):
    access_link = models.ForeignKey(
        AccessLink,
        on_delete=models.PROTECT,
        related_name="device_resets",
    )
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="device_resets",
    )
    reason = models.CharField(max_length=300)
    previous_device_hash = models.CharField(max_length=128, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["access_link", "created_at"]),
        ]

    def __str__(self):
        return f"Device reset for {self.access_link}"
