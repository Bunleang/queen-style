from urllib.parse import quote

from odoo import _, api, fields, models
from odoo.exceptions import UserError

STATE_SEQUENCE = [
    "draft",
    "ordered",
    "vendor_ordered",
    "shipping",
    "arrived",
    "ready",
    "delivering",
    "delivered",
    "done",
]
BACKWARD_ONLY_GROUP = "queen_style.group_qs_manager"
FINAL_STATES = ("cancelled", "refunded", "returned")


class QsPreorder(models.Model):
    """Customer pre-order (Section 4, 5.1, 6.1)."""

    _name = "qs.preorder"
    _description = "Queen Style Pre-Order"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "order_date desc, id desc"

    name = fields.Char(default="New", readonly=True, copy=False)
    state = fields.Selection(
        [
            ("draft", "Draft"),
            ("ordered", "Ordered"),
            ("vendor_ordered", "Vendor Ordered"),
            ("shipping", "Shipping"),
            ("arrived", "Arrived"),
            ("ready", "Ready"),
            ("delivering", "Delivering"),
            ("delivered", "Delivered"),
            ("done", "Done"),
            ("cancelled", "Cancelled"),
            ("refunded", "Refunded"),
            ("returned", "Returned"),
        ],
        default="draft",
        required=True,
        tracking=True,
        copy=False,
    )

    order_date = fields.Datetime(
        string="Order Date & Time",
        default=fields.Datetime.now,
        required=True,
        help="Stored in UTC; shown in Cambodia time (Asia/Phnom_Penh) with AM/PM.",
    )
    order_date_only = fields.Date(
        string="Order Date (Day)", compute="_compute_order_date_only", store=True
    )
    partner_id = fields.Many2one("res.partner", string="Customer", required=True, tracking=True)
    phone = fields.Char(related="partner_id.phone", store=True, readonly=False)
    address = fields.Text()
    delivery_zone = fields.Selection(
        [
            ("pp", "Phnom Penh"),
            ("province", "Province (outside PP)"),
            ("pending", "Not yet (need info)"),
        ],
        string="Delivery area",
        default="pending",
        tracking=True,
        help="Phnom Penh → Delivery Guide. Province → J&T / VET / Capitol.",
    )
    order_source = fields.Selection(
        [
            ("facebook", "Facebook"),
            ("telegram", "Telegram"),
            ("instagram", "Instagram"),
            ("other", "Other"),
        ],
        string="Order From",
        tracking=True,
        help="Where this order came from (Facebook, Telegram, Instagram, …).",
    )
    brand_ids = fields.Many2many(
        "qs.vendor",
        string="Brands",
        compute="_compute_brand_ids",
        store=True,
        help="Filled automatically from order lines — not edited on the form.",
    )
    is_urgent = fields.Boolean(string="Urgent", tracking=True)
    language = fields.Selection(
        [("en", "English"), ("km", "Khmer")], default="en", string="Message Language"
    )

    preorder_days = fields.Integer(
        default=lambda self: int(
            self.env["ir.config_parameter"].sudo().get_param(
                "queen_style.default_preorder_days", default=15
            )
        ),
    )
    expected_date = fields.Date(compute="_compute_expected_date", store=True, readonly=False)
    arrived_date = fields.Date()
    arrived_datetime = fields.Datetime(
        string="Arrived at",
        copy=False,
        help="Exact time the order moved to Arrived.",
    )
    delivered_date = fields.Date()
    delivered_datetime = fields.Datetime(
        string="Delivered at",
        copy=False,
        help="Exact time the order was marked delivered.",
    )

    line_ids = fields.One2many("qs.preorder.line", "order_id", string="Order Lines")
    delivery_type = fields.Selection(
        [
            ("free", "Free"),
            ("paid", "Paid (fee)"),
        ],
        string="Delivery",
        default="free",
        required=True,
        help="Free = no delivery charge. Paid = enter fee amount below.",
    )
    delivery_fee = fields.Float(string="Fee amount (USD)")

    # Deposit entered directly on the order (Amount $ and/or %). Auto-syncs a
    # customer payment so Amount Due deducts immediately — no separate
    # "Register Payment" step needed for the deposit.
    deposit_percent = fields.Float(string="Deposit %", digits=(16, 2))
    deposit_amount = fields.Float(string="Deposit Amount (USD)", digits=(16, 2))

    subtotal = fields.Float(compute="_compute_amounts", store=True)
    total = fields.Float(compute="_compute_amounts", store=True)
    deposit_total = fields.Float(compute="_compute_amounts", store=True)
    paid_total = fields.Float(compute="_compute_amounts", store=True)
    amount_due = fields.Float(compute="_compute_amounts", store=True)
    is_overpaid = fields.Boolean(compute="_compute_amounts", store=True)

    payment_state = fields.Selection(
        [
            ("unpaid", "Unpaid"),
            ("deposit_paid", "Deposit Paid"),
            ("fully_paid", "Fully Paid"),
        ],
        compute="_compute_amounts",
        store=True,
    )
    vendor_state = fields.Selection(
        [
            ("not_ordered", "Not Ordered"),
            ("ordered", "Ordered"),
            ("paid_to_vendor", "Paid to Vendor"),
        ],
        compute="_compute_vendor_state",
        store=True,
    )

    vendor_cost_usd = fields.Float(
        string="Vendor Cost (USD)",
        compute="_compute_profit",
        store=True,
        groups="queen_style.group_qs_manager",
        help="Vendor goods + transfer fee share.",
    )
    vendor_goods_usd = fields.Float(
        string="Vendor Goods (USD)",
        compute="_compute_profit",
        store=True,
        groups="queen_style.group_qs_manager",
    )
    transfer_fee_usd = fields.Float(
        string="Transfer Fee (USD)",
        compute="_compute_profit",
        store=True,
        groups="queen_style.group_qs_manager",
        help="Share of bank/transfer fee from vendor payment(s).",
    )
    khai_nam_usd = fields.Float(
        string="Khai Nam (USD)",
        compute="_compute_profit",
        store=True,
        groups="queen_style.group_qs_manager",
        help="Share of Khai Nam shipping fee (divided by dresses in the batch).",
    )
    delivery_cost_usd = fields.Float(
        string="Delivery Cost (USD)",
        compute="_compute_profit",
        store=True,
        groups="queen_style.group_qs_manager",
        help="Delivery fee paid out (same as charged delivery when Paid).",
    )
    other_expense_usd = fields.Float(
        string="Other Expenses (USD)",
        compute="_compute_profit",
        store=True,
        groups="queen_style.group_qs_manager",
    )
    expense_usd = fields.Float(
        string="Expenses (USD)",
        compute="_compute_profit",
        store=True,
        groups="queen_style.group_qs_manager",
        help="Khai Nam + other linked expenses (allocated).",
    )
    profit_usd = fields.Float(
        string="Profit (USD)",
        compute="_compute_profit",
        store=True,
        groups="queen_style.group_qs_manager",
        help="Sell − vendor goods − transfer fee − Khai Nam − delivery − other.",
    )
    margin_pct = fields.Float(
        string="Margin %",
        compute="_compute_profit",
        store=True,
        groups="queen_style.group_qs_manager",
    )

    payment_ids = fields.One2many("qs.customer.payment", "order_id", string="Payments")
    expense_ids = fields.Many2many("qs.expense", string="Linked Expenses")
    return_case_ids = fields.One2many(
        "qs.return.case", "order_id", string="Return / change-size cases"
    )
    last_return_datetime = fields.Datetime(
        string="Last return / refund at",
        compute="_compute_last_return",
        store=True,
    )
    last_return_type = fields.Selection(
        [
            ("change_size", "Change size"),
            ("refund", "Refund money"),
            ("return_credit", "Keep credit · warehouse"),
        ],
        string="Last return type",
        compute="_compute_last_return",
        store=True,
    )
    last_return_summary = fields.Char(
        string="Last return summary",
        compute="_compute_last_return",
        store=True,
    )

    days_since_order = fields.Integer(compute="_compute_days", string="Days Since Order")
    days_to_arrival = fields.Integer(compute="_compute_days", string="Days to Arrival")
    is_overdue = fields.Boolean(
        compute="_compute_days", search="_search_is_overdue", string="Overdue"
    )

    tracking_no = fields.Char(string="Vietnam Tracking No.")
    delivery_man_id = fields.Many2one("res.users", string="Delivery Man")
    delivery_staff_pay = fields.Float(
        string="Delivery staff pay (USD)",
        digits=(16, 2),
        copy=False,
        help="What the guide earns for this delivery. Default 2$; can set 3$ or 4$ per trip.",
    )
    delivery_reference = fields.Char(
        string="Delivery / Shipping Reference",
        help="Courier tracking number or delivery slip reference.",
    )
    delivery_proof_image = fields.Image(
        string="Counter / delivery proof photo",
        copy=False,
        help="Photo of courier receipt when dropping package at the counter.",
    )
    shipping_method = fields.Selection(
        [
            ("guide", "Delivery Guide (local)"),
            ("jt", "J&T Express"),
            ("vet", "VET Express"),
            ("capitol", "Capitol"),
            ("other", "Other courier"),
        ],
        string="Ship / deliver via",
        copy=False,
        help="How this arrived order leaves the shop.",
    )
    ship_remark = fields.Char(
        string="Shipping remark",
        copy=False,
        help="Staff note while preparing province shipping (unpaid / waiting).",
    )
    note = fields.Text()
    log_ids = fields.One2many("qs.preorder.status.log", "order_id", string="Status Log")
    salesperson_id = fields.Many2one(
        "res.users", string="Salesperson", default=lambda self: self.env.user
    )
    company_id = fields.Many2one(
        "res.company", default=lambda self: self.env.company, required=True
    )

    # ------------------------------------------------------------------
    # Compute methods
    # ------------------------------------------------------------------
    @api.depends("line_ids.brand_id")
    def _compute_brand_ids(self):
        for order in self:
            order.brand_ids = order.line_ids.mapped("brand_id")

    @api.depends(
        "return_case_ids.date",
        "return_case_ids.case_type",
        "return_case_ids.state",
        "return_case_ids.summary",
    )
    def _compute_last_return(self):
        for order in self:
            cases = order.return_case_ids.filtered(lambda c: c.state == "done").sorted(
                key=lambda c: c.date or fields.Datetime.from_string("1970-01-01 00:00:00"),
                reverse=True,
            )
            if cases:
                top = cases[0]
                order.last_return_datetime = top.date
                order.last_return_type = top.case_type
                order.last_return_summary = top.summary or top.get_case_type_label()
            else:
                order.last_return_datetime = False
                order.last_return_type = False
                order.last_return_summary = False

    @api.model
    def _qs_cambodia_dt(self, value):
        """Convert a UTC Datetime to Asia/Phnom_Penh (aware)."""
        if not value:
            return False
        import pytz

        dt = fields.Datetime.to_datetime(value)
        if getattr(dt, "tzinfo", None) is None:
            dt = pytz.UTC.localize(dt)
        return dt.astimezone(pytz.timezone("Asia/Phnom_Penh"))

    @api.model
    def _qs_format_datetime_ampm(self, value):
        """Cambodia local date + 12-hour time, e.g. 19/11/2026 08:35 PM."""
        local = self._qs_cambodia_dt(value)
        if not local:
            return ""
        return local.strftime("%d/%m/%Y %I:%M %p")

    @api.depends("order_date")
    def _compute_order_date_only(self):
        """Calendar day in Cambodia (Asia/Phnom_Penh) for day filters/reports."""
        for order in self:
            local = order._qs_cambodia_dt(order.order_date) if order.order_date else False
            order.order_date_only = local.date() if local else False

    @api.depends("order_date_only", "preorder_days")
    def _compute_expected_date(self):
        for order in self:
            base_date = order.order_date_only
            if base_date and order.preorder_days is not None and not order._origin.expected_date:
                order.expected_date = fields.Date.add(base_date, days=order.preorder_days)
            elif not order.expected_date and base_date:
                order.expected_date = fields.Date.add(base_date, days=order.preorder_days or 0)

    @api.onchange("deposit_percent")
    def _onchange_deposit_percent(self):
        """Typing a % fills the $ amount; Amount Due updates via depends."""
        for order in self:
            order.deposit_amount = round((order.total or 0.0) * (order.deposit_percent or 0.0) / 100.0, 2)

    @api.onchange("deposit_amount")
    def _onchange_deposit_amount(self):
        """Typing a $ amount fills the %; Amount Due updates via depends."""
        for order in self:
            if order.total:
                order.deposit_percent = round((order.deposit_amount or 0.0) / order.total * 100.0, 2)
            else:
                order.deposit_percent = 0.0

    @api.onchange("delivery_type")
    def _onchange_delivery_type(self):
        """Keep fee field in place; zero it when Free so layout stays stable."""
        for order in self:
            if order.delivery_type == "free":
                order.delivery_fee = 0.0

    @api.onchange("line_ids", "delivery_type", "delivery_fee")
    def _onchange_lines_recalc_deposit(self):
        """When lines/total change, keep deposit $ in sync with the stored %."""
        for order in self:
            if order.deposit_percent:
                order.deposit_amount = round(
                    (order.total or 0.0) * order.deposit_percent / 100.0, 2
                )

    @api.depends(
        "line_ids.subtotal",
        "delivery_type",
        "delivery_fee",
        "deposit_amount",
        "payment_ids.amount_usd",
        "payment_ids.payment_type",
    )
    def _compute_amounts(self):
        """Deposit Amount / % on the form is the source of truth for the
        deposit, so Amount Due updates immediately — including during
        onchange, before Save."""
        for order in self:
            subtotal = sum(order.line_ids.mapped("subtotal"))
            delivery_fee = 0.0 if order.delivery_type == "free" else order.delivery_fee
            total = subtotal + delivery_fee

            # Prefer the form deposit field; fall back to payment lines for
            # older records that only have Payments-tab deposits.
            deposit_total = round(order.deposit_amount or 0.0, 2)
            if not deposit_total:
                deposit_total = sum(
                    order.payment_ids.filtered(lambda p: p.payment_type == "deposit").mapped(
                        "amount_usd"
                    )
                )

            balance_total = sum(
                order.payment_ids.filtered(lambda p: p.payment_type == "balance").mapped("amount_usd")
            )
            refund_total = sum(
                order.payment_ids.filtered(lambda p: p.payment_type == "refund").mapped("amount_usd")
            )
            # Do not add deposit payment lines on top of deposit_amount (the
            # auto-synced payment is only a mirror of deposit_amount).
            paid_total = deposit_total + balance_total - refund_total
            amount_due = total - paid_total

            order.subtotal = subtotal
            order.delivery_fee = delivery_fee if order.delivery_type == "paid" else order.delivery_fee
            order.total = total
            order.deposit_total = deposit_total
            order.paid_total = paid_total
            order.is_overpaid = amount_due < 0
            order.amount_due = max(amount_due, 0.0)

            if paid_total <= 0:
                order.payment_state = "unpaid"
            elif amount_due > 0.001:
                order.payment_state = "deposit_paid"
            else:
                order.payment_state = "fully_paid"

    @api.depends("line_ids.brand_id", "line_ids.vendor_paid")
    def _compute_vendor_state(self):
        """Brand and vendor are the same record in Queen Style, so the vendor
        is already known as soon as a line is added; the remaining signal is
        whether that vendor has been paid."""
        for order in self:
            lines = order.line_ids
            if not lines:
                order.vendor_state = "not_ordered"
            elif all(line.vendor_paid for line in lines):
                order.vendor_state = "paid_to_vendor"
            else:
                order.vendor_state = "ordered"

    def _allocated_khai_nam_usd(self):
        """Khai Nam cost on this order: confirmed receives + shipping expenses."""
        self.ensure_one()
        kn_lines = self.line_ids.mapped("khai_nam_line_ids").filtered(
            lambda l: l.receive_id.state == "confirmed"
        )
        total = 0.0
        receive_expense_ids = set()
        for receive in kn_lines.mapped("receive_id"):
            fee = receive.amount_usd or 0.0
            batch_qty = sum(receive.line_ids.mapped("qty")) or 1
            my_qty = sum(
                receive.line_ids.filtered(lambda l: l.order_id == self).mapped("qty")
            )
            if my_qty:
                total += round(fee * my_qty / batch_qty, 2)
            if receive.expense_id:
                receive_expense_ids.add(receive.expense_id.id)
        # Shipping / transfer-back (Khai Nam) when receive fee missing / not used
        khai_cats = self._khai_nam_expense_categories()
        for exp in self.expense_ids:
            if exp.category_id not in khai_cats:
                continue
            if exp.id in receive_expense_ids:
                continue
            total += exp.get_allocated_amount_for_order(self)
        return round(total, 2)

    def _khai_nam_expense_categories(self):
        """Categories that count as Khai Nam in P&L (forward + transfer back)."""
        cats = self.env["qs.expense.category"]
        for xmlid in (
            "queen_style.expense_cat_shipping",
            "queen_style.expense_cat_return_vn",
        ):
            cat = self.env.ref(xmlid, raise_if_not_found=False)
            if cat:
                cats |= cat
        return cats

    def _allocated_other_expense_usd(self, khai_nam_expense_ids=None):
        """Equal-split linked expenses, skipping Khai Nam / shipping (counted above)."""
        self.ensure_one()
        skip = set(khai_nam_expense_ids or [])
        khai_cats = self._khai_nam_expense_categories()
        total = 0.0
        for exp in self.expense_ids:
            if exp.id in skip:
                continue
            # Shipping / transfer-back = Khai Nam bucket
            if exp.category_id in khai_cats:
                continue
            total += exp.get_allocated_amount_for_order(self)
        return round(total, 2)

    @api.depends(
        "subtotal",
        "delivery_type",
        "delivery_fee",
        "line_ids.vendor_cost_usd",
        "line_ids.vendor_goods_usd",
        "line_ids.transfer_fee_usd",
        "line_ids.khai_nam_line_ids.receive_id.state",
        "line_ids.khai_nam_line_ids.receive_id.amount_usd",
        "line_ids.khai_nam_line_ids.qty",
        "expense_ids.amount_usd",
        "expense_ids.order_ids",
        "expense_ids.order_line_ids",
        "expense_ids.category_id",
    )
    def _compute_profit(self):
        for order in self:
            goods = sum(order.line_ids.mapped("vendor_goods_usd"))
            fee = sum(order.line_ids.mapped("transfer_fee_usd"))
            # Fallback if old lines only have combined cost
            vendor_total = sum(order.line_ids.mapped("vendor_cost_usd"))
            if not goods and not fee and vendor_total:
                goods = vendor_total
            khai = order._allocated_khai_nam_usd()
            kn_expense_ids = (
                order.line_ids.mapped("khai_nam_line_ids")
                .filtered(lambda l: l.receive_id.state == "confirmed")
                .mapped("receive_id.expense_id")
                .ids
            )
            other = order._allocated_other_expense_usd(kn_expense_ids)
            delivery = (
                order.delivery_fee or 0.0 if order.delivery_type == "paid" else 0.0
            )
            expense_total = round(khai + other, 2)
            # Profit on dress sell only; delivery charged is also deducted as cost
            sell = order.subtotal or 0.0
            profit = round(sell - goods - fee - khai - delivery - other, 2)
            order.vendor_goods_usd = goods
            order.transfer_fee_usd = fee
            order.vendor_cost_usd = round(goods + fee, 2) or vendor_total
            order.khai_nam_usd = khai
            order.delivery_cost_usd = delivery
            order.other_expense_usd = other
            order.expense_usd = expense_total
            order.profit_usd = profit
            order.margin_pct = (profit / sell * 100.0) if sell else 0.0

    @api.depends("order_date_only", "expected_date")
    def _compute_days(self):
        today = fields.Date.context_today(self)
        overdue_states = ("ordered", "vendor_ordered", "shipping")
        for order in self:
            order.days_since_order = (
                (today - order.order_date_only).days if order.order_date_only else 0
            )
            order.days_to_arrival = (
                (order.expected_date - today).days if order.expected_date else 0
            )
            order.is_overdue = bool(
                order.expected_date
                and order.expected_date < today
                and order.state in overdue_states
            )

    def _search_is_overdue(self, operator, value):
        today = fields.Date.context_today(self)
        overdue_states = ("ordered", "vendor_ordered", "shipping")
        domain = [("expected_date", "<", today), ("state", "in", overdue_states)]
        if (operator == "=" and value) or (operator == "!=" and not value):
            return domain
        return ["!"] + domain

    # ------------------------------------------------------------------
    # CRUD
    # ------------------------------------------------------------------
    AUTO_DEPOSIT_NOTE = "[auto-deposit]"

    @api.model
    def _allocate_order_name(self, reserved=None):
        """Next QS- number is the smallest free one.

        Deleting an order puts that number back in the range, so the
        sequence does not keep climbing and leave gaps.
        """
        reserved = set(reserved or ())
        self.env.cr.execute(
            "SELECT id FROM ir_sequence WHERE code = %s ORDER BY id FOR UPDATE",
            ("qs.preorder",),
        )
        self.env.cr.execute("SELECT name FROM qs_preorder WHERE name LIKE 'QS-%'")
        used = set(reserved)
        for (name,) in self.env.cr.fetchall():
            suffix = (name or "")[3:]
            if suffix.isdigit():
                used.add(int(suffix))
        number = 1
        while number in used:
            number += 1
        return "QS-%05d" % number

    @api.model_create_multi
    def create(self, vals_list):
        reserved = set()
        for vals in vals_list:
            if vals.get("name", "New") in (False, "New"):
                name = self._allocate_order_name(reserved)
                reserved.add(int(name[3:]))
                vals["name"] = name
        orders = super().create(vals_list)
        # Total is only known after lines exist — derive $ from % then sync payment.
        for order in orders:
            if order.deposit_percent and order.total:
                amount = round(order.total * order.deposit_percent / 100.0, 2)
                if abs(amount - (order.deposit_amount or 0.0)) > 0.001:
                    order.with_context(skip_deposit_sync=True).write({"deposit_amount": amount})
            elif order.deposit_amount and order.total and not order.deposit_percent:
                pct = round(order.deposit_amount / order.total * 100.0, 2)
                order.with_context(skip_deposit_sync=True).write({"deposit_percent": pct})
        orders._sync_deposit_payment()
        return orders

    def unlink(self):
        """Delete the order and return its QS- number to the free range."""
        return super().unlink()

    def write(self, vals):
        if "partner_id" in vals:
            self._warn_duplicate_customer(vals["partner_id"])
        if self.env.context.get("skip_deposit_sync"):
            return super().write(vals)

        # Keep $ and % in sync before writing when only one was changed.
        vals = dict(vals)
        self._prepare_deposit_vals(vals, orders=self)

        result = super().write(vals)

        touch_deposit = any(
            key in vals
            for key in ("deposit_amount", "deposit_percent", "line_ids", "delivery_type", "delivery_fee")
        )
        if touch_deposit:
            # After lines change total, refresh $ from % then sync the payment.
            if "line_ids" in vals or "delivery_type" in vals or "delivery_fee" in vals:
                for order in self:
                    if order.deposit_percent:
                        new_amount = round((order.total or 0.0) * order.deposit_percent / 100.0, 2)
                        if abs(new_amount - (order.deposit_amount or 0.0)) > 0.001:
                            order.with_context(skip_deposit_sync=True).write(
                                {"deposit_amount": new_amount}
                            )
            self._sync_deposit_payment()
        return result

    @api.model
    def _prepare_deposit_vals(self, vals, orders=None):
        """If only % or only $ is provided, fill the other from total."""
        has_pct = "deposit_percent" in vals
        has_amt = "deposit_amount" in vals
        if has_pct and not has_amt:
            total = 0.0
            if orders:
                total = orders[:1].total
            vals["deposit_amount"] = round(
                (total or 0.0) * (vals.get("deposit_percent") or 0.0) / 100.0, 2
            )
        elif has_amt and not has_pct:
            total = 0.0
            if orders:
                total = orders[:1].total
            vals["deposit_percent"] = (
                round((vals.get("deposit_amount") or 0.0) / total * 100.0, 2) if total else 0.0
            )

    def _sync_deposit_payment(self):
        """Create/update/remove the auto deposit payment so Amount Due
        deducts the deposit entered on the form."""
        Payment = self.env["qs.customer.payment"]
        usd = self.env.ref("base.USD", raise_if_not_found=False)
        for order in self:
            amount = round(order.deposit_amount or 0.0, 2)
            auto = order.payment_ids.filtered(
                lambda p: p.payment_type == "deposit" and p.note == self.AUTO_DEPOSIT_NOTE
            )
            if amount <= 0:
                auto.unlink()
                continue
            vals = {
                "order_id": order.id,
                "payment_type": "deposit",
                "amount": amount,
                "note": self.AUTO_DEPOSIT_NOTE,
                "method": "cash",
            }
            if usd:
                vals["currency_id"] = usd.id
                vals["exchange_rate"] = 1.0
            if auto:
                auto[:1].write({"amount": amount, "currency_id": usd.id if usd else auto.currency_id.id})
                auto[1:].unlink()
            else:
                Payment.create(vals)

    def _warn_duplicate_customer(self, partner_id):
        """Rule 2 (Section 9): warn (log) on duplicate customer phone."""
        partner = self.env["res.partner"].browse(partner_id)
        if partner and partner.phone:
            dup = self.env["res.partner"].search_count(
                [("phone", "=", partner.phone), ("id", "!=", partner.id)]
            )
            if dup:
                self.message_post(
                    body=_("Warning: another customer already uses phone %s.") % partner.phone
                )

    # ------------------------------------------------------------------
    # Status workflow (Section 4)
    # ------------------------------------------------------------------
    def _change_state(self, new_state):
        for order in self:
            old_state = order.state
            if old_state == new_state:
                continue
            is_backwards = (
                new_state in STATE_SEQUENCE
                and old_state in STATE_SEQUENCE
                and STATE_SEQUENCE.index(new_state) < STATE_SEQUENCE.index(old_state)
            )
            is_final_transition = new_state in FINAL_STATES
            allow_backward = order.env.context.get("qs_allow_backward") or order.env.su
            if (
                (is_backwards or is_final_transition)
                and not allow_backward
                and not order.env.user.has_group(BACKWARD_ONLY_GROUP)
            ):
                raise UserError(
                    _("Only a Manager or Owner can move an order backwards, cancel or refund it.")
                )
            order.write({"state": new_state})
            self.env["qs.preorder.status.log"].create(
                {
                    "order_id": order.id,
                    "from_state": old_state,
                    "to_state": new_state,
                    "user_id": order.env.user.id,
                }
            )
            order.message_post(body=_("Status changed: %s → %s") % (old_state, new_state))
            if new_state == "arrived":
                order.arrived_date = fields.Date.context_today(order)
                if not order.arrived_datetime:
                    order.arrived_datetime = fields.Datetime.now()
            if new_state == "delivered":
                order.delivered_date = fields.Date.context_today(order)
                if not order.delivered_datetime:
                    order.delivered_datetime = fields.Datetime.now()
                if order.amount_due <= 0:
                    order.write({"state": "done"})
            # Professional Telegram alerts (config toggles in Configuration → Telegram)
            if not order.env.context.get("qs_skip_telegram"):
                order.env["queen_style.telegram_service"].notify_state(order, new_state)

    def action_order(self):
        for order in self:
            if not order.partner_id or not order.phone:
                raise UserError(_("Customer and phone are required to confirm the order."))
            if not order.line_ids:
                raise UserError(_("At least one order line is required."))
            if any(line.qty <= 0 or line.manual_price <= 0 for line in order.line_ids):
                raise UserError(_("Every line must have qty > 0 and price > 0."))
        self._change_state("ordered")

    def action_vendor_ordered(self):
        self._change_state("vendor_ordered")

    def action_reset_to_ordered(self):
        """Undo Vendor Ordered → back to Ordered (e.g. wrong payment confirm)."""
        self.with_context(qs_skip_telegram=True)._change_state("ordered")

    def action_shipping(self):
        """Legacy — prefer Khai Nam Receive → Arrived."""
        self._change_state("shipping")

    def action_arrived(self):
        """Usually set by Khai Nam Receive confirm; kept for managers."""
        self._change_state("arrived")

    def action_ready(self):
        """Legacy — Arrived is enough to push to delivery."""
        self._change_state("ready")

    def action_push_to_delivery(self):
        """Arrived → Delivering (ដឹកអោយភ្ញៀវ / Delivery Guide)."""
        for order in self:
            if order.state not in ("arrived", "ready"):
                raise UserError(
                    _("Only Arrived orders can be pushed to the Delivery Guide.")
                )
            zone = order.get_kiosk_delivery_zone()
            if zone == "province":
                raise UserError(
                    _(
                        "%s is Province — pick J&T / VET / Capitol on Arrived desk "
                        "(ដាក់ផ្ញើរខេត្ត), do not push as Delivery Guide."
                    )
                    % order.name
                )
            if not order.delivery_man_id:
                order.delivery_man_id = order.env.user
            if not order.shipping_method:
                order.shipping_method = "guide"
        self._change_state("delivering")

    def action_dispatch(self, method="guide", tracking=""):
        """Arrived → Delivering via Delivery Guide (PP) or courier (province)."""
        labels = dict(self._fields["shipping_method"].selection)
        tracking = (tracking or "").strip()
        for order in self:
            if order.state not in ("arrived", "ready"):
                raise UserError(
                    _("Only Arrived orders can be marked for delivery / shipping.\n%s")
                    % order.name
                )
            zone = order.get_kiosk_delivery_zone()
            if zone == "pending":
                raise UserError(
                    _(
                        "%s — need phone + address, and tick Phnom Penh or Province first."
                    )
                    % order.name
                )
            # Province: Arrived dresses must be paid (Not yet can stay unpaid)
            if zone == "province" and not order.get_kiosk_is_arrived_paid():
                raise UserError(
                    _(
                        "%s — collect payment for Arrived dresses first, "
                        "then ship with J&T / VET / Capitol. "
                        "(Not yet vendor can stay unpaid.)"
                    )
                    % order.name
                )
            allowed = {m[0] for m in order.get_kiosk_dispatch_methods()}
            if method not in allowed:
                if zone == "pp":
                    method = "guide"
                else:
                    raise UserError(
                        _("Province orders use J&T / VET / Capitol (not Delivery Guide).")
                    )
            vals = {
                "shipping_method": method,
                "delivery_man_id": order.delivery_man_id.id or order.env.user.id,
            }
            if tracking:
                vals["delivery_reference"] = tracking
            order.write(vals)
            order.message_post(
                body=_("Dispatch: %s · %s%s")
                % (
                    order.get_kiosk_zone_label(),
                    labels.get(method, method),
                    (" · %s" % tracking) if tracking else "",
                )
            )
        self._change_state("delivering")
        return True

    def get_kiosk_facebook_url(self):
        """Open Facebook search for this customer (staff contacts unpaid balance)."""
        self.ensure_one()
        name = (self.partner_id.name or "").strip()
        if not name:
            return "https://www.facebook.com/"
        return "https://www.facebook.com/search/top/?q=%s" % quote(name)

    def get_kiosk_delivery_zone(self):
        """Effective zone for copy + dispatch (missing phone/address → pending)."""
        self.ensure_one()
        phone = (self.phone or "").strip()
        address = (self.address or "").strip()
        if not phone or not address:
            return "pending"
        return self.delivery_zone or "pending"

    def get_kiosk_zone_label(self):
        self.ensure_one()
        zone = self.get_kiosk_delivery_zone()
        return {
            "pp": "Phnom Penh",
            "province": "Province",
            "pending": "Need location / phone",
        }.get(zone, zone)

    def get_kiosk_zone_short(self):
        """Short zone for list cards (PP / Province / Not yet)."""
        self.ensure_one()
        zone = self.get_kiosk_delivery_zone()
        return {
            "pp": "PP",
            "province": "Province",
            "pending": "Not yet",
        }.get(zone, zone)

    def get_kiosk_arrived_message(self):
        """Khmer arrival copy — PP / Province / missing info."""
        self.ensure_one()
        zone = self.get_kiosk_delivery_zone()
        if zone == "pp":
            return "សួស្តីបងរ៉ូបបងមកដល់ហើយខ្ញុំនិងរៀបដឹកជូនបង"
        if zone == "province":
            return "សួរស្រីបង! រ៉ូបមកដល់ហើយបង បងទូទាត់ហើយអូនដាក់ផ្ញើរជូន🙏"
        return "សួស្តីបងរ៉ូបបងមកដល់ហើយ សុំទីតាំង និងលេខបងមួយ"

    def get_kiosk_unpaid_nudge(self):
        """Arrival message (+ due note when balance remains)."""
        self.ensure_one()
        text = self.get_kiosk_arrived_message()
        due = round(self.amount_due or 0.0, 2)
        if due > 0.001 and self.get_kiosk_delivery_zone() != "pending":
            text = "%s\n(នៅខ្វះ %.2f$)" % (text, due)
        return text

    def get_kiosk_dispatch_methods(self):
        """PP → Delivery Guide only. Province → couriers. Pending → none."""
        self.ensure_one()
        zone = self.get_kiosk_delivery_zone()
        if zone == "pp":
            return [("guide", "Delivery Guide")]
        if zone == "province":
            return [
                ("jt", "J&T"),
                ("vet", "VET"),
                ("capitol", "Capitol"),
                ("other", "Other"),
            ]
        return []

    def get_kiosk_courier_short(self):
        """Short courier label for pills (J&T / VET / …)."""
        self.ensure_one()
        return {
            "guide": "ដឹក",
            "jt": "J&T",
            "vet": "VET",
            "capitol": "Capitol",
            "other": "Other",
        }.get(self.shipping_method or "", "")

    def is_counter_shipment(self):
        """Province package dropped at J&T / VET / Capitol counter."""
        self.ensure_one()
        return (self.shipping_method or "") in ("jt", "vet", "capitol", "other")

    def action_save_courier(self, method="", tracking=None):
        """Save province courier + tracking without shipping yet."""
        self.ensure_one()
        allowed = {m[0] for m in self.get_kiosk_dispatch_methods()}
        vals = {}
        method = (method or "").strip()
        if method:
            if method not in allowed:
                raise UserError(_("Pick J&T, VET, Capitol, or Other for Province."))
            vals["shipping_method"] = method
        if tracking is not None:
            vals["delivery_reference"] = (tracking or "").strip()
        if vals:
            self.write(vals)
        return True

    def get_kiosk_is_paid(self):
        """True when nothing left to collect from customer."""
        self.ensure_one()
        return (self.amount_due or 0.0) <= 0.001

    def _kiosk_deposit_pct(self):
        """Deposit % for smart split (order % or deposit÷total)."""
        self.ensure_one()
        if (self.deposit_percent or 0.0) > 0.001:
            return max(0.0, min(1.0, (self.deposit_percent or 0.0) / 100.0))
        total = round(self.total or 0.0, 2)
        deposit = round(self.deposit_total or 0.0, 2)
        if total > 0.001 and deposit > 0.001:
            return max(0.0, min(1.0, deposit / total))
        return 0.3

    def get_kiosk_line_balances(self):
        """Remaining due per dress (smart deposit split).

        When some dresses Arrived and some Not yet:
        1) Keep deposit_% on **Not yet** first (security while waiting).
        2) Rest of deposit credits **Arrived**.
        3) Collect remaining on Arrived to ship (editable).
        4) Balance payments still fill Arrived first, then Not yet.

        Example (30% deposit): Mooris 230 Not yet + BYDI 180 Arrived, deposit 123
        → hold 69 on Mooris (30%), credit 54 on BYDI → collect **126$** for BYDI.
        """
        self.ensure_one()
        total = round(self.total or 0.0, 2)
        deposit = round(self.deposit_total or 0.0, 2)
        paid = round(self.paid_total or 0.0, 2)
        balance_pool = max(0.0, round(paid - deposit, 2))
        pct = self._kiosk_deposit_pct()
        size_labels = dict(self.env["qs.preorder.line"]._fields["size"].selection)
        rows = []
        for line in self.line_ids:
            sub = round(line.subtotal or 0.0, 2)
            prog = line.get_kiosk_progress() or {}
            brand = line.brand_id.name if line.brand_id else (line.note or "Item")
            size_lab = size_labels.get(line.size, line.size or "")
            label = brand
            if size_lab and line.size != "free":
                label = "%s · %s" % (brand, size_lab)
            rows.append(
                {
                    "id": line.id,
                    "label": label,
                    "subtotal": sub,
                    "dep_share": 0.0,
                    "paid_share": 0.0,
                    "due": sub,
                    "progress_key": prog.get("key") or "not_yet_vendor",
                    "progress_label": prog.get("label")
                    or "មិនទាន់កម្មង់ · Not yet ordered",
                    "is_arrived": prog.get("key") == "arrived",
                }
            )
        if not rows:
            return rows

        arrived = [r for r in rows if r["is_arrived"]]
        not_yet = [r for r in rows if not r["is_arrived"]]
        pool = deposit

        def _apply(targets, amount, cap_pct=None):
            """Apply up to amount onto targets (by id). Optional per-line % cap."""
            nonlocal pool
            if amount <= 0.001 or not targets:
                return 0.0
            left = round(amount, 2)
            used = 0.0
            for row in sorted(targets, key=lambda r: r["id"]):
                if left <= 0.001:
                    break
                cap = row["subtotal"]
                if cap_pct is not None:
                    cap = min(cap, round(row["subtotal"] * cap_pct, 2))
                room = max(0.0, round(cap - row["dep_share"], 2))
                if room <= 0.001:
                    continue
                take = min(room, left, pool)
                take = round(take, 2)
                if take <= 0.001:
                    continue
                row["dep_share"] = round(row["dep_share"] + take, 2)
                row["paid_share"] = round(row["paid_share"] + take, 2)
                row["due"] = max(0.0, round(row["subtotal"] - row["paid_share"], 2))
                left = round(left - take, 2)
                pool = round(pool - take, 2)
                used = round(used + take, 2)
            return used

        if arrived and not_yet and deposit > 0.001:
            # 1) Hold deposit_% on Not yet (security)
            hold_need = round(sum(r["subtotal"] for r in not_yet) * pct, 2)
            _apply(not_yet, min(pool, hold_need), cap_pct=pct)
            # 2) Rest of deposit → Arrived
            if pool > 0.001:
                _apply(arrived, pool)
            # 3) Any leftover → Not yet beyond the hold
            if pool > 0.001:
                _apply(not_yet, pool)
        elif deposit > 0.001:
            # All same status → pro-rata deposit
            alloc = 0.0
            n = len(rows)
            for i, row in enumerate(rows):
                if i < n - 1 and total > 0.001:
                    share = round(deposit * (row["subtotal"] / total), 2)
                    alloc = round(alloc + share, 2)
                else:
                    share = round(deposit - alloc, 2)
                share = min(share, row["subtotal"])
                row["dep_share"] = share
                row["paid_share"] = share
                row["due"] = max(0.0, round(row["subtotal"] - share, 2))
            pool = 0.0

        # Balance payments → Arrived first, then Not yet
        bal = balance_pool
        for row in sorted(rows, key=lambda r: (0 if r["is_arrived"] else 1, r["id"])):
            if bal <= 0.001 or row["due"] <= 0.001:
                continue
            take = min(row["due"], bal)
            take = round(take, 2)
            row["due"] = max(0.0, round(row["due"] - take, 2))
            row["paid_share"] = round(row["paid_share"] + take, 2)
            bal = round(bal - take, 2)
        return rows

    def get_kiosk_default_pay_line_ids(self):
        """Tick Arrived dues first; if none, tick remaining Not yet dues."""
        self.ensure_one()
        rows = self.get_kiosk_line_balances()
        arrived = [r["id"] for r in rows if r["is_arrived"] and r["due"] > 0.001]
        if arrived:
            return arrived
        return [r["id"] for r in rows if r["due"] > 0.001]

    def get_kiosk_suggest_pay_amount(self):
        """Default Mark Paid = due on Arrived dresses only (not the whole order)."""
        self.ensure_one()
        rows = self.get_kiosk_line_balances()
        default_ids = set(self.get_kiosk_default_pay_line_ids())
        if default_ids:
            return round(sum(r["due"] for r in rows if r["id"] in default_ids), 2)
        return round(self.amount_due or 0.0, 2)

    def get_kiosk_pay_hint(self):
        """Short smart text under Payment (editable amount still wins)."""
        self.ensure_one()
        rows = self.get_kiosk_line_balances()
        pct = int(round(self._kiosk_deposit_pct() * 100))
        arrived = [r for r in rows if r["is_arrived"] and r["due"] > 0.001]
        not_yet = [r for r in rows if not r["is_arrived"]]
        if arrived and not_yet:
            names = ", ".join(r["label"] for r in arrived)
            amt = round(sum(r["due"] for r in arrived), 2)
            hold = round(sum(r["dep_share"] for r in not_yet), 2)
            ny = ", ".join(r["label"] for r in not_yet)
            return _(
                "Smart: collect %.2f$ for %s (ship now). "
                "Keep ~%s%% deposit (%.2f$) on %s (Not yet). "
                "You can change the amount."
            ) % (amt, names, pct, hold, ny)
        if arrived:
            amt = round(sum(r["due"] for r in arrived), 2)
            return _("Collect %.2f$ for Arrived. You can change the amount.") % amt
        due = round(self.amount_due or 0.0, 2)
        if due > 0.001:
            return _("Due %.2f$ — tick dresses to collect. You can change the amount.") % due
        return _("PAID")

    def get_kiosk_is_arrived_paid(self):
        """True when Arrived dresses have no remaining due (Not yet may still be due)."""
        self.ensure_one()
        rows = self.get_kiosk_line_balances()
        arrived = [r for r in rows if r["is_arrived"]]
        if not arrived:
            return self.get_kiosk_is_paid()
        return all(r["due"] <= 0.001 for r in arrived)

    def get_delivery_collect_due(self):
        """$ to collect on this delivery trip (Arrived dresses only)."""
        self.ensure_one()
        rows = self.get_kiosk_line_balances()
        arrived = [r for r in rows if r["is_arrived"]]
        if arrived:
            return round(sum(r["due"] for r in arrived), 2)
        return round(self.amount_due or 0.0, 2)

    def get_delivery_hold_due(self):
        """$ still owed on Not-yet dresses (not collected on this trip)."""
        self.ensure_one()
        rows = self.get_kiosk_line_balances()
        return round(sum(r["due"] for r in rows if not r["is_arrived"]), 2)

    def get_kiosk_balance_payments(self):
        """Balance payments that can be reverted (newest first). Deposit kept."""
        self.ensure_one()
        pays = self.payment_ids.filtered(lambda p: p.payment_type == "balance").sorted(
            key=lambda p: (p.date or fields.Datetime.now(), p.id), reverse=True
        )
        rows = []
        for pay in pays:
            rows.append(
                {
                    "id": pay.id,
                    "amount": round(pay.amount_usd or pay.amount or 0.0, 2),
                    "method": pay.get_method_label(),
                    "note": (pay.note or "").strip(),
                    "when": self._qs_format_datetime_ampm(pay.date) if pay.date else "",
                }
            )
        return rows

    def action_revert_balance_payment(self, payment_id=None, all_balance=False):
        """Remove balance payment(s) so staff can Mark Paid again. Keeps deposit."""
        Payment = self.env["qs.customer.payment"]
        for order in self:
            pays = order.payment_ids.filtered(lambda p: p.payment_type == "balance")
            if not pays:
                raise UserError(_("No balance payment to revert on %s.") % order.name)
            if payment_id:
                try:
                    pid = int(payment_id)
                except (TypeError, ValueError) as exc:
                    raise UserError(_("Invalid payment.")) from exc
                pays = pays.filtered(lambda p: p.id == pid)
                if not pays:
                    raise UserError(_("Payment not found on %s.") % order.name)
            elif not all_balance:
                pays = pays.sorted(
                    key=lambda p: (p.date or fields.Datetime.now(), p.id), reverse=True
                )[:1]
            amounts = ["%.2f$" % (p.amount_usd or p.amount or 0.0) for p in pays]
            pays.unlink()
            order.message_post(
                body=_("Balance payment reverted: %s. Deposit kept. Mark Paid again if needed.")
                % ", ".join(amounts)
            )
        return True

    def action_mark_balance_paid(self, method="Cash", amount=None, note="", line_ids=None):
        """Record balance paid (Cash / ABA / ABA 2 / …).

        Prefer paying Arrived dresses only — do not force full order settlement.
        """
        usd = self.env.ref("base.USD", raise_if_not_found=False)
        Payment = self.env["qs.customer.payment"]
        Method = self.env["qs.payment.method"]
        selected_ids = set()
        if line_ids:
            try:
                selected_ids = {int(x) for x in line_ids if x not in (None, "")}
            except (TypeError, ValueError):
                selected_ids = set()
        raw_name = (method or "Cash").strip() or "Cash"
        Method.ensure_method(raw_name)
        method_code, method_label = Payment.parse_method_name(raw_name)
        for order in self:
            due = round(order.amount_due or 0.0, 2)
            if due <= 0.001:
                continue
            balances = order.get_kiosk_line_balances()
            if selected_ids:
                suggest = round(
                    sum(r["due"] for r in balances if r["id"] in selected_ids), 2
                )
                picked = [r for r in balances if r["id"] in selected_ids]
            else:
                suggest = order.get_kiosk_suggest_pay_amount()
                picked = [r for r in balances if r["is_arrived"] and r["due"] > 0.001]
                if not picked:
                    picked = [r for r in balances if r["due"] > 0.001]
            try:
                pay_amount = (
                    round(float(amount), 2) if amount not in (None, "") else suggest
                )
            except (TypeError, ValueError):
                pay_amount = suggest
            if pay_amount <= 0.001:
                raise UserError(_("Enter a payment amount greater than zero."))
            if pay_amount > due + 0.01:
                raise UserError(
                    _("Amount %.2f$ is more than due %.2f$ on %s.")
                    % (pay_amount, due, order.name)
                )
            dress_note = ", ".join(
                "%s (%s)" % (r["label"], r["progress_label"]) for r in picked
            )
            auto_note = _("Marked paid on Arrived desk")
            if dress_note:
                auto_note = _("Marked paid on Arrived desk · %s") % dress_note
            vals = {
                "order_id": order.id,
                "payment_type": "balance",
                "amount": pay_amount,
                "method": method_code,
                "method_label": method_label,
                "note": (note or "").strip() or auto_note,
                "user_id": order.env.user.id,
            }
            if usd:
                vals["currency_id"] = usd.id
                vals["exchange_rate"] = 1.0
            Payment.create(vals)
            order.message_post(
                body=_("Balance marked paid: %.2f$ · %s%s")
                % (
                    pay_amount,
                    method_label,
                    (" · %s" % dress_note) if dress_note else "",
                )
            )
        return True

    def action_delivering(self):
        for order in self:
            if not order.delivery_man_id:
                order.delivery_man_id = order.env.user
        self._change_state("delivering")

    def action_delivered(self):
        self._change_state("delivered")
        for order in self:
            if order.amount_due > 0:
                order.activity_schedule(
                    "mail.mail_activity_data_todo",
                    date_deadline=fields.Date.add(fields.Date.context_today(order), days=1),
                    summary=_("Reminder: balance %.2f$ still unpaid") % order.amount_due,
                    user_id=order.salesperson_id.id or order.env.user.id,
                )

    def get_delivery_staff_pay_default(self):
        """Default USD per guest from Settings (usually 2$)."""
        raw = (
            self.env["ir.config_parameter"]
            .sudo()
            .get_param("queen_style.delivery_pay_per_guest", "2")
        )
        try:
            return max(0.0, float(raw or 2))
        except (TypeError, ValueError):
            return 2.0

    def get_delivery_staff_pay_amount(self):
        """Pay recorded for this delivery; falls back to default if never set."""
        self.ensure_one()
        if self.delivery_staff_pay and self.delivery_staff_pay > 0:
            return round(float(self.delivery_staff_pay), 2)
        return round(self.get_delivery_staff_pay_default(), 2)

    def action_set_delivery_staff_pay(self, amount):
        """Manual override from Report (2 / 3 / 4$ etc.)."""
        self.ensure_one()
        try:
            pay = max(0.0, min(50.0, float(amount or 0.0)))
        except (TypeError, ValueError) as exc:
            raise UserError(_("Invalid pay amount.")) from exc
        self.write({"delivery_staff_pay": round(pay, 2)})
        return True

    def action_delivery_collect_and_complete(
        self,
        amount=0.0,
        method="cash",
        reference="",
        receipt_image=False,
        image_bytes=None,
        mark_done=True,
        staff_pay=None,
    ):
        """Delivery kiosk: optional balance payment + photo, then mark delivered.

        Counter (J&T/VET/…) requires a receipt photo before complete.
        staff_pay = guide earn for this guest (default 2$, can be 3$ / 4$).
        """
        self.ensure_one()
        payment = self.env["qs.customer.payment"]
        created = payment.browse()
        is_counter = self.is_counter_shipment()
        has_photo = bool(receipt_image or image_bytes)
        if is_counter and not has_photo:
            raise UserError(
                _("Take a photo of the courier receipt, then Complete delivery.")
            )

        vals_ref = {}
        if reference:
            vals_ref["delivery_reference"] = reference
        if not self.delivery_man_id:
            vals_ref["delivery_man_id"] = self.env.user.id
        if receipt_image:
            vals_ref["delivery_proof_image"] = receipt_image
        if staff_pay is not None:
            try:
                vals_ref["delivery_staff_pay"] = max(
                    0.0, min(50.0, round(float(staff_pay), 2))
                )
            except (TypeError, ValueError) as exc:
                raise UserError(_("Invalid staff pay amount.")) from exc
        elif mark_done and not (self.delivery_staff_pay or 0):
            vals_ref["delivery_staff_pay"] = self.get_delivery_staff_pay_default()
        if vals_ref:
            self.write(vals_ref)

        amount = float(amount or 0.0)
        if amount > 0:
            method_code, method_label = payment.parse_method_name(method or "Cash")
            created = payment.create(
                {
                    "order_id": self.id,
                    "payment_type": "balance",
                    "amount": amount,
                    "method": method_code,
                    "method_label": method_label,
                    "note": reference or "",
                    "receipt_image": receipt_image or False,
                    "user_id": self.env.user.id,
                }
            )
            # Extra payment proof to Delivery Telegram group (with photo if any)
            self.env["queen_style.telegram_service"].send_delivery_payment(
                self, created, image_bytes=image_bytes
            )
        elif is_counter and image_bytes:
            # Counter drop-off proof (no cash collected)
            self.env["queen_style.telegram_service"].send_counter_dropoff(
                self, image_bytes=image_bytes
            )

        if mark_done and self.state in ("arrived", "ready", "delivering"):
            if self.state in ("arrived", "ready"):
                self.with_context(qs_skip_telegram=True)._change_state("delivering")
            self.action_delivered()
        return created

    def action_cancel(self):
        """Cancel order (before / instead of completing). Manager only via UI."""
        self._change_state("cancelled")

    def action_refund(self):
        """Refund — money returned to customer; closes the order."""
        self._change_state("refunded")

    def action_return(self):
        """Customer returned the dress after delivery."""
        for order in self:
            if order.state not in ("delivered", "done", "delivering"):
                raise UserError(
                    _("Return is only for Delivering / Delivered / Done orders.")
                )
        self._change_state("returned")

    # ------------------------------------------------------------------
    # Buttons: Telegram & printing (Section 5.1, 5.4, 5.10)
    # ------------------------------------------------------------------
    def action_send_telegram(self):
        self.ensure_one()
        sent = self.env["queen_style.telegram_service"].send_new_order(self, force=True)
        if not sent:
            raise UserError(
                _(
                    "Telegram message could not be sent.\n"
                    "Check Configuration → Telegram "
                    "(bot token, Orders group chat ID, Enable)."
                )
            )
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Telegram"),
                "message": _("Order %s sent to Telegram.") % self.name,
                "type": "success",
                "sticky": False,
            },
        }

    def _action_preview_report(self, report_key):
        """Open the report as an inline PDF preview in a new tab (instead of
        the browser immediately downloading the file), so staff can review
        it before actually printing (Section 5.9/11)."""
        self.ensure_one()
        return {
            "type": "ir.actions.act_url",
            "url": "/queen_style/report/preview/%s/%s" % (report_key, self.id),
            "target": "new",
        }

    def _qs_thermal_print(self, kind="receipt"):
        """Send receipt or delivery note to WiFi thermal printer."""
        self.ensure_one()
        svc = self.env["queen_style.escpos_service"]
        cfg = svc._cfg()
        if not cfg["enabled"]:
            raise UserError(
                _(
                    "Thermal printing is off.\n"
                    "Open Configuration → Receipt Printer, tick Enable, "
                    "enter Printer IP, Save — then print again."
                )
            )
        if cfg["mode"] == "bluetooth":
            raise UserError(
                _(
                    "Printer connection is Bluetooth only.\n"
                    "Set Connection to WiFi / LAN (or Both), or use "
                    "kiosk → Print Bluetooth."
                )
            )
        if not cfg["host"]:
            raise UserError(
                _(
                    "Printer IP is empty.\n"
                    "Open Configuration → Receipt Printer and set Printer IP / Host."
                )
            )
        if kind == "delivery_note":
            ok, msg = svc.print_delivery_note_wifi(self)
            title = _("Delivery note printed")
        else:
            ok, msg = svc.print_order_wifi(self)
            title = _("Receipt printed")
        if not ok:
            raise UserError(msg)
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": title,
                "message": msg,
                "type": "success",
                "sticky": False,
            },
        }

    def action_print_receipt(self):
        """Send receipt to WiFi/LAN thermal printer (ESC/POS) — not PDF tab."""
        return self._qs_thermal_print(kind="receipt")

    def action_preview_receipt_pdf(self):
        """Open PDF receipt in a new browser tab (AirPrint / save)."""
        return self._action_preview_report("receipt")

    def action_print_delivery_note(self):
        """Send delivery note to thermal printer (no prices / no QR)."""
        return self._qs_thermal_print(kind="delivery_note")

    def action_preview_delivery_note_pdf(self):
        """Open delivery note PDF in browser."""
        return self._action_preview_report("delivery_note")

    def action_print_label(self):
        return self._action_preview_report("label")

    def action_download_receipt_image(self):
        """Download the 80mm receipt as a PNG image, e.g. to forward on
        Telegram/Messenger instead of a PDF (Section 5.9/11)."""
        self.ensure_one()
        return {
            "type": "ir.actions.act_url",
            "url": "/queen_style/report/image/receipt/%s" % self.id,
            "target": "self",
        }

    def get_kiosk_when(self):
        """Order date/time for kiosk cards (Cambodia, 12-hour AM/PM)."""
        self.ensure_one()
        return self._qs_format_datetime_ampm(self.order_date) or "—"

    def get_kiosk_arrived_when(self):
        self.ensure_one()
        return (
            self._qs_format_datetime_ampm(self.arrived_datetime)
            or (self.arrived_date and self.arrived_date.strftime("%d/%m/%Y"))
            or ""
        )

    def get_kiosk_delivered_when(self):
        self.ensure_one()
        return (
            self._qs_format_datetime_ampm(self.delivered_datetime)
            or (self.delivered_date and self.delivered_date.strftime("%d/%m/%Y"))
            or ""
        )

    def get_kiosk_return_when(self):
        """Last return / refund / change-size datetime for lists."""
        self.ensure_one()
        return self._qs_format_datetime_ampm(self.last_return_datetime) or ""

    def get_kiosk_return_type_label(self):
        self.ensure_one()
        return dict(self._fields["last_return_type"].selection).get(
            self.last_return_type, ""
        )

    def get_open_customer_credits(self):
        """Open exchange holds for this order's customer (not expired)."""
        self.ensure_one()
        if not self.partner_id:
            return self.env["qs.customer.credit"]
        today = fields.Date.context_today(self)
        return self.env["qs.customer.credit"].search(
            [
                ("partner_id", "=", self.partner_id.id),
                ("state", "in", ("open", "partial")),
                ("expiry_date", ">=", today),
                ("amount_left", ">", 0),
            ],
            order="expiry_date asc, id asc",
        )

    def get_kiosk_credit_balance(self):
        self.ensure_one()
        return round(sum(self.get_open_customer_credits().mapped("amount_left")), 2)

    def _line_has_confirmed_vendor(self, line):
        return bool(
            line.vendor_payment_line_ids.filtered(
                lambda pl: pl.payment_id.state == "confirmed"
            )
        )

    def _expense_usd_for_lines(self, lines):
        """Allocate linked expenses only onto the given dresses.

        Returns (khai_nam_usd, other_expense_usd).
        Shipping-category expenses count as Khai Nam (unless already from receive).
        """
        self.ensure_one()
        if not lines:
            return 0.0, 0.0
        khai_cats = self._khai_nam_expense_categories()
        # Khai Nam receive fees for these dresses only
        khai = 0.0
        kn_lines = lines.mapped("khai_nam_line_ids").filtered(
            lambda l: l.receive_id.state == "confirmed"
        )
        receive_expense_ids = set()
        for receive in kn_lines.mapped("receive_id"):
            fee = receive.amount_usd or 0.0
            batch_qty = sum(receive.line_ids.mapped("qty")) or 1
            my_qty = sum(
                receive.line_ids.filtered(
                    lambda l: l.order_line_id in lines
                ).mapped("qty")
            )
            if my_qty:
                khai += round(fee * my_qty / batch_qty, 2)
            if receive.expense_id:
                receive_expense_ids.add(receive.expense_id.id)

        other = 0.0
        for exp in self.expense_ids:
            linked = exp.order_line_ids & lines
            if not linked:
                continue
            total_qty = int(sum(exp.order_line_ids.mapped("qty")) or 0)
            line_qty = int(sum(linked.mapped("qty")) or 0)
            if total_qty <= 0 or line_qty <= 0:
                continue
            share = round((exp.amount_usd or 0.0) * line_qty / total_qty, 2)
            if exp.category_id in khai_cats:
                if exp.id in receive_expense_ids:
                    continue
                khai += share
            else:
                other += share
        return round(khai, 2), round(other, 2)

    def get_kiosk_pnl(self):
        """Profit only on dresses already vendor-paid; hold the rest out."""
        self.ensure_one()
        order = self.sudo()
        lines = order.line_ids
        active = lines.filtered(lambda l: order._line_has_confirmed_vendor(l))
        held = lines - active

        sell = round(sum(active.mapped("subtotal")), 2)
        goods = round(sum(active.mapped("vendor_goods_usd")), 2)
        fee = round(sum(active.mapped("transfer_fee_usd")), 2)
        khai, other = order._expense_usd_for_lines(active)
        # Delivery only once dresses are in play; prorate by active qty
        delivery = 0.0
        if order.delivery_type == "paid" and active:
            total_qty = int(sum(lines.mapped("qty")) or 0) or 1
            active_qty = int(sum(active.mapped("qty")) or 0)
            delivery = round((order.delivery_fee or 0.0) * active_qty / total_qty, 2)

        costs = round(goods + fee + khai + other + delivery, 2)
        profit = round(sell - costs, 2)
        margin = round((profit / sell * 100.0), 1) if sell else 0.0

        held_rows = [
            {
                "brand": l.brand_id.name or "—",
                "sell": round(l.subtotal or 0.0, 2),
                "label": l.get_kiosk_progress().get("label")
                or "មិនទាន់កម្មង់ · Not yet ordered",
            }
            for l in held
        ]
        held_sell = round(sum(r["sell"] for r in held_rows), 2)

        pending = []
        if held_rows:
            pending.append(
                "On hold (not in profit) · %s"
                % ", ".join("%s %.2f$" % (r["brand"], r["sell"]) for r in held_rows)
            )
        waiting_arrive = [
            l.brand_id.name or "?"
            for l in active
            if l.get_kiosk_progress().get("key") != "arrived"
        ]
        if waiting_arrive and order.state not in ("delivered", "done"):
            pending.append("Waiting arrive · %s" % ", ".join(waiting_arrive))

        if not active:
            mode = "hold"
            title = "Profit / loss"
            hint = "No vendor payment yet — nothing counted in profit."
        elif held and order.state not in ("delivered", "done"):
            mode = "partial"
            title = "Profit / loss (paid dresses only)"
            hint = "Only dresses with vendor payment. Not-yet-vendor is held out."
        elif order.state in ("delivered", "done") and not held:
            mode = "final"
            title = "Final profit / loss"
            hint = "All dresses paid — this is what you earned."
        else:
            mode = "current"
            title = "Profit / loss so far"
            hint = "Based on vendor-paid dresses and linked expenses."

        return {
            "mode": mode,
            "title": title,
            "hint": hint,
            "pending": pending,
            "held": held_rows,
            "held_sell": held_sell,
            "sell": sell,
            "goods": goods,
            "fee": fee,
            "khai": khai,
            "other": other,
            "delivery": delivery,
            "costs": costs,
            "profit": profit,
            "margin": margin,
            "is_loss": profit < 0,
            "has_active": bool(active),
        }

    def get_kiosk_progress_summary(self):
        """Dress-level status when brands are at different steps.

        e.g. 1 arrived (BYDI) + 1 not yet vendor (Mooris) → Partial pill.
        """
        self.ensure_one()
        lines = self.line_ids
        if not lines:
            return {
                "mixed": False,
                "main": False,
                "detail": False,
                "by_line": [],
            }
        by_line = []
        counts = {}
        for line in lines:
            prog = line.get_kiosk_progress()
            by_line.append(
                {
                    "line": line,
                    "key": prog["key"],
                    "label": prog["label"],
                    "brand": line.brand_id.name or "—",
                }
            )
            counts[prog["key"]] = counts.get(prog["key"], 0) + int(line.qty or 1)

        keys = set(counts)
        # Closed / late workflow: keep order state only
        if self.state in ("cancelled", "refunded", "returned", "delivering", "delivered", "done"):
            return {
                "mixed": False,
                "main": False,
                "detail": False,
                "by_line": by_line,
            }

        label_bits = {
            "arrived": "arrived",
            "vendor_ordered": "vendor ordered",
            "vendor_draft": "vendor draft",
            "not_yet_vendor": "មិនទាន់កម្មង់",
            "draft": "draft",
        }
        parts = []
        for key in (
            "arrived",
            "vendor_ordered",
            "vendor_draft",
            "not_yet_vendor",
            "draft",
        ):
            if counts.get(key):
                parts.append("%s %s" % (counts[key], label_bits[key]))

        mixed = len(keys) > 1
        return {
            "mixed": mixed,
            "main": "Partial" if mixed else False,
            "detail": " · ".join(parts) if mixed else False,
            "by_line": by_line,
        }

    @api.model
    def _format_receipt_bank_line(self, text):
        """Split a bank line into label + bold value + optional (currency) suffix."""
        import re

        text = (text or "").strip()
        if not text:
            return {"label": "", "value": "", "suffix": "", "raw": ""}
        if ":" not in text:
            return {"label": "", "value": text, "suffix": "", "raw": text}
        label, rest = text.split(":", 1)
        rest = rest.strip()
        match = re.match(r"^(.*?)(\s*\([^)]+\))\s*$", rest)
        if match:
            value = (match.group(1) or "").strip()
            suffix = match.group(2) or ""
        else:
            value, suffix = rest, ""
        return {
            "label": label.strip(),
            "value": value,
            "suffix": suffix,
            "raw": text,
        }

    def get_receipt_layout(self):
        """Editable receipt layout from Queen Style > Settings > Receipt.
        Used by PDF + PNG templates so shop can change text/sections
        without code changes."""
        self.ensure_one()
        ICP = self.env["ir.config_parameter"].sudo()

        def param(key, default=""):
            val = ICP.get_param(key, default)
            return val if val not in (None, False) else default

        def flag(key, default=True):
            raw = ICP.get_param(key, "True" if default else "False")
            return str(raw).lower() in ("1", "true", "yes")

        company = self.company_id
        street_bits = [company.street or "", company.street2 or ""]
        city_bits = [
            company.city or "",
            company.state_id.name if company.state_id else "",
            company.country_id.name if company.country_id else "",
        ]
        company_address = ", ".join(p for p in street_bits + city_bits if p)

        def _bin_uri(data):
            if not data:
                return False
            if isinstance(data, bytes):
                data = data.decode()
            raw = data
            try:
                import base64 as _b64

                head = _b64.b64decode(raw[:64], validate=False)[:4]
            except Exception:
                head = b""
            mime = "image/jpeg" if head[:2] == b"\xff\xd8" else "image/png"
            if head[:4] == b"GIF8":
                mime = "image/gif"
            elif head[:4] == b"RIFF":
                mime = "image/webp"
            return "data:%s;base64,%s" % (mime, raw)

        # Prefer dedicated receipt logo; fall back to company logo.
        logo_uri = _bin_uri(company.qs_receipt_logo) or _bin_uri(company.logo)
        qr_uri = _bin_uri(company.qs_receipt_qr)

        def _static_img_uri(filename):
            """Load module static/img as data-URI (wkhtmltoimage-safe)."""
            try:
                import base64 as _b64
                from pathlib import Path as _Path

                path = (
                    _Path(__file__).resolve().parents[1]
                    / "static"
                    / "img"
                    / filename
                )
                if not path.is_file():
                    return False
                return "data:image/png;base64,%s" % _b64.b64encode(
                    path.read_bytes()
                ).decode("ascii")
            except Exception:
                return False

        paid_stamp_uri = _static_img_uri("qs_receipt_paid_stamp.png")
        partial_stamp_uri = _static_img_uri("qs_receipt_partial_stamp.png")

        sale_dt = self._qs_format_datetime_ampm(self.order_date) if self.order_date else ""

        def money(amount):
            amount = amount or 0.0
            if abs(amount - round(amount)) < 0.001:
                return "$%d" % int(round(amount))
            return "$%.2f" % amount

        def plain(amount):
            amount = amount or 0.0
            if abs(amount - round(amount)) < 0.001:
                return "%d" % int(round(amount))
            return "%.2f" % amount

        size_labels = dict(self.env["qs.preorder.line"]._fields["size"].selection)
        line_balances = {r["id"]: r for r in self.get_kiosk_line_balances()}
        lines = []
        for idx, line in enumerate(self.line_ids, start=1):
            product = line.note or (line.brand_id.name if line.brand_id else "Item")
            size_lab = size_labels.get(line.size, line.size or "")
            if size_lab and line.size != "free":
                product = "%s (%s)" % (product, size_lab)
            bal = line_balances.get(line.id) or {}
            prog = line.get_kiosk_progress() or {}
            status = bal.get("progress_label") or prog.get("label") or ""
            status_key = bal.get("progress_key") or prog.get("key") or ""
            lines.append(
                {
                    "no": idx,
                    "product": product,
                    "qty": line.qty,
                    "unit_price": plain(line.manual_price),
                    "amount": plain(line.subtotal),
                    "status": status,
                    "status_key": status_key,
                    "due": bal.get("due", 0.0),
                    "due_disp": money(bal.get("due", 0.0)),
                }
            )

        banks = [
            param("queen_style.receipt_bank_line_1", ""),
            param("queen_style.receipt_bank_line_2", ""),
            param("queen_style.receipt_bank_line_3", ""),
        ]
        banks = [b for b in banks if b]
        banks_fmt = [self._format_receipt_bank_line(b) for b in banks]
        delivery_fee = 0.0 if self.delivery_type == "free" else (self.delivery_fee or 0.0)

        bank_font_px = param("queen_style.receipt_bank_font_px", "11")
        try:
            bank_font_px = max(9, min(14, int(float(bank_font_px))))
        except (TypeError, ValueError):
            bank_font_px = 11
        bank_line_height = param("queen_style.receipt_bank_line_height", "1.55")
        try:
            bank_line_height = max(1.2, min(2.0, float(bank_line_height)))
            bank_line_height = ("%.2f" % bank_line_height).rstrip("0").rstrip(".")
        except (TypeError, ValueError):
            bank_line_height = "1.55"

        default_order = "header,info,lines,delivery,totals,pay,thanks"
        raw_order = param("queen_style.receipt_section_order", default_order)
        allowed = {
            "header",
            "info",
            "customer",
            "lines",
            "delivery",
            "totals",
            "pay",
            "bank",
            "footer",
            "thanks",
        }
        # Map old keys so saved designer orders still work.
        alias = {"customer": "info", "bank": "pay"}
        sections = []
        for part in (raw_order or default_order).split(","):
            key = alias.get(part.strip().lower(), part.strip().lower())
            if key in allowed and key not in sections and key not in ("customer", "bank", "footer"):
                sections.append(key)
        for key in default_order.split(","):
            if key not in sections:
                sections.append(key)

        logo_mm = param("queen_style.receipt_logo_mm", "11")
        try:
            logo_mm = max(8, min(24, int(float(logo_mm))))
        except (TypeError, ValueError):
            logo_mm = 11

        qr_mm = param("queen_style.receipt_qr_mm", "16")
        try:
            qr_mm = max(12, min(40, int(float(qr_mm))))
        except (TypeError, ValueError):
            qr_mm = 16

        # Print QR is a percent of the 80mm paper (Receipt Designer → Print).
        # mm on the wide print canvas would come out much smaller.
        qr_print_pct = param("queen_style.receipt_print_qr_pct", "82")
        try:
            qr_print_pct = max(40, min(95, int(float(qr_print_pct))))
        except (TypeError, ValueError):
            qr_print_pct = 82

        thermal = bool(self.env.context.get("qs_thermal_print"))
        if thermal:
            logo_mm = max(logo_mm, 24)
            bank_font_px = max(bank_font_px, 18)

        # Real balance paid (not empty $0 drafts)
        is_fully_paid = (
            self.payment_state == "fully_paid"
            or (
                (self.amount_due or 0.0) <= 0.001
                and (self.paid_total or 0.0) > 0.001
            )
        )
        arrived_paid = self.get_kiosk_is_arrived_paid() and not is_fully_paid
        show_due = flag("queen_style.receipt_show_due_row", True) and not is_fully_paid
        # Fully paid: no Deposit / Amount Due / Scan Pay — just Total + PAID stamp.
        show_deposit = (
            flag("queen_style.receipt_show_deposit_row", True) and not is_fully_paid
        )
        show_bank = flag("queen_style.receipt_show_bank", True) and not is_fully_paid
        show_qr = flag("queen_style.receipt_show_qr", True) and not is_fully_paid
        paid_stamp_en = (
            param("queen_style.receipt_paid_stamp_en", "PAID") or "PAID"
        )
        paid_stamp_kh = (
            param("queen_style.receipt_paid_stamp_kh", "បានទូទាត់រួច")
            or "បានទូទាត់រួច"
        )
        paid_stamp_note = (
            param("queen_style.receipt_paid_stamp_note", "IN FULL") or "IN FULL"
        )
        # Legacy single-line override still accepted
        paid_stamp_legacy = param("queen_style.receipt_paid_stamp", "")
        if paid_stamp_legacy and paid_stamp_legacy not in (
            "បានទូទាត់រួច / PAID",
            "PAID",
        ):
            paid_stamp_en = paid_stamp_legacy
        partial_stamp_en = (
            param("queen_style.receipt_partial_stamp_en", "ARRIVED PAID")
            or "ARRIVED PAID"
        )
        partial_stamp_note = (
            param(
                "queen_style.receipt_partial_stamp_note",
                "Not yet still due",
            )
            or "Not yet still due"
        )
        partial_stamp_legacy = param("queen_style.receipt_partial_stamp", "")
        if partial_stamp_legacy and "Arrived paid" not in partial_stamp_legacy:
            partial_stamp_en = partial_stamp_legacy

        return {
            "thermal": thermal,
            "shop_name": param("queen_style.receipt_shop_name", "") or company.name or "QUEEN-STYLE",
            "shop_address": param("queen_style.receipt_shop_address", "") or company_address,
            "shop_phone": param("queen_style.receipt_shop_phone", "") or (company.phone or ""),
            "title": param("queen_style.receipt_title", "វិក័យប័ត្រ / Invoice"),
            "invoice_label": param("queen_style.receipt_invoice_label", "Invoice No"),
            "show_logo": flag("queen_style.receipt_show_logo", True),
            "show_shop_name": flag("queen_style.receipt_show_shop_name", True),
            "show_address": flag("queen_style.receipt_show_address", True),
            "show_phone": flag("queen_style.receipt_show_phone", False),
            "show_title": flag("queen_style.receipt_show_title", True),
            "show_invoice": flag("queen_style.receipt_show_invoice", True),
            "show_customer": flag("queen_style.receipt_show_customer", True),
            "show_customer_phone": flag("queen_style.receipt_show_customer_phone", True),
            "show_customer_address": flag("queen_style.receipt_show_customer_address", False),
            "show_sale_date": flag("queen_style.receipt_show_sale_date", True),
            "show_unit_price": flag("queen_style.receipt_show_unit_price", True),
            "show_line_amount": flag("queen_style.receipt_show_line_amount", True),
            "show_total": flag("queen_style.receipt_show_total", True),
            "show_deposit_row": show_deposit,
            "show_due_row": show_due,
            "show_delivery": flag("queen_style.receipt_show_delivery", True),
            "show_remark": flag("queen_style.receipt_show_remark", True),
            "show_bank": show_bank,
            "show_qr": show_qr,
            "show_thanks": flag("queen_style.receipt_show_thanks", True),
            "is_fully_paid": is_fully_paid,
            "show_paid_stamp": is_fully_paid,
            "paid_stamp_uri": paid_stamp_uri,
            "paid_stamp_en": paid_stamp_en,
            "paid_stamp_kh": paid_stamp_kh,
            "paid_stamp_note": paid_stamp_note,
            "paid_stamp": "%s / %s" % (paid_stamp_kh, paid_stamp_en),
            "show_partial_stamp": arrived_paid,
            "partial_stamp_uri": partial_stamp_uri,
            "partial_stamp_en": partial_stamp_en,
            "partial_stamp_note": partial_stamp_note,
            "partial_stamp": "%s · %s" % (partial_stamp_en, partial_stamp_note),
            "label_total": param("queen_style.receipt_label_total", "សរុប / Total"),
            "label_deposit": param("queen_style.receipt_label_deposit", "ប្រាក់កក់ (Deposit)"),
            "label_due": param("queen_style.receipt_label_due", "នៅខ្វះ (Amount Due)"),
            "label_remark": param("queen_style.receipt_label_remark", "Remark"),
            "qr_caption": param("queen_style.receipt_qr_caption", "Scan Pay"),
            "thanks_text": param(
                "queen_style.receipt_thanks_text", "Thanks for supporting us ❤️"
            ),
            "footer_text": param("queen_style.receipt_footer_text", ""),
            "banks": banks,
            "banks_fmt": banks_fmt,
            "bank_font_px": bank_font_px,
            "bank_line_height": bank_line_height,
            "logo_uri": logo_uri,
            "qr_uri": qr_uri,
            "logo_mm": logo_mm,
            "qr_mm": qr_mm,
            "qr_print_pct": qr_print_pct,
            "sections": sections,
            "invoice_no": self.name,
            "customer_name": self.partner_id.name or "",
            "customer_address": self.address or "",
            "customer_phone": self.phone or "",
            "sale_date": sale_dt,
            "remark": (self.note or "").strip(),
            "lines": lines,
            "delivery_free": self.delivery_type == "free",
            "delivery_fee_disp": money(delivery_fee),
            "total_disp": money(self.total),
            "deposit_disp": money(self.deposit_total),
            "arrears_disp": money(self.amount_due),
            "company_id": company.id,
        }

    # ------------------------------------------------------------------
    # Cron jobs (Section 5.9, 11, 2.1)
    # ------------------------------------------------------------------
    @api.model
    def _cron_daily_telegram_summary(self):
        """Send the 8:00 AM daily summary to Telegram (Section 5.9)."""
        today = fields.Date.context_today(self)
        yesterday = fields.Date.subtract(today, days=1)
        new_orders = self.search_count([("order_date_only", "=", yesterday)])
        overdue = self.search_count([("is_overdue", "=", True)])
        arriving_7 = self.search_count(
            [("expected_date", ">=", today), ("expected_date", "<=", fields.Date.add(today, days=7))]
        )
        to_deliver = self.search_count([("state", "in", ("ready", "delivering"))])
        unpaid_orders = self.search([("amount_due", ">", 0)])
        unpaid_total = sum(unpaid_orders.mapped("amount_due"))
        self.env["queen_style.telegram_service"].send_daily_summary(
            {
                "new_orders": new_orders,
                "overdue": overdue,
                "arriving_7": arriving_7,
                "to_deliver": to_deliver,
                "unpaid": "%.2f" % unpaid_total,
            }
        )

    @api.model
    def _cron_overdue_activities(self):
        """Create an activity for the salesperson of each overdue order
        (Section 11: "Order overdue" notification)."""
        for order in self.search([("is_overdue", "=", True)]):
            existing = order.activity_ids.filtered(
                lambda a: a.summary and "Overdue" in a.summary
            )
            if not existing:
                order.activity_schedule(
                    "mail.mail_activity_data_todo",
                    summary=_("Overdue: expected %s has passed") % order.expected_date,
                    user_id=order.salesperson_id.id or order.env.user.id,
                )

    # ------------------------------------------------------------------
    # Helpers used by wizards / templates / API (Section 13)
    # ------------------------------------------------------------------
    def get_summary(self):
        """Lightweight dict representation, reusable by wizards, Telegram and
        a future REST/mobile API (Section 13)."""
        self.ensure_one()
        return {
            "id": self.id,
            "name": self.name,
            "state": self.state,
            "order_date": self.order_date and self.order_date.isoformat(),
            "expected_date": self.expected_date and self.expected_date.isoformat(),
            "customer": self.partner_id.name,
            "phone": self.phone,
            "address": self.address,
            "brands": self.brand_ids.mapped("name"),
            "lines": [
                {
                    "brand": line.brand_id.name,
                    "size": line.size,
                    "qty": line.qty,
                    "manual_price": line.manual_price,
                    "subtotal": line.subtotal,
                }
                for line in self.line_ids
            ],
            "total": self.total,
            "deposit_total": self.deposit_total,
            "paid_total": self.paid_total,
            "amount_due": self.amount_due,
            "is_urgent": self.is_urgent,
            "is_overdue": self.is_overdue,
            "payment_state": self.payment_state,
            "vendor_state": self.vendor_state,
        }
