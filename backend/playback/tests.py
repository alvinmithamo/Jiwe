from datetime import timedelta

from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

from access.models import AccessLink
from accounts.models import User
from catalog.models import RentalOffer, Title, VideoAsset
from orders.models import Order
from producers.models import ProducerProfile

from .models import PlaybackSession


class PlaybackSessionConstraintTests(TestCase):
    def setUp(self):
        user = User.objects.create_user("+254700000005")
        producer = ProducerProfile.objects.create(
            user=user,
            display_name="Playback Producer",
        )
        title = Title.objects.create(
            producer=producer,
            title="Playback Film",
            slug="playback-film",
            kind=Title.Kind.FILM,
        )
        self.asset = VideoAsset.objects.create(
            title=title,
            provider="test",
            provider_asset_id="playback-asset",
        )
        offer = RentalOffer.objects.create(title=title, amount_units=100)
        order = Order.objects.create(
            buyer=user,
            offer=offer,
            amount_units=100,
            payment_deadline_at=timezone.now() + timedelta(minutes=10),
        )
        self.access_link = AccessLink.objects.create(
            order=order,
            token_hash="hashed-token",
            expires_at=timezone.now() + timedelta(hours=48),
        )

    def test_only_one_active_playback_session_per_access_link(self):
        PlaybackSession.objects.create(
            access_link=self.access_link,
            video_asset=self.asset,
            session_token_hash="session-token-1",
            device_hash="device-1",
            expires_at=timezone.now() + timedelta(minutes=5),
        )

        with self.assertRaises(IntegrityError), transaction.atomic():
            PlaybackSession.objects.create(
                access_link=self.access_link,
                video_asset=self.asset,
                session_token_hash="session-token-2",
                device_hash="device-2",
                expires_at=timezone.now() + timedelta(minutes=5),
            )
