from dataclasses import dataclass
from uuid import UUID

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db import transaction
from django.utils import timezone
from django.utils.module_loading import import_string

from access.models import AccessLink
from access.tokens import create_access_token, validate_access_token_encryption
from ledger.models import LedgerAccount
from ledger.services import post_ledger_transaction
from orders.models import Order, Purchase
from orders.services import OrderConflict

from .models import PaymentAttempt, WebhookEvent
from .providers.base import (
    ConfirmedPaymentResult,
    PaymentInitiation,
    PaymentProvider,
    PaymentProviderError,
    ProviderPaymentStatus,
)


class OrderNotPayable(Exception):
    pass


class PaymentProviderNotConfigured(Exception):
    pass


class PaymentInitiationError(Exception):
    def __init__(self, attempt: PaymentAttempt):
        self.attempt = attempt


class WebhookConflict(Exception):
    pass


class PaymentAttemptNotFound(Exception):
    pass


class PaymentConfirmationError(Exception):
    def __init__(self, message: str, *, retryable: bool = False):
        super().__init__(message)
        self.retryable = retryable


@dataclass(frozen=True)
class PaymentOutcome:
    attempt_id: int
    order_id: int
    attempt_status: str
    order_status: str
    duplicate_event: bool = False
    refund_required: bool = False


def get_payment_provider() -> PaymentProvider:
    backend_path = settings.DJANGO_PAYMENT_BACKEND
    if not backend_path:
        raise PaymentProviderNotConfigured

    try:
        provider_class = import_string(backend_path)
    except ImportError as exc:
        raise ImproperlyConfigured(
            "DJANGO_PAYMENT_BACKEND could not be imported."
        ) from exc

    provider = provider_class()
    if not isinstance(provider, PaymentProvider) or not provider.name:
        raise ImproperlyConfigured(
            "DJANGO_PAYMENT_BACKEND must implement PaymentProvider and define name."
        )
    return provider


def initiate_payment(
    *,
    order_reference: UUID,
    buyer,
    idempotency_key: str,
) -> PaymentAttempt:
    key = idempotency_key.strip()
    if not key or len(key) > 128:
        raise ValueError("Idempotency-Key must be between 1 and 128 characters.")

    provider = get_payment_provider()
    validate_access_token_encryption()
    order_expired = False
    with transaction.atomic():
        order = Order.objects.select_for_update().get(
            reference=order_reference,
            buyer=buyer,
        )
        existing = PaymentAttempt.objects.filter(
            order=order,
            idempotency_key=key,
        ).first()
        if existing:
            if existing.provider != provider.name:
                raise OrderConflict(
                    "This idempotency key was used with a different provider."
                )
            return existing

        now = timezone.now()
        if order.status != Order.Status.PENDING:
            raise OrderNotPayable("This order is not awaiting payment.")
        if order.payment_deadline_at <= now:
            order.status = Order.Status.EXPIRED
            order.save(update_fields=["status"])
            order_expired = True
        else:
            attempt = PaymentAttempt.objects.create(
                order=order,
                provider=provider.name,
                idempotency_key=key,
                amount_units=order.amount_units,
                currency=order.currency,
            )

    if order_expired:
        raise OrderNotPayable("This order has expired.")

    try:
        initiation = provider.initiate_payment(
            merchant_reference=attempt.merchant_reference,
            phone=buyer.phone,
            amount_units=attempt.amount_units,
            currency=attempt.currency,
        )
        if (
            not isinstance(initiation, PaymentInitiation)
            or not isinstance(initiation.provider_reference, str)
            or not initiation.provider_reference.strip()
        ):
            raise PaymentProviderError("Provider returned an invalid initiation.")
    except PaymentProviderError as exc:
        with transaction.atomic():
            attempt = PaymentAttempt.objects.select_for_update().get(pk=attempt.pk)
            if attempt.status == PaymentAttempt.Status.INITIATED:
                if exc.outcome_unknown:
                    attempt.status = PaymentAttempt.Status.INITIATION_UNKNOWN
                    attempt.failure_code = "initiation_unknown"
                else:
                    attempt.status = PaymentAttempt.Status.FAILED
                    attempt.failure_code = "initiation_failed"
                    attempt.completed_at = timezone.now()
                attempt.failure_message = "The payment provider could not confirm initiation."
                attempt.save(
                    update_fields=[
                        "status",
                        "failure_code",
                        "failure_message",
                        "completed_at",
                        "updated_at",
                    ]
                )
        raise PaymentInitiationError(attempt) from exc

    with transaction.atomic():
        attempt = PaymentAttempt.objects.select_for_update().get(pk=attempt.pk)
        attempt.provider_reference = initiation.provider_reference
        attempt.initiation_message = initiation.customer_message[:240]
        if attempt.status == PaymentAttempt.Status.INITIATED:
            attempt.status = PaymentAttempt.Status.PENDING
        attempt.save(
            update_fields=[
                "provider_reference",
                "initiation_message",
                "status",
                "updated_at",
            ]
        )
    return attempt


