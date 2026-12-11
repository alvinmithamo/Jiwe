import logging

from django.contrib.auth import login, logout
from django.http import JsonResponse
from django.middleware.csrf import get_token
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_protect, ensure_csrf_cookie
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .serializers import OtpRequestSerializer, OtpVerifySerializer
from .services import (
    ExpiredOtp,
    InvalidOtp,
    issue_otp,
    verify_otp,
)
from .sms import SMSDeliveryError


logger = logging.getLogger(__name__)


@ensure_csrf_cookie
def csrf_token(request):
    return JsonResponse({"csrfToken": get_token(request)})


@method_decorator(csrf_protect, name="dispatch")
class OtpRequestView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request):
        serializer = OtpRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            issue_otp(
                serializer.validated_data["phone"].strip(),
                request.META.get("REMOTE_ADDR"),
            )
        except SMSDeliveryError:
            logger.exception("SMS provider failed to deliver a login OTP.")
            return Response(
                {"detail": "We could not send a code right now. Please try again."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        return Response(
            {"detail": "A verification code has been sent."},
            status=status.HTTP_202_ACCEPTED,
        )


@method_decorator(csrf_protect, name="dispatch")
class OtpVerifyView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request):
        serializer = OtpVerifySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            user = verify_otp(
                serializer.validated_data["phone"].strip(),
                serializer.validated_data["code"],
            )
        except (InvalidOtp, ExpiredOtp):
            return Response(
                {"detail": "The code is invalid or expired."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        login(request, user, backend="django.contrib.auth.backends.ModelBackend")
        return Response({"detail": "Authenticated."})


@method_decorator(csrf_protect, name="dispatch")
class LogoutView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        logout(request)
        return Response({"detail": "Logged out."})
