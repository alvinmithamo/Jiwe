from datetime import timedelta

from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

from accounts.models import User
from catalog.models import RentalOffer, Title
from orders.models import Order
from producers.models import ProducerProfile

from .models import AccessLink


class AccessLinkConstraintTests(TestCase):
    def setUp(self):
        user = User.objects.create_user("+254700000006")
        producer = ProducerProfile.objects.create(
            user=user,
            display_name="Access Producer",
        )
        title = Title.objects.create(
            producer=producer,
            title="Access Film",
            slug="access-film",
            kind=Title.Kind.FILM,
        )
        offer = RentalOffer.objects.create(title=title, amount_units=100)
        order = Order.objects.create(
            buyer=user,
            offer=offer,
            amount_units=100,
            payment_deadline_at=timezone.now() + timedelta(minutes=10),
        )
        self.link = AccessLink.objects.create(
            order=order,
            token_hash="access-token-hash",
            expires_at=timezone.now() + timedelta(hours=48),
        )

    def test_device_reset_count_is_limited_to_two(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            AccessLink.objects.filter(pk=self.link.pk).update(reset_count=3)

    def test_expiry_must_follow_link_creation(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            AccessLink.objects.filter(pk=self.link.pk).update(
                expires_at=self.link.created_at - timedelta(seconds=1)
            )