def _mark_event_processed(event: WebhookEvent, now) -> None:
    event.processed_at = now
    event.processing_error = ""
    event.save(update_fields=["processed_at", "processing_error"])


def _provider_result_outcome(
    attempt: PaymentAttempt,
    order: Order,
    *,
    duplicate_event: bool = False,
) -> PaymentOutcome:
    return PaymentOutcome(
        attempt_id=attempt.pk,
        order_id=order.pk,
        attempt_status=attempt.status,
        order_status=order.status,
        duplicate_event=duplicate_event,
        refund_required=attempt.refund_required,
    )


def _settle_confirmed_result(result: ConfirmedPaymentResult) -> PaymentOutcome:
    now = timezone.now()
    with transaction.atomic():
        event, created = WebhookEvent.objects.get_or_create(
            provider=result.provider,
            event_id=result.event_id,
            defaults={
                "event_type": result.event_type[:100],
                "payload_digest": result.payload_digest,
                "merchant_reference": result.merchant_reference,
                "provider_reference": result.provider_reference,
                "status": result.status,
                "amount_units": result.amount_units,
                "currency": result.currency,
            },
        )
        if not created:
            if event.payload_digest != result.payload_digest:
                raise WebhookConflict(
                    "The provider reused an event ID with a different payload."
                )
            if event.processed_at:
                attempt = (
                    PaymentAttempt.objects.select_related("order")
                    .filter(
                        provider=result.provider,
                        merchant_reference=result.merchant_reference,
                    )
                    .first()
                )
                if attempt is None:
                    raise PaymentAttemptNotFound
                return _provider_result_outcome(
                    attempt,
                    attempt.order,
                    duplicate_event=True,
                )

        attempt = (
            PaymentAttempt.objects.select_for_update()
            .filter(
                provider=result.provider,
                merchant_reference=result.merchant_reference,
            )
            .first()
        )
        if attempt is None:
            raise PaymentAttemptNotFound

        event.merchant_reference = result.merchant_reference
        event.provider_reference = result.provider_reference
        event.status = result.status
        event.amount_units = result.amount_units
        event.currency = result.currency
        event.payment_attempt = attempt
        event.save(
            update_fields=[
                "merchant_reference",
                "provider_reference",
                "status",
                "amount_units",
                "currency",
                "payment_attempt",
            ]
        )

        order = (
            Order.objects.select_for_update()
            .select_related(
                "offer__title__producer",
                "offer__season__title__producer",
                "offer__episode__season__title__producer",
            )
            .get(pk=attempt.order_id)
        )
        if attempt.status == PaymentAttempt.Status.SUCCEEDED:
            if (
                result.status == "success"
                and result.provider_reference != attempt.provider_reference
            ):
                attempt.status = PaymentAttempt.Status.DUPLICATE
                attempt.refund_required = True
                attempt.failure_code = "duplicate_success"
                attempt.failure_message = "A second provider reference reported success for this attempt."
                attempt.completed_at = now
                attempt.save(
                    update_fields=[
                        "status",
                        "refund_required",
                        "failure_code",
                        "failure_message",
                        "completed_at",
                        "updated_at",
                    ]
                )
            _mark_event_processed(event, now)
            return _provider_result_outcome(attempt, order)

        if (
            attempt.provider_reference
            and result.provider_reference
            and attempt.provider_reference != result.provider_reference
        ):
            attempt.received_amount_units = result.amount_units
            attempt.received_currency = result.currency
            attempt.status = PaymentAttempt.Status.REVIEW
            attempt.failure_code = "provider_reference_mismatch"
            attempt.failure_message = "Provider reference did not match the payment attempt."
            attempt.refund_required = True
            attempt.completed_at = now
            attempt.save(
                update_fields=[
                    "received_amount_units",
                    "received_currency",
                    "status",
                    "failure_code",
                    "failure_message",
                    "refund_required",
                    "completed_at",
                    "updated_at",
                ]
            )
            _mark_event_processed(event, now)
            return _provider_result_outcome(attempt, order)

        if result.provider_reference and not attempt.provider_reference:
            attempt.provider_reference = result.provider_reference
        attempt.received_amount_units = result.amount_units
        attempt.received_currency = result.currency

        if (
            result.amount_units != attempt.amount_units
            or result.currency != attempt.currency
        ):
            attempt.status = PaymentAttempt.Status.REVIEW
            attempt.failure_code = "amount_or_currency_mismatch"
            attempt.failure_message = "Provider result did not match the requested amount."
            attempt.refund_required = True
            attempt.completed_at = now
            attempt.save(
                update_fields=[
                    "provider_reference",
                    "received_amount_units",
                    "received_currency",
                    "status",
                    "failure_code",
                    "failure_message",
                    "refund_required",
                    "completed_at",
                    "updated_at",
                ]
            )
            _mark_event_processed(event, now)
            return _provider_result_outcome(attempt, order)

        if result.status != "success":
            attempt.status = {
                "failed": PaymentAttempt.Status.FAILED,
                "cancelled": PaymentAttempt.Status.CANCELLED,
                "expired": PaymentAttempt.Status.EXPIRED,
            }[result.status]
            attempt.completed_at = now
            attempt.save(
                update_fields=[
                    "provider_reference",
                    "received_amount_units",
                    "received_currency",
                    "status",
                    "completed_at",
                    "updated_at",
                ]
            )
            _mark_event_processed(event, now)
            return _provider_result_outcome(attempt, order)

        purchase = Purchase.objects.filter(order=order).first()
        if purchase or order.status in {Order.Status.CANCELLED, Order.Status.REFUNDED}:
            attempt.status = PaymentAttempt.Status.DUPLICATE
            attempt.refund_required = True
            attempt.failure_code = "duplicate_success"
            attempt.failure_message = "Payment succeeded after this order was fulfilled or closed."
            attempt.completed_at = now
            attempt.save(
                update_fields=[
                    "provider_reference",
                    "received_amount_units",
                    "received_currency",
                    "status",
                    "refund_required",
                    "failure_code",
                    "failure_message",
                    "completed_at",
                    "updated_at",
                ]
            )
            _mark_event_processed(event, now)
            return _provider_result_outcome(attempt, order)

        if order.offer.title_id:
            title = order.offer.title
        elif order.offer.season_id:
            title = order.offer.season.title
        else:
            title = order.offer.episode.season.title
        producer = title.producer
        producer_share = order.amount_units * order.producer_revenue_bps // 10000
        platform_share = order.amount_units - producer_share
        producer_account, _ = LedgerAccount.objects.get_or_create(
            kind=LedgerAccount.Kind.PRODUCER,
            producer=producer,
            currency=order.currency,
        )
        platform_account, _ = LedgerAccount.objects.get_or_create(
            kind=LedgerAccount.Kind.PLATFORM,
            producer=None,
            currency=order.currency,
        )
        postings = []
        if producer_share:
            postings.append((producer_account, producer_share, "Producer rental share"))
        if platform_share:
            postings.append((platform_account, platform_share, "Jiwe platform share"))

        post_ledger_transaction(
            idempotency_key=f"sale:order:{order.pk}",
            description=f"Rental sale {order.reference}",
            expected_total_units=order.amount_units,
            postings=postings,
            order=order,
            payment_attempt=attempt,
        )

        _, token_hash, encrypted_token = create_access_token()
        Purchase.objects.create(
            order=order,
            payment_attempt=attempt,
            access_duration_hours=order.access_duration_hours,
        )
        AccessLink.objects.create(
            order=order,
            token_hash=token_hash,
            encrypted_token=encrypted_token,
            expires_at=None,
        )

        attempt.status = PaymentAttempt.Status.SUCCEEDED
        attempt.completed_at = now
        attempt.save(
            update_fields=[
                "provider_reference",
                "received_amount_units",
                "received_currency",
                "status",
                "completed_at",
                "updated_at",
            ]
        )
        order.status = Order.Status.PAID
        order.paid_at = now
        order.save(update_fields=["status", "paid_at"])
        _mark_event_processed(event, now)
        return _provider_result_outcome(attempt, order)


