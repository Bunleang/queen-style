# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

# Map free-text / dropdown name → Selection code
METHOD_NAME_TO_CODE = {
    "cash": "cash",
    "aba": "aba",
    "aba bank": "aba",
    "wing": "wing",
    "truemoney": "truemoney",
    "true money": "truemoney",
    "acleda": "acleda",
    "other": "other",
}


class QsCustomerPayment(models.Model):
    """Deposit / balance / refund from the customer (Section 5.2, 6.5)."""

    _name = "qs.customer.payment"
    _inherit = ["qs.currency.mixin"]
    _description = "Queen Style Customer Payment"
    _order = "date desc, id desc"

    order_id = fields.Many2one("qs.preorder", required=True, ondelete="cascade", index=True)
    date = fields.Datetime(default=fields.Datetime.now, required=True)
    payment_type = fields.Selection(
        [("deposit", "Deposit"), ("balance", "Balance"), ("refund", "Refund")],
        default="deposit",
        required=True,
    )
    usd_currency_id = fields.Many2one(
        "res.currency",
        compute="_compute_usd_currency_id",
        string="USD",
    )
    amount = fields.Monetary(required=True, currency_field="currency_id")
    amount_usd = fields.Monetary(
        compute="_compute_amount_usd",
        store=True,
        string="Amount (USD)",
        currency_field="usd_currency_id",
    )
    method = fields.Selection(
        [
            ("cash", "Cash"),
            ("aba", "ABA Bank"),
            ("wing", "Wing"),
            ("truemoney", "TrueMoney"),
            ("acleda", "ACLEDA"),
            ("other", "Other"),
        ],
        default="cash",
        required=True,
    )
    # Custom label e.g. "ABA 2" when method=other (or override display)
    method_label = fields.Char(string="Method label")
    receipt_image = fields.Image(string="Receipt Photo")
    note = fields.Char(string="Reference / Note")
    credit_id = fields.Many2one(
        "qs.customer.credit",
        string="From store credit",
        ondelete="set null",
        copy=False,
        help="Filled when this payment came from an exchange credit hold.",
    )
    user_id = fields.Many2one("res.users", default=lambda self: self.env.user)

    _sql_constraints = [
        ("amount_positive", "CHECK(amount > 0)", "Payment amount must be greater than zero."),
    ]

    @api.model
    def parse_method_name(self, name):
        """Return (selection_code, display_label) from dropdown / typed name."""
        label = (name or "").strip() or "Cash"
        code = METHOD_NAME_TO_CODE.get(label.lower())
        if code:
            # Canonical selection label
            labels = dict(self._fields["method"].selection)
            return code, labels.get(code, label)
        return "other", label

    def get_method_label(self):
        self.ensure_one()
        if (self.method_label or "").strip():
            return self.method_label.strip()
        return dict(self._fields["method"].selection).get(self.method, self.method or "Cash")

    def _compute_usd_currency_id(self):
        usd = self.env.ref("base.USD", raise_if_not_found=False)
        for pay in self:
            pay.usd_currency_id = usd

    @api.depends("amount", "currency_id", "exchange_rate")
    def _compute_amount_usd(self):
        for pay in self:
            pay.amount_usd = pay._compute_amount_usd_value(pay.amount)

    @api.constrains("exchange_rate")
    def _check_rate_positive(self):
        for pay in self:
            if pay.exchange_rate <= 0:
                raise ValidationError(_("Exchange rate must be greater than zero."))

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        records._store_exchange_rate_default()
        records._warn_deposit_exceeds_total()
        return records

    def unlink(self):
        """If balance came from store credit, put that amount back on the hold."""
        restore = {}
        for pay in self:
            if pay.credit_id and pay.payment_type == "balance":
                amt = round(pay.amount_usd or pay.amount or 0.0, 2)
                if amt > 0:
                    restore[pay.credit_id] = restore.get(pay.credit_id, 0.0) + amt
        res = super().unlink()
        for credit, amt in restore.items():
            if not credit.exists():
                continue
            used = round(max(0.0, (credit.amount_used or 0.0) - amt), 2)
            credit.write({"amount_used": used})
            credit._sync_state()
        return res

    def _warn_deposit_exceeds_total(self):
        """Rule 4 (Section 9): warn (do not block) if deposit exceeds total."""
        for pay in self:
            order = pay.order_id
            if pay.payment_type == "deposit" and order.deposit_total > order.total:
                order.message_post(
                    body=_("Warning: deposit total (%.2f) exceeds order total (%.2f).")
                    % (order.deposit_total, order.total)
                )
