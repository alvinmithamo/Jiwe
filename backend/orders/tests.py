from datetime import timedelta

from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import User
from catalog.models import RentalOffer, Title
from producers.models import ProducerProfile

from .models import Order
from .services import OfferUnavailable, OrderConflict, create_order


class OrderConstraintTests(TestCase):
    def setUp(self):
        user = User.objects.create_user("+254700000002")
        producer = ProducerProfile.objects.create(
            user=user,
            display_name="Test Producer",
        )
        title = Title.objects.create(
            producer=producer,
            title="Test Film",
            slug="order-test-film",
            kind=Title.Kind.FILM,
            status=Title.Status.LIVE,
        )
        self.offer = RentalOffer.objects.create(
            title=title,
            amount_units=100,
        )
        self.buyer = User.objects.create_user("+254700000003")

    def test_idempotency_key_is_unique_per_buyer(self):
        order_values = {
            "buyer": self.buyer,
            "offer": self.offer,
            "amount_units": 100,
            "payment_deadline_at": timezone.now() + timedelta(minutes=10),
            "idempotency_key": "client-order-1",
        }
        Order.objects.create(**order_values)

        with self.assertRaises(IntegrityError), transaction.atomic():
            Order.objects.create(**order_values)

    def test_create_order_snapshots_price_and_is_idempotent(self):
        order = create_order(
            buyer=self.buyer,
            offer_id=self.offer.pk,
            idempotency_key="order-request-1",
        )
        self.offer.amount_units = 250
        self.offer.access_duration_hours = 72
        self.offer.save(update_fields=["amount_units", "access_duration_hours"])

        repeated_order = create_order(
            buyer=self.buyer,
            offer_id=self.offer.pk,
            idempotency_key="order-request-1",
        )

        self.assertEqual(order.pk, repeated_order.pk)
        self.assertEqual(repeated_order.amount_units, 100)
        self.assertEqual(repeated_order.access_duration_hours, 48)
        self.assertEqual(repeated_order.producer_revenue_bps, 8500)

    def test_idempotency_key_cannot_be_reused_for_another_offer(self):
        create_order(
            buyer=self.buyer,
            offer_id=self.offer.pk,
            idempotency_key="order-request-2",
        )

        with self.assertRaises(OrderConflict):
            create_order(
                buyer=self.buyer,
                offer_id=self.offer.pk + 1,
                idempotency_key="order-request-2",
            )

    def test_inactive_offer_cannot_create_order(self):
        self.offer.is_active = False
        self.offer.save(update_fields=["is_active"])

        with self.assertRaises(OfferUnavailable):
            create_order(
                buyer=self.buyer,
                offer_id=self.offer.pk,
                idempotency_key="order-request-3",
            )

    def test_order_api_requires_idempotency_header(self):
        client = APIClient()
        client.force_authenticate(self.buyer)

        response = client.post(
            "/api/orders/",
            {"offer_id": self.offer.pk},
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertFalse(Order.objects.filter(buyer=self.buyer).exists())

    @override_settings(DJANGO_PAYMENT_BACKEND="")
    def test_payment_api_does_not_fake_success_without_provider(self):
        order = create_order(
            buyer=self.buyer,
            offer_id=self.offer.pk,
            idempotency_key="order-payment-unconfigured",
        )
        client = APIClient()
        client.force_authenticate(self.buyer)

        response = client.post(
            f"/api/orders/{order.reference}/payments/",
            {},
            format="json",
            HTTP_IDEMPOTENCY_KEY="payment-attempt-1",
        )

        self.assertEqual(response.status_code, 503)
        self.assertFalse(order.payment_attempts.exists())
