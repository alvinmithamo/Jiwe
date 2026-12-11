from django.db import DatabaseError
from django.test import TestCase

from accounts.models import User
from producers.models import ProducerProfile

from .models import LedgerAccount, LedgerEntry, LedgerTransaction
from .services import post_ledger_transaction


class LedgerTests(TestCase):
    def setUp(self):
        user = User.objects.create_user("+254700000004")
        producer = ProducerProfile.objects.create(
            user=user,
            display_name="Ledger Producer",
        )
        self.platform_account = LedgerAccount.objects.create(
            kind=LedgerAccount.Kind.PLATFORM,
            currency="KES",
        )
        self.producer_account = LedgerAccount.objects.create(
            kind=LedgerAccount.Kind.PRODUCER,
            producer=producer,
            currency="KES",
        )

    def test_posts_sale_allocations_matching_the_payment_amount(self):
        result = post_ledger_transaction(
            idempotency_key="payment:transaction-1",
            description="Record sale",
            expected_total_units=100,
            postings=[
                (self.platform_account, 30, "Platform share"),
                (self.producer_account, 70, "Producer share"),
            ],
        )

        self.assertEqual(LedgerEntry.objects.filter(transaction=result).count(), 2)
        self.assertEqual(
            sum(
                LedgerEntry.objects.filter(transaction=result).values_list(
                    "amount_units",
                    flat=True,
                )
            ),
            100,
        )

    def test_rejects_postings_that_do_not_match_expected_total(self):
        with self.assertRaises(ValueError):
            post_ledger_transaction(
                idempotency_key="payment:unbalanced",
                description="Invalid transaction",
                expected_total_units=100,
                postings=[
                    (self.platform_account, 30, "Platform share"),
                    (self.producer_account, 60, "Producer share"),
                ],
            )

        self.assertFalse(
            LedgerTransaction.objects.filter(
                idempotency_key="payment:unbalanced"
            ).exists()
        )

    def test_repeated_idempotent_post_returns_existing_transaction(self):
        arguments = {
            "idempotency_key": "payment:retry",
            "description": "Record sale",
            "expected_total_units": 100,
            "postings": [
                (self.platform_account, 30, "Platform share"),
                (self.producer_account, 70, "Producer share"),
            ],
        }

        first = post_ledger_transaction(**arguments)
        second = post_ledger_transaction(**arguments)

        self.assertEqual(first.pk, second.pk)
        self.assertEqual(LedgerEntry.objects.filter(transaction=first).count(), 2)

    def test_idempotency_key_cannot_be_reused_for_different_postings(self):
        post_ledger_transaction(
            idempotency_key="payment:conflict",
            description="Record sale",
            expected_total_units=100,
            postings=[
                (self.platform_account, 30, "Platform share"),
                (self.producer_account, 70, "Producer share"),
            ],
        )

        with self.assertRaises(ValueError):
            post_ledger_transaction(
                idempotency_key="payment:conflict",
                description="Record sale",
                expected_total_units=100,
                postings=[
                    (self.platform_account, 40, "Platform share"),
                    (self.producer_account, 60, "Producer share"),
                ],
            )

    def test_database_rejects_ledger_entry_updates(self):
        ledger_transaction = LedgerTransaction.objects.create(
            idempotency_key="payment:immutable",
            description="Immutable entry test",
        )
        entry = LedgerEntry.objects.create(
            transaction=ledger_transaction,
            account=self.platform_account,
            amount_units=100,
        )

        with self.assertRaises(DatabaseError):
            LedgerEntry.objects.filter(pk=entry.pk).update(memo="modified")

    def test_database_rejects_ledger_entry_deletes(self):
        ledger_transaction = LedgerTransaction.objects.create(
            idempotency_key="payment:no-delete",
            description="Immutable entry delete test",
        )
        entry = LedgerEntry.objects.create(
            transaction=ledger_transaction,
            account=self.platform_account,
            amount_units=100,
        )

        with self.assertRaises(DatabaseError):
            LedgerEntry.objects.filter(pk=entry.pk).delete()
