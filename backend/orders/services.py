from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from catalog.models import RentalOffer
from .models import Order


class OrderConflict(Exception):
    pass


class OfferUnavailable(Exception):
    pass


def _offer_title(offer: RentalOffer):
    if offer.title_id:
        return offer.title
    if offer.season_id:
        return offer.season.title
    if offer.episode_id:
        return offer.episode.season.title
    raise OfferUnavailable("The rental offer has no content target.")


def create_order(*, buyer, offer_id: int, idempotency_key: str) -> Order:
    key = idempotency_key.strip()
    if not key or len(key) > 128:
        raise ValueError("Idempotency-Key must be between 1 and 128 characters.")

    with transaction.atomic():
        existing = (
            Order.objects.select_for_update()
            .filter(buyer=buyer, idempotency_key=key)
            .first()
        )
        if existing:
            if existing.offer_id != offer_id:
                raise OrderConflict(
                    "This idempotency key was already used for another offer."
                )
            return existing

        offer = (
            RentalOffer.objects.select_for_update()
            .select_related(
                "title",
                "season__title",
                "episode__season__title",
            )
            .filter(pk=offer_id, is_active=True)
            .first()
        )
        title = _offer_title(offer) if offer else None
        if offer is None or title.status != title.Status.LIVE:
            raise OfferUnavailable("This rental offer is not available.")

        order, _ = Order.objects.get_or_create(
            buyer=buyer,
            idempotency_key=key,
            defaults={
                "offer": offer,
                "amount_units": offer.amount_units,
                "currency": offer.currency,
                "access_duration_hours": offer.access_duration_hours,
                "producer_revenue_bps": settings.PRODUCER_REVENUE_BPS,
                "payment_deadline_at": timezone.now()
                + timedelta(seconds=settings.ORDER_PAYMENT_TIMEOUT_SECONDS),
            },
        )
        if order.offer_id != offer.pk:
            raise OrderConflict(
                "This idempotency key was already used for another offer."
            )
        return order