def process_payment_result(result: ConfirmedPaymentResult) -> PaymentOutcome:
    if (
        not isinstance(result, ConfirmedPaymentResult)
        or not isinstance(result.provider, str)
        or not result.provider
        or len(result.provider) > 40
        or not isinstance(result.event_id, str)
        or not result.event_id
        or len(result.event_id) > 200
        or not isinstance(result.event_type, str)
        or not result.event_type
        or len(result.event_type) > 100
        or not isinstance(result.provider_reference, str)
        or not result.provider_reference
        or len(result.provider_reference) > 160
        or not isinstance(result.amount_units, int)
        or result.amount_units < 0
        or not isinstance(result.currency, str)
        or len(result.currency) != 3
        or not result.currency.isalpha()
        or not result.currency.isupper()
        or result.status not in {"success", "failed", "cancelled", "expired"}
        or not isinstance(result.payload_digest, str)
        or len(result.payload_digest) != 64
    ):
        raise PaymentConfirmationError("Payment provider result is malformed.")
    try:
        int(result.payload_digest, 16)
    except ValueError as exc:
        raise PaymentConfirmationError(
            "Webhook payload digest must be hexadecimal."
        ) from exc

    provider = get_payment_provider()
    if provider.name != result.provider:
        raise PaymentConfirmationError("Payment result provider did not match configuration.")

    try:
        provider_status = provider.confirm_payment(result)
    except PaymentProviderError as exc:
        raise PaymentConfirmationError(
            "The provider could not confirm the payment status.",
            retryable=exc.outcome_unknown,
        ) from exc

    if not isinstance(provider_status, ProviderPaymentStatus) or (
        provider_status.merchant_reference != result.merchant_reference
        or provider_status.provider_reference != result.provider_reference
        or provider_status.status != result.status
        or provider_status.amount_units != result.amount_units
        or provider_status.currency != result.currency
    ):
        raise PaymentConfirmationError(
            "Provider confirmation did not match the webhook result."
        )

    return _settle_confirmed_result(result)
