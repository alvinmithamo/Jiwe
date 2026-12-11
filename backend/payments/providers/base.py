from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal
from uuid import UUID


ProviderResultStatus = Literal["success", "failed", "cancelled", "expired"]


@dataclass(frozen=True)
class PaymentInitiation:
    provider_reference: str
    customer_message: str = ""


@dataclass(frozen=True)
class ConfirmedPaymentResult:
    provider: str
    event_id: str
    event_type: str
    payload_digest: str
    merchant_reference: UUID
    provider_reference: str
    status: ProviderResultStatus
    amount_units: int
    currency: str


@dataclass(frozen=True)
class ProviderPaymentStatus:
    merchant_reference: UUID
    provider_reference: str
    status: ProviderResultStatus
    amount_units: int
    currency: str


class PaymentProviderError(Exception):
    def __init__(self, message: str, *, outcome_unknown: bool = True):
        super().__init__(message)
        self.outcome_unknown = outcome_unknown


class PaymentProvider(ABC):
    name: str

    @abstractmethod
    def parse_webhook(
        self,
        *,
        headers: Mapping[str, str],
        body: bytes,
    ) -> ConfirmedPaymentResult:
        """Verify the provider signature and normalize the callback."""
        raise NotImplementedError

    @abstractmethod
    def initiate_payment(
        self,
        *,
        merchant_reference: UUID,
        phone: str,
        amount_units: int,
        currency: str,
    ) -> PaymentInitiation:
        raise NotImplementedError

    @abstractmethod
    def confirm_payment(
        self,
        result: ConfirmedPaymentResult,
    ) -> ProviderPaymentStatus:
        """Query the provider and return its authoritative payment result."""
        raise NotImplementedError
