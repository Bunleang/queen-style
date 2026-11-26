# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError


class QsVendorPayment(models.Model):
    """Payment to a Vietnam vendor, allocated across order lines.

    Flow:
    1. Select brand + order lines
    2. Type Cost (VND) on each line (manual)
    3. Vendor Discount as % or amount (VND) + Shipping Fee (VND)
    4. Net VND → USD via exchange rate
    5. Enter Transfer Fee (USD) manually ($1 / $2 / $3 …)
    """

    _name = "qs.vendor.payment"
    _inherit = ["qs.currency.mixin", "mail.thread"]
    _description = "Queen Style Vendor Payment"
    _order = "date desc, id desc"

    name = fields.Char(default="New", readonly=True, copy=False)
    date = fields.Datetime(
        string="Date & Time",
        default=fields.Datetime.now,
        required=True,
        help="Payment time in Cambodia (Asia/Phnom_Penh), shown with AM/PM.",
    )
    vendor_id = fields.Many2one("qs.vendor", required=True)

    currency_id = fields.Many2one(
        "res.currency",
        required=True,
        default=lambda self: self.env.ref("base.VND", raise_if_not_found=False),
        help="Currency of the vendor invoice (usually VND).",
    )
    usd_currency_id = fields.Many2one(
        "res.currency",
        string="USD",
        compute="_compute_usd_currency_id",
    )
    amount_goods = fields.Monetary(
        string="Goods Subtotal (VND)",
        currency_field="currency_id",
        compute="_compute_amount_total",
        store=True,
        help="Sum of Cost (VND) on all lines.",
    )
    discount_type = fields.Selection(
        [
            ("amount", "Amount (VND)"),
            ("percent", "Percent (%)"),
        ],
        string="Discount Type",
        default="amount",
        required=True,
    )
    discount_percent = fields.Float(
        string="Discount %",
        digits=(16, 2),
        help="Vendor discount as percent of Goods Subtotal.",
    )
    amount_discount = fields.Monetary(
        string="Vendor Discount (VND)",
        currency_field="currency_id",
        help="Discount in VND (typed, or calculated from %).",
    )
    amount_shipping = fields.Monetary(
        string="Shipping Fee (VND)",
        currency_field="currency_id",
        help="Shipping / delivery fee in VND — enter manually.",
    )
    amount_net = fields.Monetary(
        string="Net Total (VND)",
        currency_field="currency_id",
        compute="_compute_amount_total",
        store=True,
        help="Subtotal − Discount + Shipping.",
    )
    amount_fee = fields.Monetary(
        string="Transfer Fee (USD)",
        currency_field="usd_currency_id",
        help="Bank / transfer fee in USD — enter manually (e.g. 1, 2, or 3).",
    )
    amount_total = fields.Monetary(
        compute="_compute_amount_total",
        store=True,
        currency_field="currency_id",
        string="Net Goods (VND)",
        help="Same as Net Goods (VND).",
    )
    amount_goods_usd = fields.Monetary(
        compute="_compute_amount_total",
        store=True,
        currency_field="usd_currency_id",
        string="Goods (USD)",
        help="Net VND converted to USD using the exchange rate.",
    )
    amount_usd = fields.Monetary(
        compute="_compute_amount_total",
        store=True,
        currency_field="usd_currency_id",
        string="Total (USD)",
        help="Goods (USD) + Transfer Fee (USD).",
    )
    sell_total_usd = fields.Monetary(
        string="Sell total (USD)",
        compute="_compute_estimate_profit",
        store=True,
        currency_field="usd_currency_id",
        help="Customer sell price of dresses on this payment (estimate).",
    )
    estimate_profit_usd = fields.Monetary(
        string="Est. profit (USD)",
        compute="_compute_estimate_profit",
        store=True,
        currency_field="usd_currency_id",
        help="Estimate only: Sell − vendor Total (USD). Not final P&L "
        "(delivery / Khai Nam / other expenses not included).",
    )
    estimate_margin_pct = fields.Float(
        string="Est. margin %",
        compute="_compute_estimate_profit",
        store=True,
        digits=(16, 1),
        help="Estimate: profit ÷ sell × 100.",
    )
    dress_count = fields.Integer(
        string="Dress Count",
        compute="_compute_dress_count",
        store=True,
    )

    line_ids = fields.One2many(
        "qs.vendor.payment.line", "payment_id", string="Allocation Lines"
    )
    selected_order_line_ids = fields.Many2many(
        "qs.preorder.line",
        compute="_compute_selected_order_line_ids",
        string="Already selected lines",
    )
    allocation_method = fields.Selection(
        [("manual", "Manual (VND per line)"), ("equal", "Equal"), ("by_price", "By Price")],
        default="manual",
        required=True,
    )
    attachment = fields.Binary(string="Proof")
    attachment_filename = fields.Char()
    note = fields.Text(
        string="Note",
        help="Optional note.",
    )
    state = fields.Selection(
        [("draft", "Draft"), ("confirmed", "Confirmed")], default="draft"
    )

    _sql_constraints = [
        ("discount_non_negative", "CHECK(amount_discount >= 0)", "Discount cannot be negative."),
        ("discount_pct_range", "CHECK(discount_percent >= 0 AND discount_percent <= 100)", "Discount % must be between 0 and 100."),
        ("shipping_non_negative", "CHECK(amount_shipping >= 0)", "Shipping fee cannot be negative."),
        ("fee_non_negative", "CHECK(amount_fee >= 0)", "Transfer fee cannot be negative."),
    ]

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        vnd = self.env.ref("base.VND", raise_if_not_found=False)
        if vnd:
            res.setdefault("currency_id", vnd.id)
            if "exchange_rate" in fields_list or not fields_list:
                res["exchange_rate"] = self.env["qs.exchange.rate.default"].get_default_rate(
                    vnd.id
                )
        return res

    def _compute_usd_currency_id(self):
        usd = self.env.ref("base.USD", raise_if_not_found=False)
        for pay in self:
            pay.usd_currency_id = usd

    @api.depends("line_ids.order_line_id", "line_ids.qty")
    def _compute_dress_count(self):
        for pay in self:
            pay.dress_count = int(sum(pay.line_ids.mapped("qty")) or 0)

    @api.depends(
        "line_ids.manual_price",
        "line_ids.qty",
        "amount_usd",
    )
    def _compute_estimate_profit(self):
        """Rough earn estimate: customer sell − this vendor payment total."""
        for pay in self:
            sell = sum(
                (pl.manual_price or 0.0) * (pl.qty or 0) for pl in pay.line_ids
            )
            cost = pay.amount_usd or 0.0
            profit = round(sell - cost, 2)
            pay.sell_total_usd = round(sell, 2)
            pay.estimate_profit_usd = profit
            pay.estimate_margin_pct = (
                round(profit / sell * 100.0, 1) if sell > 0 else 0.0
            )

    @api.depends("line_ids.order_line_id")
    def _compute_selected_order_line_ids(self):
        for pay in self:
            pay.selected_order_line_ids = pay.line_ids.mapped("order_line_id")

    def _goods_subtotal(self):
        self.ensure_one()
        return sum(self.line_ids.mapped("cost_vnd")) or 0.0

    def _discount_vnd(self):
        """Resolved discount in VND from % or amount."""
        self.ensure_one()
        goods = self._goods_subtotal()
        if self.discount_type == "percent":
            pct = max(min(self.discount_percent or 0.0, 100.0), 0.0)
            return min(round(goods * pct / 100.0), goods)
        return min(max(self.amount_discount or 0.0, 0.0), goods)

    @api.depends(
        "line_ids.cost_vnd",
        "discount_type",
        "discount_percent",
        "amount_discount",
        "amount_shipping",
        "amount_fee",
        "currency_id",
        "exchange_rate",
    )
    def _compute_amount_total(self):
        for pay in self:
            goods = pay._goods_subtotal()
            discount = pay._discount_vnd()
            shipping = max(pay.amount_shipping or 0.0, 0.0)
            net = goods - discount + shipping
            pay.amount_goods = goods
            pay.amount_net = net
            pay.amount_total = net
            goods_usd = pay._compute_amount_usd_value(net)
            pay.amount_goods_usd = goods_usd
            pay.amount_usd = round(goods_usd + (pay.amount_fee or 0.0), 2)

    @api.onchange("discount_type", "discount_percent", "line_ids")
    def _onchange_discount_percent(self):
        for pay in self:
            if pay.discount_type == "percent":
                pay.amount_discount = pay._discount_vnd()

    def get_kiosk_when(self):
        """Payment date/time for kiosk cards (Cambodia, 12-hour AM/PM)."""
        self.ensure_one()
        return self.env["qs.preorder"]._qs_format_datetime_ampm(self.date) or "—"

    def _pending_order_lines_for_vendor(self):
        """Ordered lines for this brand, not yet on any vendor payment."""
        self.ensure_one()
        if not self.vendor_id:
            return self.env["qs.preorder.line"]
        domain = self.env["qs.preorder.line"]._domain_not_yet_vendor_ordered(
            self.vendor_id.id
        )
        return self.env["qs.preorder.line"].search(
            domain, order="order_id desc, id asc", limit=200
        )

    def _allocation_commands_from_lines(self, order_lines, keep_costs=True):
        """Build line_ids commands; optionally keep typed Cost (VND)."""
        self.ensure_one()
        existing = {}
        if keep_costs:
            existing = {
                pl.order_line_id.id: pl.cost_vnd
                for pl in self.line_ids
                if pl.order_line_id
            }
        return [(5, 0, 0)] + [
            (
                0,
                0,
                {
                    "order_line_id": line.id,
                    "cost_vnd": existing.get(line.id, 0.0),
                },
            )
            for line in order_lines
        ]

    @api.onchange("vendor_id")
    def _onchange_vendor_id_load_pending(self):
        """Pick brand → load all not-yet-vendor-ordered lines so you can start."""
        for pay in self:
            if pay.state and pay.state != "draft":
                continue
            if not pay.vendor_id:
                pay.line_ids = [(5, 0, 0)]
                continue
            candidates = pay._pending_order_lines_for_vendor()
            pay.line_ids = pay._allocation_commands_from_lines(candidates)

    @api.onchange("currency_id")
    def _onchange_qs_currency_id(self):
        super(QsVendorPayment, self)._onchange_qs_currency_id()
        for rec in self:
            if rec.currency_id and rec.currency_id.name != "USD":
                rate = self.env["qs.exchange.rate.default"].get_default_rate(
                    rec.currency_id.id
                )
                if rate and rate > 0:
                    rec.exchange_rate = rate

    @api.constrains("exchange_rate")
    def _check_rate_positive(self):
        for pay in self:
            if pay.exchange_rate <= 0:
                raise ValidationError(_("Exchange rate must be greater than zero."))

    @api.constrains("amount_discount", "discount_type", "discount_percent", "line_ids")
    def _check_discount_not_over_goods(self):
        """Block typed amount discounts above goods (do not use clamped _discount_vnd)."""
        for pay in self:
            if not pay.line_ids:
                continue
            goods = pay._goods_subtotal()
            if goods <= 0:
                continue
            # Percent is capped at 100% in _discount_vnd; only fixed amount can exceed goods.
            if pay.discount_type == "percent":
                continue
            discount = max(pay.amount_discount or 0.0, 0.0)
            if discount > goods + 0.01:
                raise ValidationError(
                    _("Vendor discount (%.0f) cannot be greater than goods subtotal (%.0f).")
                    % (discount, goods)
                )

    @api.model_create_multi
    def create(self, vals_list):
        Rate = self.env["qs.exchange.rate.default"]
        vnd = self.env.ref("base.VND", raise_if_not_found=False)
        for vals in vals_list:
            if vals.get("name", "New") == "New":
                vals["name"] = (
                    self.env["ir.sequence"].next_by_code("qs.vendor.payment") or "New"
                )
            currency_id = vals.get("currency_id") or (vnd.id if vnd else False)
            if currency_id and not vals.get("exchange_rate"):
                vals["exchange_rate"] = Rate.get_default_rate(currency_id)
        records = super().create(vals_list)
        records._store_exchange_rate_default()
        for pay in records.filtered(lambda p: p.discount_type == "percent"):
            computed = pay._discount_vnd()
            if abs((pay.amount_discount or 0.0) - computed) > 0.5:
                super(QsVendorPayment, pay).write({"amount_discount": computed})
        return records

    def write(self, vals):
        res = super().write(vals)
        if any(k in vals for k in ("currency_id", "exchange_rate")):
            self._store_exchange_rate_default()
        if {"discount_type", "discount_percent", "line_ids"} & set(vals):
            for pay in self.filtered(lambda p: p.discount_type == "percent"):
                computed = pay._discount_vnd()
                if abs((pay.amount_discount or 0.0) - computed) > 0.5:
                    super(QsVendorPayment, pay).write({"amount_discount": computed})
        return res

    def action_load_pending_orders(self):
        """Reload Ordered / not-yet-paid lines for this brand onto the payment."""
        self.ensure_one()
        if self.state != "draft":
            raise UserError(_("Only draft payments can load pending orders."))
        if not self.vendor_id:
            raise UserError(_("Select a Vendor / Brand first."))
        candidates = self._pending_order_lines_for_vendor()
        # Also keep lines already on this payment (in case vendor_paid flipped)
        keep = self.line_ids.mapped("order_line_id")
        lines = (candidates | keep).sorted(key=lambda l: (l.order_id.name or "", l.id))
        self.line_ids = self._allocation_commands_from_lines(lines)
        return True

    def action_open_select_orders(self):
        """Open the 'Select Orders' wizard — same brand, not yet ordered/paid."""
        self.ensure_one()
        if not self.vendor_id:
            raise UserError(_("Select a Vendor / Brand first."))
        # Persist draft first so wizard has a real payment id
        if not self.id:
            raise UserError(_("Save the payment (or pick Vendor so lines load), then try again."))
        Wizard = self.env["qs.select.orders.wizard"]
        line_cmds = Wizard._prepare_line_commands(self, clear=False)
        wizard = Wizard.create(
            {
                "payment_id": self.id,
                "line_ids": line_cmds,
            }
        )
        return {
            "type": "ir.actions.act_window",
            "name": _("Select Orders — %s (not yet ordered)") % self.vendor_id.name,
            "res_model": "qs.select.orders.wizard",
            "res_id": wizard.id,
            "view_mode": "form",
            "views": [(False, "form")],
            "target": "new",
            "context": {"form_view_initial_mode": "edit"},
        }

    def action_allocate(self, order_line_ids):
        """Attach order lines; user then types Cost (VND) on each."""
        self.ensure_one()
        lines = self.env["qs.preorder.line"].browse(order_line_ids)
        if not lines:
            raise UserError(
                _("Select at least one order line to allocate this payment to.")
            )
        # Keep existing VND costs when re-selecting the same lines
        existing = {
            pl.order_line_id.id: pl.cost_vnd
            for pl in self.line_ids
            if pl.order_line_id
        }
        self.line_ids.unlink()
        vals_list = [
            {
                "payment_id": self.id,
                "order_line_id": line.id,
                "cost_vnd": existing.get(line.id, 0.0),
            }
            for line in lines
        ]
        self.env["qs.vendor.payment.line"].create(vals_list)
        return True

    def action_confirm(self):
        """Confirm payment → linked pre-orders move to Vendor Ordered automatically."""
        for pay in self:
            if pay.state == "confirmed":
                continue
            if not pay.line_ids:
                raise UserError(_("Select at least one order line before confirming."))
            if any((pl.cost_vnd or 0.0) <= 0 for pl in pay.line_ids):
                raise UserError(
                    _("Enter Cost (VND) on every line before confirming.")
                )
            pay.state = "confirmed"
            pay._apply_vendor_ordered_to_orders()
        return True

    def action_reset_draft(self):
        """Reset payment to draft and move linked orders Vendor Ordered → Ordered."""
        for pay in self:
            if pay.state != "confirmed":
                continue
            orders = pay.line_ids.mapped("order_line_id.order_id")
            pay.state = "draft"
            # Only revert orders that have no other confirmed vendor payment left
            for order in orders.filtered(lambda o: o.state == "vendor_ordered"):
                still_confirmed = order.line_ids.mapped("vendor_payment_line_ids").filtered(
                    lambda pl: pl.payment_id.state == "confirmed"
                )
                if not still_confirmed:
                    order.with_context(
                        qs_skip_telegram=True, qs_allow_backward=True
                    ).action_reset_to_ordered()
        return True

    def action_send_telegram(self):
        """One Vendor Payment message only (no separate customer-order alert)."""
        self.ensure_one()
        if not self.line_ids:
            raise UserError(_("Select order lines first."))
        svc = self.env["queen_style.telegram_service"]
        if not svc.is_enabled():
            raise UserError(
                _("Telegram is disabled. Enable it in Configuration → Telegram.")
            )
        if not svc._chat_for("vendor"):
            raise UserError(
                _(
                    "Set ② Vendor Orders Group chat ID in Configuration → Telegram.\n"
                    "Vendor Payment is not sent to the pre-order group."
                )
            )
        if not svc.send_vendor_payment(self):
            raise UserError(_("Telegram message could not be sent. Check bot token and vendor group."))
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Telegram"),
                "message": _("Vendor Payment sent (%s).") % self.name,
                "type": "success",
                "sticky": False,
            },
        }

    def _apply_vendor_ordered_to_orders(self):
        """Orders → Vendor Ordered only when every dress is paid; one VP Telegram."""
        self.ensure_one()
        paid_lines = self.line_ids.mapped("order_line_id")
        # Invalidate so vendor_paid sees this confirmed payment's lines
        paid_lines.invalidate_recordset(["vendor_paid"])
        orders = paid_lines.mapped("order_id").filtered(lambda o: o.state == "ordered")
        fully_paid = orders.filtered(
            lambda o: o.line_ids and all(o.line_ids.mapped("vendor_paid"))
        )
        if fully_paid:
            # Skip per-order VENDOR PURCHASED — payment summary is enough.
            fully_paid.with_context(qs_skip_telegram=True).action_vendor_ordered()
        svc = self.env["queen_style.telegram_service"]
        svc.send_vendor_payment(self)
