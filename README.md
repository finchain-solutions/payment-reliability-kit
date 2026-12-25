# Payment Reliability Kit

[![tests](https://github.com/finchain-solutions/payment-reliability-kit/actions/workflows/tests.yml/badge.svg)](https://github.com/finchain-solutions/payment-reliability-kit/actions/workflows/tests.yml)
![python](https://img.shields.io/badge/python-3.10%E2%80%933.13-blue)
![license](https://img.shields.io/badge/license-MIT-green)

A small, dependency-free Python library that shows how to keep a payment flow
correct when real life happens: customers press **Pay** twice, the payment
provider times out, and the settlement report does not match your books.

Built by [FinChain Solutions](https://finchain-solutions.com), a senior team for
payments, fintech and blockchain engineering.

## The problems it solves

| What goes wrong | What usually happens | How paykit closes it |
|---|---|---|
| Customer presses Pay twice | Two charges | Idempotency keys return the same payment; a reused key with a different amount is rejected |
| PSP times out after holding the money | Blind retry, double charge or "lost" payment | Explicit `UNKNOWN` state; `resolve()` asks the PSP for the status before anything else |
| Request never reached the PSP | Payment stuck forever | `resolve()` sees `not_found` and retries safely with the same idempotency key |
| Capture or refund processed twice | Money booked twice | Ledger postings are idempotent by transaction id |
| Rounding with floats | Cents appear or disappear | Integer minor units only; floats and extra decimals are rejected |
| PSP settles a different amount, or the same payment twice | Found weeks later by accounting | Reconciliation reports mismatches, missing settlements and unknown PSP rows |

## Payment states

```text
CREATED ──► AUTHORISED ──► CAPTURED ──► REFUNDED
   │            ▲
   │            │ resolve(): PSP says "authorised"
   ├──► UNKNOWN ┤
   │            │ resolve(): PSP says "declined"
   │            ▼
   └──────► DECLINED
   ▲
   └─ resolve(): PSP says "not_found" → safe retry
```

Every transition is checked; for example a declined payment can never be captured.

## Double-entry ledger

Each capture posts a balanced transaction:

| Account | Debit | Credit |
|---|---|---|
| `psp_receivable` (the PSP owes us) | 1250.00 EUR | |
| `merchant_payable` (we owe the merchant) | | 1250.00 EUR |

A refund posts the reverse. Unbalanced transactions are refused, and the ledger
can prove it is balanced at any moment (`ledger.is_balanced()`).

## Quick start

Requires Python 3.10+, no third-party packages.

```bash
git clone https://github.com/finchain-solutions/payment-reliability-kit.git
cd payment-reliability-kit
python demo.py
python -m unittest discover -s tests -v
```

Demo output (shortened):

```text
1. Customer presses Pay twice (same idempotency key)
  same payment: True, PSP authorisations: 1
2. PSP authorises, but the response is lost (timeout)
  after timeout: unknown (no blind retry)
  pay_000002      480.00 EUR  authorised created -> unknown | unknown -> authorised
...
6. Reconcile with the PSP settlement report
  Matched: 2
  MISMATCH  pay_000002: ledger 480.00 EUR != PSP 475.20 EUR
  MISSING IN LEDGER  pay_999999: 10.00 EUR
  Result: needs attention
```

## Usage

```python
from paykit import FakeProvider, PaymentService, load_settlement_csv, reconcile

service = PaymentService(FakeProvider())

payment = service.create("order-1001", "1250.00", "EUR")  # idempotency key from your checkout
service.authorise(payment.id)
if payment.status.value == "unknown":
    service.resolve(payment.id)                            # ask the PSP, never guess
service.capture(payment.id)

report = reconcile(service.ledger, load_settlement_csv("psp_report.csv"))
print(report.summary())
```

To use a real PSP (Stripe, Adyen, a stablecoin gateway), implement the same five
methods as `FakeProvider`: `authorise`, `get_status`, `reference_for`, `capture`, `refund`.

## Project layout

```text
paykit/
  money.py       integer minor units, safe parsing and formatting
  ledger.py      double-entry ledger with idempotent postings
  provider.py    PSP interface and a fake PSP that can time out or drop requests
  payments.py    payment state machine, idempotency keys, UNKNOWN handling
  reconcile.py   ledger vs PSP settlement report
demo.py          walk-through of every failure scenario
tests/           unit tests (run in GitHub Actions on Python 3.10–3.13)
```

## Scope

This is an educational reference, not a production payment system. A production
build also needs persistent storage with transactions and row locks, an outbox for
events, webhook signature checks, partial captures and refunds, FX, PCI DSS scope
control and monitoring.

## License

MIT
