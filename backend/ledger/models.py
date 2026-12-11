import uuid

from django.db import models
from django.db.models import Q


class LedgerTransaction(models.Model):
    reference = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    idempotency_key = models.CharField(max_length=160, unique=True)
    total_amount_units = models.BigIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    description = models.CharField(max_length=240)

    class Meta:
        ordering = ["created_at", "pk"]

    def __str__(self):
        return self.description


class LedgerAccount(models.Model):
    class Kind(models.TextChoices):
        PLATFORM = "platform", "Platform"
        PRODUCER = "producer", "Producer"

    kind = models.CharField(max_length=12, choices=Kind.choices)
    producer = models.ForeignKey(
        "producers.ProducerProfile",
        on_delete=models.PROTECT,
        related_name="ledger_accounts",
        null=True,
        blank=True,
    )
    currency = models.CharField(max_length=3, default="KES")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(kind="platform", producer__isnull=True)
                    | Q(kind="producer", producer__isnull=False)
                ),
                name="ledger_account_kind_owner_consistent",
            ),
            models.UniqueConstraint(
                fields=["kind", "currency"],
                condition=Q(kind="platform"),
                name="ledger_platform_account_currency_unique",
            ),
            models.UniqueConstraint(
                fields=["producer", "currency"],
                condition=Q(kind="producer"),
                name="ledger_producer_account_currency_unique",
            ),
        ]

    def __str__(self):
        return f"{self.kind}:{self.currency}:{self.producer_id or 'platform'}"


class LedgerEntry(models.Model):
    transaction = models.ForeignKey(
        LedgerTransaction,
        on_delete=models.PROTECT,
        related_name="entries",
    )
    account = models.ForeignKey(
        LedgerAccount,
        on_delete=models.PROTECT,
        related_name="entries",
    )
    amount_units = models.BigIntegerField()
    order = models.ForeignKey(
        "orders.Order",
        on_delete=models.PROTECT,
        related_name="ledger_entries",
        null=True,
        blank=True,
    )
    payment_attempt = models.ForeignKey(
        "payments.PaymentAttempt",
        on_delete=models.PROTECT,
        related_name="ledger_entries",
        null=True,
        blank=True,
    )
    payout = models.ForeignKey(
        "payouts.Payout",
        on_delete=models.PROTECT,
        related_name="ledger_entries",
        null=True,
        blank=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    memo = models.CharField(max_length=240, blank=True)

    class Meta:
        ordering = ["created_at", "pk"]
        constraints = [
            models.CheckConstraint(
                condition=~Q(amount_units=0),
                name="ledger_entry_nonzero_amount",
            ),
        ]
        indexes = [
            models.Index(fields=["account", "created_at"]),
            models.Index(fields=["order", "created_at"]),
        ]

    def save(self, *args, **kwargs):
        if self.pk and type(self).objects.filter(pk=self.pk).exists():
            raise ValueError("Ledger entries are immutable.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("Ledger entries are immutable.")

    def __str__(self):
        return f"{self.transaction.reference}: {self.amount_units}"
