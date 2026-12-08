"""Walk through the failures paykit handles. Run: python demo.py"""
from paykit import FakeProvider, PaymentService, format_minor, reconcile, to_minor


def show(payment):
    print(f"  {payment.id}  {format_minor(payment.amount, payment.currency):>14}  "
          f"{payment.status.value:<10} {' | '.join(payment.history)}")


def main():
    provider = FakeProvider(decline_over=to_minor("5000.00", "EUR"))
    service = PaymentService(provider)

    print("1. Customer presses Pay twice (same idempotency key)")
    first = service.create("order-1001", "1250.00", "EUR")
    second = service.create("order-1001", "1250.00", "EUR")
    service.authorise(first.id)
    service.authorise(second.id)
    print(f"  same payment: {first is second}, PSP authorisations: {len(provider.authorisations)}")
    show(first)

    print("\n2. PSP authorises, but the response is lost (timeout)")
    lost = service.create("order-1002", "480.00", "EUR")
    provider.lose_next_response = True
    service.authorise(lost.id)
    print(f"  after timeout: {lost.status.value} (no blind retry)")
    service.resolve(lost.id)
    show(lost)

    print("\n3. Request never reaches the PSP")
    dropped = service.create("order-1003", "92.40", "EUR")
    provider.drop_next_request = True
    service.authorise(dropped.id)
    service.resolve(dropped.id)  # PSP says not_found -> safe retry
    show(dropped)

    print("\n4. Amount above the risk limit is declined")
    big = service.create("order-1004", "9999.00", "EUR")
    service.authorise(big.id)
    show(big)

    print("\n5. Capture, then refund one payment")
    refunded = service.create("order-1005", "3100.00", "EUR")
    service.authorise(refunded.id)
    for payment in (first, lost, dropped, refunded):
        service.capture(payment.id)
    service.capture(first.id)  # duplicate capture is a no-op
    service.refund(refunded.id)
    show(refunded)
    receivable = service.ledger.balance(PaymentService.RECEIVABLE, "EUR")
    print(f"  PSP owes us: {format_minor(receivable, 'EUR')}, ledger balanced: {service.ledger.is_balanced()}")

    print("\n6. Reconcile with the PSP settlement report")
    settlement = {
        first.id: (to_minor("1250.00", "EUR"), "EUR"),
        lost.id: (to_minor("475.20", "EUR"), "EUR"),      # PSP deducted a fee
        dropped.id: (to_minor("92.40", "EUR"), "EUR"),
        "pay_999999": (to_minor("10.00", "EUR"), "EUR"),  # we never saw this one
    }
    report = reconcile(service.ledger, settlement)
    print("  " + report.summary().replace("\n", "\n  "))


if __name__ == "__main__":
    main()
