"""Payment lifecycle with idempotency keys and an explicit UNKNOWN state.

Problems this module closes:
* a customer presses "Pay" twice      -> idempotency key returns the same payment;
* the PSP times out                   -> payment goes to UNKNOWN, never blindly retried;
* the same capture is processed twice -> ledger posting is idempotent.
"""
import hashlib
import itertools
import json
from dataclasses import dataclass, field
from enum import Enum

from .ledger import Entry, Ledger
from .money import to_minor
from .provider import ProviderTimeout


class Status(str, Enum):
    CREATED = "created"
    AUTHORISED = "authorised"
    DECLINED = "declined"
    UNKNOWN = "unknown"
    CAPTURED = "captured"
    REFUNDED = "refunded"


ALLOWED_TRANSITIONS = {
    Status.CREATED: {Status.AUTHORISED, Status.DECLINED, Status.UNKNOWN},
    Status.UNKNOWN: {Status.AUTHORISED, Status.DECLINED, Status.CREATED},
    Status.AUTHORISED: {Status.CAPTURED},
    Status.CAPTURED: {Status.REFUNDED},
    Status.DECLINED: set(),
    Status.REFUNDED: set(),
}


class PaymentError(Exception):
    pass


class IdempotencyConflict(PaymentError):
    """The same idempotency key was reused with a different request."""


class InvalidTransition(PaymentError):
    pass


@dataclass
class Payment:
    id: str
    amount: int
    currency: str
    status: Status = Status.CREATED
    provider_ref: str | None = None
    history: list = field(default_factory=list)

    def move_to(self, new: Status) -> None:
        if new not in ALLOWED_TRANSITIONS[self.status]:
            raise InvalidTransition(f"{self.id}: {self.status.value} -> {new.value} is not allowed")
        self.history.append(f"{self.status.value} -> {new.value}")
        self.status = new


class PaymentService:
    RECEIVABLE = "psp_receivable"  # money the PSP owes us
    PAYABLE = "merchant_payable"   # money we owe the merchant

    def __init__(self, provider, ledger: Ledger | None = None):
        self.provider = provider
        self.ledger = ledger or Ledger()
        self.payments: dict[str, Payment] = {}
        self._idempotency: dict[str, tuple] = {}  # key -> (fingerprint, payment id)
        self._ids = itertools.count(1)

    # -- create -------------------------------------------------------------
    def create(self, idempotency_key: str, amount, currency: str) -> Payment:
        minor = to_minor(amount, currency)
        currency = currency.upper()
        fingerprint = hashlib.sha256(
            json.dumps({"amount": minor, "currency": currency}, sort_keys=True).encode()
        ).hexdigest()

        known = self._idempotency.get(idempotency_key)
        if known is not None:
            known_fingerprint, payment_id = known
            if known_fingerprint != fingerprint:
                raise IdempotencyConflict(f"Key {idempotency_key!r} was used for another request")
            return self.payments[payment_id]

        if minor <= 0:
            raise PaymentError("Amount must be positive")
        payment = Payment(id=f"pay_{next(self._ids):06d}", amount=minor, currency=currency)
        self.payments[payment.id] = payment
        self._idempotency[idempotency_key] = (fingerprint, payment.id)
        return payment

    # -- authorise ----------------------------------------------------------
    def authorise(self, payment_id: str) -> Payment:
        """Ask the PSP to hold the money. Calling it again never charges twice."""
        payment = self.get(payment_id)
        if payment.status is not Status.CREATED:
            return payment  # already decided, or UNKNOWN: use resolve()
        try:
            result = self.provider.authorise(payment.id, payment.amount, payment.currency)
        except ProviderTimeout:
            payment.move_to(Status.UNKNOWN)
            return payment
        payment.provider_ref = result.reference
        payment.move_to(Status.AUTHORISED if result.approved else Status.DECLINED)
        return payment

    def resolve(self, payment_id: str) -> Payment:
        """Settle an UNKNOWN payment by asking the PSP, not by retrying blindly."""
        payment = self.get(payment_id)
        if payment.status is not Status.UNKNOWN:
            return payment
        status = self.provider.get_status(payment.id)
        if status == "authorised":
            payment.provider_ref = self.provider.reference_for(payment.id)
            payment.move_to(Status.AUTHORISED)
        elif status == "declined":
            payment.move_to(Status.DECLINED)
        elif status != "not_found":  # for example "pending": still nobody knows, so do not retry
            raise PaymentError(f"{payment.id}: the PSP answered {status!r}, ask again later")
        else:  # the PSP never saw it, so a retry is safe
            payment.move_to(Status.CREATED)
            self.authorise(payment.id)
        return payment

    # -- capture and refund -------------------------------------------------
    def capture(self, payment_id: str) -> Payment:
        payment = self.get(payment_id)
        if payment.status is Status.CAPTURED:
            return payment
        if payment.status is not Status.AUTHORISED:
            raise InvalidTransition(f"Cannot capture a {payment.status.value} payment")
        self.provider.capture(payment.provider_ref, payment.amount)
        self.ledger.post(f"{payment.id}:capture", payment.id, [
            Entry(self.RECEIVABLE, payment.amount, payment.currency),
            Entry(self.PAYABLE, -payment.amount, payment.currency),
        ])
        payment.move_to(Status.CAPTURED)
        return payment

    def refund(self, payment_id: str) -> Payment:
        payment = self.get(payment_id)
        if payment.status is Status.REFUNDED:
            return payment
        if payment.status is not Status.CAPTURED:
            raise InvalidTransition(f"Cannot refund a {payment.status.value} payment")
        self.provider.refund(payment.provider_ref, payment.amount)
        self.ledger.post(f"{payment.id}:refund", payment.id, [
            Entry(self.PAYABLE, payment.amount, payment.currency),
            Entry(self.RECEIVABLE, -payment.amount, payment.currency),
        ])
        payment.move_to(Status.REFUNDED)
        return payment

    def get(self, payment_id: str) -> Payment:
        try:
            return self.payments[payment_id]
        except KeyError:
            raise PaymentError(f"Unknown payment {payment_id}") from None
