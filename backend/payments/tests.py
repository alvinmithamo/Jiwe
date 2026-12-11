from hashlib import sha256
from uuid import UUID

from cryptography.fernet import Fernet
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from access.models import AccessLink
from access.tokens import decrypt_access_token
from accounts.models import User
from catalog.models import RentalOffer, Title
from ledger.models import LedgerEntry
from orders.models import Order, Purchase
from orders.services import create_order
from producers.models import ProducerProfile

from .models import PaymentAttempt, WebhookEvent
from .providers.base import (
    ConfirmedPaymentResult,
    PaymentInitiation,
    PaymentProvider,
    ProviderPaymentStatus,
)
from .services import initiate_payment, process_payment_result


class FakeProvider(PaymentProvider):
    name = "fake"

    def parse_webhook(self, *, headers, body):
        return self.result

    def initiate_payment(
        self,
        *,
        merchant_reference: UUID,
        phone: str,
        amount_units: int,
        currency: str,
    ) -> PaymentInitiation:
        return PaymentInitiation(f"provider-{merchant_reference}")

    def confirm_payment(self, result):
        return ProviderPaymentStatus(
            merchant_reference=result.merchant_reference,
            provider_reference=result.provider_reference,
            status=result.status,
            amount_units=result.amount_units,
            currency=result.currency,
        )


class WebhookIdempotencyTests(TestCase):
    def test_provider_event_id_is_unique(self):
        event = {
            "provider": "example",
            "event_id": "event-001",
            "payload_digest": "a" * 64,
        }
        WebhookEvent.objects.create(**event)

        with self.assertRaises(IntegrityError), transaction.atomic():
            WebhookEvent.objects.create(**event)


