from django.urls import path

from .views import (
    AccessLinkView,
    OrderCreateView,
    OrderDetailView,
    PaymentInitiationView,
)


app_name = "orders"

urlpatterns = [
    path("", OrderCreateView.as_view(), name="create"),
    path("<uuid:order_reference>/", OrderDetailView.as_view(), name="detail"),
    path(
        "<uuid:order_reference>/payments/",
        PaymentInitiationView.as_view(),
        name="payment-initiation",
    ),
    path(
        "<uuid:order_reference>/access-link/",
        AccessLinkView.as_view(),
        name="access-link",
    ),
]
