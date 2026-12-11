from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from .providers.base import PaymentProviderError
from .services import (
    PaymentConfirmationError,
    PaymentAttemptNotFound,
    PaymentProviderNotConfigured,
    WebhookConflict,
    get_payment_provider,
    process_payment_result,
)


class PaymentWebhookView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request):
        try:
            provider = get_payment_provider()
        except PaymentProviderNotConfigured:
            return Response(
                {"detail": "Payment provider is not configured."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        try:
            result = provider.parse_webhook(
                headers=request.headers,
                body=request.body,
            )
        except PaymentProviderError as exc:
            return Response(
                {"detail": "Payment callback could not be verified."},
                status=(
                    status.HTTP_503_SERVICE_UNAVAILABLE
                    if exc.outcome_unknown
                    else status.HTTP_400_BAD_REQUEST
                ),
            )

        try:
            outcome = process_payment_result(result)
        except PaymentAttemptNotFound:
            return Response(
                {"detail": "Payment attempt was not found."},
                status=status.HTTP_404_NOT_FOUND,
            )
        except WebhookConflict:
            return Response(
                {"detail": "Webhook event ID conflicts with a prior payload."},
                status=status.HTTP_409_CONFLICT,
            )
        except PaymentConfirmationError as exc:
            return Response(
                {"detail": str(exc)},
                status=(
                    status.HTTP_503_SERVICE_UNAVAILABLE
                    if exc.retryable
                    else status.HTTP_502_BAD_GATEWAY
                ),
            )
        return Response(
            {
                "status": outcome.attempt_status,
                "order_status": outcome.order_status,
                "duplicate_event": outcome.duplicate_event,
                "refund_required": outcome.refund_required,
            }
        )