@override_settings(
    DJANGO_PAYMENT_BACKEND="payments.tests.FakeProvider",
    ACCESS_LINK_ENCRYPTION_KEY=Fernet.generate_key().decode("ascii"),
)
class PaymentSettlementTests(TestCase):
    def setUp(self):
        producer_user = User.objects.create_user("+254700000011")
        self.producer = ProducerProfile.objects.create(
            user=producer_user,
            display_name="Settlement Producer",
        )
        self.title = Title.objects.create(
            producer=self.producer,
            title="Settlement Film",
            slug="settlement-film",
            kind=Title.Kind.FILM,
            status=Title.Status.LIVE,
        )
        self.offer = RentalOffer.objects.create(
            title=self.title,
            amount_units=103,
            access_duration_hours=36,
        )
        self.buyer = User.objects.create_user("+254700000012")
        self.order = create_order(
            buyer=self.buyer,
            offer_id=self.offer.pk,
            idempotency_key="order-1",
        )
        self.attempt = initiate_payment(
            order_reference=self.order.reference,
            buyer=self.buyer,
            idempotency_key="payment-1",
        )

    def result(
        self,
        *,
        event_id="event-1",
        merchant_reference=None,
        provider_reference=None,
        amount_units=103,
        currency="KES",
        status="success",
    ):
        return ConfirmedPaymentResult(
            provider="fake",
            event_id=event_id,
            event_type="payment.updated",
            payload_digest="a" * 64,
            merchant_reference=merchant_reference or self.attempt.merchant_reference,
            provider_reference=(
                provider_reference
                or f"provider-{self.attempt.merchant_reference}"
            ),
            status=status,
            amount_units=amount_units,
            currency=currency,
        )

    def test_confirmed_payment_posts_exact_split_and_is_idempotent(self):
        result = self.result()

        outcome = process_payment_result(result)

        self.order.refresh_from_db()
        self.attempt.refresh_from_db()
        self.assertEqual(self.order.status, Order.Status.PAID)
        self.assertEqual(self.attempt.status, PaymentAttempt.Status.SUCCEEDED)
        self.assertEqual(
            sorted(
                LedgerEntry.objects.filter(order=self.order).values_list(
                    "amount_units",
                    flat=True,
                )
            ),
            [16, 87],
        )
        purchase = Purchase.objects.get(order=self.order)
        self.assertEqual(purchase.access_duration_hours, 36)
        link = AccessLink.objects.get(order=self.order)
        token = decrypt_access_token(link.encrypted_token)
        self.assertEqual(
            link.token_hash,
            sha256(token.encode("ascii")).hexdigest(),
        )

        duplicate = process_payment_result(result)

        self.assertTrue(duplicate.duplicate_event)
        self.assertEqual(outcome.attempt_id, duplicate.attempt_id)
        self.assertEqual(LedgerEntry.objects.filter(order=self.order).count(), 2)

    @override_settings(PRODUCER_REVENUE_BPS=7000)
    def test_order_revenue_split_is_snapshotted_before_payment(self):
        order = create_order(
            buyer=self.buyer,
            offer_id=self.offer.pk,
            idempotency_key="order-split-snapshot",
        )
        attempt = initiate_payment(
            order_reference=order.reference,
            buyer=self.buyer,
            idempotency_key="payment-split-snapshot",
        )
        result = ConfirmedPaymentResult(
            provider="fake",
            event_id="event-split-snapshot",
            event_type="payment.updated",
            payload_digest="b" * 64,
            merchant_reference=attempt.merchant_reference,
            provider_reference=f"provider-{attempt.merchant_reference}",
            status="success",
            amount_units=order.amount_units,
            currency=order.currency,
        )

        process_payment_result(result)

        self.assertEqual(order.producer_revenue_bps, 7000)
        self.assertEqual(
            sorted(
                LedgerEntry.objects.filter(order=order).values_list(
                    "amount_units",
                    flat=True,
                )
            ),
            [31, 72],
        )

    def test_mismatched_amount_is_held_for_review_without_access(self):
        outcome = process_payment_result(self.result(amount_units=102))

        self.attempt.refresh_from_db()
        self.assertEqual(outcome.order_status, Order.Status.PENDING)
        self.assertEqual(self.attempt.status, PaymentAttempt.Status.REVIEW)
        self.assertTrue(self.attempt.refund_required)
        self.assertFalse(Purchase.objects.filter(order=self.order).exists())
        self.assertFalse(LedgerEntry.objects.filter(order=self.order).exists())

    def test_late_success_after_expiry_is_honored(self):
        self.order.status = Order.Status.EXPIRED
        self.order.save(update_fields=["status"])

        outcome = process_payment_result(self.result())

        self.assertEqual(outcome.order_status, Order.Status.PAID)
        self.assertTrue(Purchase.objects.filter(order=self.order).exists())

    def test_second_success_for_paid_order_is_flagged_for_refund(self):
        process_payment_result(self.result())
        second_attempt = PaymentAttempt.objects.create(
            order=self.order,
            provider="fake",
            idempotency_key="payment-2",
            amount_units=self.order.amount_units,
            currency=self.order.currency,
            status=PaymentAttempt.Status.PENDING,
        )
        result = self.result(
            event_id="event-2",
            merchant_reference=second_attempt.merchant_reference,
            provider_reference="second-provider-reference",
        )

        outcome = process_payment_result(result)

        second_attempt.refresh_from_db()
        self.assertEqual(second_attempt.status, PaymentAttempt.Status.DUPLICATE)
        self.assertTrue(second_attempt.refund_required)
        self.assertEqual(outcome.order_status, Order.Status.PAID)
        self.assertEqual(LedgerEntry.objects.filter(order=self.order).count(), 2)

    def test_owner_can_retrieve_unclaimed_access_token(self):
        process_payment_result(self.result())
        client = APIClient()
        client.force_authenticate(self.buyer)

        response = client.get(
            f"/api/orders/{self.order.reference}/access-link/"
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Cache-Control"], "no-store")
        self.assertEqual(
            response.json()["token"],
            decrypt_access_token(
                AccessLink.objects.get(order=self.order).encrypted_token
            ),
        )

    def test_webhook_returns_unavailable_without_selected_provider(self):
        client = APIClient()
        with self.settings(DJANGO_PAYMENT_BACKEND=""):
            response = client.post("/api/payments/webhook/", b"{}", content_type="application/json")

        self.assertEqual(response.status_code, 503)
