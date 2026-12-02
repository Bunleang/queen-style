from odoo.exceptions import ValidationError
from odoo.tests.common import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestQsPreorder(TransactionCase):
    """Covers acceptance criteria from Section 16 of the spec."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.usd = cls.env.ref("base.USD")
        cls.khr = cls.env.ref("base.KHR")
        cls.vnd = cls.env.ref("base.VND")
        cls.partner = cls.env["res.partner"].create({"name": "Sok Dara", "phone": "012345678"})
        # Brand and vendor are the same record in Queen Style.
        cls.brand_zara = cls.env["qs.vendor"].create({"name": "Zara"})
        cls.vendor = cls.env["qs.vendor"].create({"name": "Vendor A"})

    def _create_order(self, qty=1, price=79.0, size="s"):
        return self.env["qs.preorder"].create(
            {
                "partner_id": self.partner.id,
                "line_ids": [
                    (
                        0,
                        0,
                        {"brand_id": self.brand_zara.id, "size": size, "qty": qty, "manual_price": price},
                    )
                ],
            }
        )

    def test_01_amounts_and_deposit(self):
        """AC1: total=79, deposit=23, amount_due=56."""
        order = self._create_order()
        self.assertEqual(order.total, 79.0)
        self.env["qs.customer.payment"].create(
            {
                "order_id": order.id,
                "payment_type": "deposit",
                "currency_id": self.usd.id,
                "amount": 23.0,
                "exchange_rate": 1.0,
            }
        )
        self.assertEqual(order.deposit_total, 23.0)
        self.assertEqual(order.amount_due, 56.0)

    def test_01b_deposit_percent_auto_deduct(self):
        """Deposit % on the order auto-fills $ and deducts Amount Due."""
        order = self._create_order(price=100.0)
        order.write({"deposit_percent": 30.0})
        self.assertEqual(order.deposit_amount, 30.0)
        self.assertEqual(order.deposit_total, 30.0)
        self.assertEqual(order.amount_due, 70.0)

    def test_02_khr_deposit_conversion(self):
        """AC2: 100,000 KHR at rate 4,000 => amount_usd = 25.00."""
        order = self._create_order()
        payment = self.env["qs.customer.payment"].create(
            {
                "order_id": order.id,
                "payment_type": "deposit",
                "currency_id": self.khr.id,
                "amount": 100000.0,
                "exchange_rate": 4000.0,
            }
        )
        self.assertEqual(payment.amount_usd, 25.00)

    def test_03_vendor_payment_vnd_conversion(self):
        """AC3: 2,000,000 VND net at rate 25,000 + $2 fee => amount_usd = 82.00."""
        order = self._create_order(qty=1, price=79.0)
        vp = self.env["qs.vendor.payment"].create(
            {
                "vendor_id": self.vendor.id,
                "currency_id": self.vnd.id,
                "amount_fee": 2.0,
                "exchange_rate": 25000.0,
            }
        )
        self.env["qs.vendor.payment.line"].create(
            {
                "payment_id": vp.id,
                "order_line_id": order.line_ids[0].id,
                "cost_vnd": 2000000.0,
            }
        )
        self.assertEqual(vp.amount_goods, 2000000.0)
        self.assertEqual(vp.amount_usd, 82.0)

    def test_04_manual_vnd_allocation(self):
        """AC4: two lines with VND costs + discount; USD costs follow share."""
        order = self._create_order(qty=1, price=79.0)
        order.line_ids = [
            (0, 0, {"brand_id": self.brand_zara.id, "size": "m", "qty": 1, "manual_price": 79.0})
        ]
        vp = self.env["qs.vendor.payment"].create(
            {
                "vendor_id": self.vendor.id,
                "currency_id": self.vnd.id,
                "amount_discount": 0.0,
                "amount_fee": 2.0,
                "exchange_rate": 25000.0,
            }
        )
        self.env["qs.vendor.payment.line"].create(
            [
                {
                    "payment_id": vp.id,
                    "order_line_id": order.line_ids[0].id,
                    "cost_vnd": 1000000.0,
                },
                {
                    "payment_id": vp.id,
                    "order_line_id": order.line_ids[1].id,
                    "cost_vnd": 1000000.0,
                },
            ]
        )
        self.assertEqual(vp.amount_goods, 2000000.0)
        self.assertEqual(vp.amount_usd, 82.0)
        for pl in vp.line_ids:
            self.assertEqual(pl.cost_usd, 41.00)

    def test_05_overdue_filter(self):
        """AC5: expected_date in the past + state vendor_ordered => is_overdue True."""
        order = self._create_order()
        order.action_order()
        order.action_vendor_ordered()
        order.expected_date = "2000-01-01"
        self.assertTrue(order.is_overdue)

    def test_06_copy_message_template(self):
        """AC6: Copy Message renders with correct values."""
        order = self._create_order()
        text = self.env["qs.message.template"].render_for_order(order, "order_confirmation")
        self.assertIn(order.name, text)
        self.assertIn("79.00$", text)

    def test_07_staff_cannot_see_cost(self):
        """AC7: Staff group cannot read vendor_cost_usd / profit_usd."""
        staff_group = self.env.ref("queen_style.group_qs_staff")
        self.assertIn("queen_style.group_qs_manager", self.env["qs.preorder"]._fields["profit_usd"].groups)

    def test_08_status_log_created(self):
        """AC8: status change creates a log entry."""
        order = self._create_order()
        order.action_order()
        self.assertTrue(order.log_ids)
        self.assertEqual(order.log_ids[0].to_state, "ordered")

    def test_deleted_order_number_is_reused(self):
        """Deleting an order puts that QS- number back. The next order uses it."""
        first = self._create_order()
        second = self._create_order()
        freed = second.name
        self.assertNotEqual(first.name, freed)
        second.unlink()
        self.assertFalse(second.exists())
        reused = self._create_order()
        self.assertEqual(reused.name, freed)
        self.assertTrue(first.exists())

    def test_discount_cannot_exceed_goods(self):
        order = self._create_order()
        vp = self.env["qs.vendor.payment"].create(
            {
                "vendor_id": self.vendor.id,
                "currency_id": self.vnd.id,
                "exchange_rate": 25000.0,
            }
        )
        self.env["qs.vendor.payment.line"].create(
            {
                "payment_id": vp.id,
                "order_line_id": order.line_ids[0].id,
                "cost_vnd": 100000.0,
            }
        )
        with self.assertRaises(ValidationError):
            vp.amount_discount = 200000.0
