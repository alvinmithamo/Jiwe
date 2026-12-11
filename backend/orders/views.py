from django.http import Http404
from django.utils import timezone
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from access.models import AccessLink
from access.tokens import AccessTokenError, decrypt_access_token
from payments.services import (
    OrderNotPayable,
    PaymentInitiationError,
    PaymentProviderNotConfigured,
    initiate_payment,
)

from .models import Order
from .serializers import OrderCreateSerializer, OrderSerializer
from .services import OfferUnavailable, OrderConflict, create_order


class OrderCreateView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = OrderCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            order = create_order(
                buyer=request.user,
                offer_id=serializer.validated_data["offer_id"],
                idempotency_key=request.headers.get("Idempotency-Key", ""),
            )
        except ValueError as exc:
            return Response(
                {"detail": str(exc)},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except OrderConflict as exc:
            return Response(
                {"detail": str(exc)},
                status=status.HTTP_409_CONFLICT,
            )
        except OfferUnavailable as exc:
            return Response(
                {"detail": str(exc)},
                status=status.HTTP_404_NOT_FOUND,
            )
        return Response(OrderSerializer(order).data, status=status.HTTP_200_OK)


class OrderDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, order_reference):
        order = (
            Order.objects.filter(
                reference=order_reference,
                buyer=request.user,
            )
            .prefetch_related("payment_attempts")
            .first()
        )
        if order is None:
            raise Http404
        return Response(OrderSerializer(order).data)


class PaymentInitiationView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, order_reference):
        try:
            attempt = initiate_payment(
                order_reference=order_reference,
                buyer=request.user,
                idempotency_key=request.headers.get("Idempotency-Key", ""),
            )
        except ValueError as exc:
            return Response(
                {"detail": str(exc)},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except Order.DoesNotExist as exc:
            raise Http404 from exc
        except OrderNotPayable as exc:
            return Response(
                {"detail": str(exc)},
                status=status.HTTP_409_CONFLICT,
            )
        except PaymentProviderNotConfigured:
            return Response(
                {"detail": "Payment provider is not configured."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        except PaymentInitiationError as exc:
            return Response(
                {
                    "detail": "The provider could not confirm payment initiation.",
                    "payment_attempt": {
                        "status": exc.attempt.status,
                        "merchant_reference": str(exc.attempt.merchant_reference),
                    },
                },
                status=status.HTTP_502_BAD_GATEWAY,
            )
        from payments.serializers import PaymentAttemptSerializer

        return Response(PaymentAttemptSerializer(attempt).data)


class AccessLinkView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, order_reference):
        order = (
            Order.objects.filter(reference=order_reference, buyer=request.user)
            .select_related("purchase")
            .first()
        )
        if order is None:
            raise Http404
        if order.status != Order.Status.PAID:
            return Response(
                {"detail": "Access is available after payment is confirmed."},
                status=status.HTTP_409_CONFLICT,
            )

        try:
            access_link = AccessLink.objects.get(order=order)
        except AccessLink.DoesNotExist as exc:
            raise Http404 from exc

        if access_link.revoked_at or access_link.claimed_at:
            return Response(
                {"detail": "This access link is no longer available."},
                status=status.HTTP_410_GONE,
            )
        if (
            order.purchase.watch_window_expires_at
            and order.purchase.watch_window_expires_at <= timezone.now()
        ):
            return Response(
                {"detail": "The rental viewing window has expired."},
                status=status.HTTP_410_GONE,
            )
        try:
            token = decrypt_access_token(access_link.encrypted_token)
        except AccessTokenError:
            return Response(
                {"detail": "The access link could not be retrieved."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )
        response = Response({"token": token})
        response["Cache-Control"] = "no-store"
        return response
