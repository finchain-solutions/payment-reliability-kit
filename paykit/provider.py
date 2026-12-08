"""Payment service provider (PSP) interface and an in-memory fake for demos and tests."""
from dataclasses import dataclass, field


class ProviderTimeout(Exception):
    """The PSP did not answer. The money may or may not be held."""


@dataclass(frozen=True)
class ProviderResult:
    approved: bool
    reference: str


@dataclass
class FakeProvider:
    """A PSP simulator.

    lose_next_response: the PSP authorises, but the answer is lost on the way back.
    drop_next_request:  the request never reaches the PSP.
    decline_over:       decline authorisations above this amount (minor units).
    """

    decline_over: int | None = None
    lose_next_response: bool = False
    drop_next_request: bool = False
    authorisations: dict = field(default_factory=dict)
    captures: dict = field(default_factory=dict)
    refunds: dict = field(default_factory=dict)

    def authorise(self, payment_id: str, amount: int, currency: str) -> ProviderResult:
        if self.drop_next_request:
            self.drop_next_request = False
            raise ProviderTimeout(payment_id)
        # Real PSPs accept an idempotency key; we use the payment id.
        if payment_id not in self.authorisations:
            approved = self.decline_over is None or amount <= self.decline_over
            self.authorisations[payment_id] = ProviderResult(approved, "psp_" + payment_id)
        if self.lose_next_response:
            self.lose_next_response = False
            raise ProviderTimeout(payment_id)
        return self.authorisations[payment_id]

    def get_status(self, payment_id: str) -> str:
        """'authorised', 'declined' or 'not_found'."""
        result = self.authorisations.get(payment_id)
        if result is None:
            return "not_found"
        return "authorised" if result.approved else "declined"

    def reference_for(self, payment_id: str) -> str:
        return self.authorisations[payment_id].reference

    def capture(self, reference: str, amount: int) -> None:
        self.captures.setdefault(reference, amount)

    def refund(self, reference: str, amount: int) -> None:
        self.refunds.setdefault(reference, amount)
