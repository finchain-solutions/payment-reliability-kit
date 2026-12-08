import os
import tempfile
import unittest

from paykit import (
    Entry, FakeProvider, IdempotencyConflict, InvalidTransition, Ledger, LedgerError,
    PaymentService, Status, format_minor, load_settlement_csv, reconcile, to_minor,
)


class MoneyTest(unittest.TestCase):
    def test_to_minor(self):
        self.assertEqual(to_minor("12.50", "EUR"), 1250)
        self.assertEqual(to_minor("1", "JPY"), 1)
        self.assertEqual(to_minor("0.000001", "USDC"), 1)

    def test_rejects_float_and_extra_precision(self):
        with self.assertRaises(TypeError):
            to_minor(12.5, "EUR")
        with self.assertRaises(ValueError):
            to_minor("12.345", "EUR")
        with self.assertRaises(ValueError):
            to_minor("abc", "EUR")
        with self.assertRaises(ValueError):
            to_minor("1", "XYZ")

    def test_format(self):
        self.assertEqual(format_minor(1250, "eur"), "12.50 EUR")


class LedgerTest(unittest.TestCase):
    def test_rejects_unbalanced(self):
        with self.assertRaises(LedgerError):
            Ledger().post("t1", "r", [Entry("a", 100, "EUR"), Entry("b", -90, "EUR")])

    def test_posting_is_idempotent(self):
        ledger = Ledger()
        entries = [Entry("a", 100, "EUR"), Entry("b", -100, "EUR")]
        ledger.post("t1", "r", entries)
        ledger.post("t1", "r", entries)
        self.assertEqual(ledger.balance("a", "EUR"), 100)
        with self.assertRaises(LedgerError):
            ledger.post("t1", "r", [Entry("a", 200, "EUR"), Entry("b", -200, "EUR")])
        self.assertTrue(ledger.is_balanced())


class PaymentTest(unittest.TestCase):
    def setUp(self):
        self.provider = FakeProvider(decline_over=500_000)
        self.service = PaymentService(self.provider)

    def test_same_key_returns_same_payment(self):
        a = self.service.create("k1", "10.00", "EUR")
        b = self.service.create("k1", "10.0", "eur")
        self.assertIs(a, b)
        with self.assertRaises(IdempotencyConflict):
            self.service.create("k1", "11.00", "EUR")

    def test_double_authorise_charges_once(self):
        p = self.service.create("k1", "10.00", "EUR")
        self.service.authorise(p.id)
        self.service.authorise(p.id)
        self.assertEqual(p.status, Status.AUTHORISED)
        self.assertEqual(len(self.provider.authorisations), 1)

    def test_lost_response_goes_to_unknown_then_resolves(self):
        p = self.service.create("k1", "10.00", "EUR")
        self.provider.lose_next_response = True
        self.service.authorise(p.id)
        self.assertEqual(p.status, Status.UNKNOWN)
        self.service.authorise(p.id)  # must not retry while UNKNOWN
        self.assertEqual(p.status, Status.UNKNOWN)
        self.service.resolve(p.id)
        self.assertEqual(p.status, Status.AUTHORISED)
        self.assertIsNotNone(p.provider_ref)

    def test_dropped_request_is_retried_safely(self):
        p = self.service.create("k1", "10.00", "EUR")
        self.provider.drop_next_request = True
        self.service.authorise(p.id)
        self.service.resolve(p.id)
        self.assertEqual(p.status, Status.AUTHORISED)
        self.assertEqual(len(self.provider.authorisations), 1)

    def test_decline(self):
        p = self.service.create("k1", "9000.00", "EUR")
        self.service.authorise(p.id)
        self.assertEqual(p.status, Status.DECLINED)
        with self.assertRaises(InvalidTransition):
            self.service.capture(p.id)

    def test_capture_and_refund_post_to_ledger_once(self):
        p = self.service.create("k1", "10.00", "EUR")
        self.service.authorise(p.id)
        self.service.capture(p.id)
        self.service.capture(p.id)
        self.assertEqual(self.service.ledger.balance(PaymentService.RECEIVABLE, "EUR"), 1000)
        self.service.refund(p.id)
        self.service.refund(p.id)
        self.assertEqual(self.service.ledger.balance(PaymentService.RECEIVABLE, "EUR"), 0)
        self.assertTrue(self.service.ledger.is_balanced())

    def test_cannot_capture_before_authorise(self):
        p = self.service.create("k1", "10.00", "EUR")
        with self.assertRaises(InvalidTransition):
            self.service.capture(p.id)


class ReconcileTest(unittest.TestCase):
    def test_finds_all_discrepancies(self):
        service = PaymentService(FakeProvider())
        ids = []
        for key, amount in (("a", "10.00"), ("b", "20.00"), ("c", "30.00")):
            p = service.create(key, amount, "EUR")
            service.authorise(p.id)
            service.capture(p.id)
            ids.append(p.id)
        settlement = {ids[0]: (1000, "EUR"), ids[1]: (1990, "EUR"), "pay_x": (500, "EUR")}
        report = reconcile(service.ledger, settlement)
        self.assertEqual(report.matched, [ids[0]])
        self.assertEqual([m[0] for m in report.amount_mismatch], [ids[1]])
        self.assertEqual([m[0] for m in report.missing_in_psp], [ids[2]])
        self.assertEqual([m[0] for m in report.missing_in_ledger], ["pay_x"])
        self.assertFalse(report.ok)

    def test_load_csv(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "report.csv")
            with open(path, "w", encoding="utf-8") as f:
                f.write("payment_id,amount,currency\npay_000001,12.50,eur\n")
            self.assertEqual(load_settlement_csv(path), {"pay_000001": (1250, "EUR")})


if __name__ == "__main__":
    unittest.main()
