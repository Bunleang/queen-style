# -*- coding: utf-8 -*-
"""Store credit / exchange hold — money kept for another dress (e.g. 1 month)."""
from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError


class QsCustomerCredit(models.Model):
    _name = "qs.customer.credit"
    _description = "Queen Style Customer Credit Hold"
    _order = "expiry_date asc, id desc"
    _inherit = ["mail.thread"]

    name = fields.Char(required=True, copy=False, default="New", tracking=True)
    partner_id = fields.Many2one(
        "res.partner",
        string="Customer",
        required=True,
        index=True,
        tracking=True,
        ondelete="restrict",
    )
    date = fields.Datetime(
        string="Created at",
        default=fields.Datetime.now,
        required=True,
        tracking=True,
    )
    hold_days = fields.Integer(
        string="Hold days",
        default=lambda self: self._default_hold_days(),
        required=True,
        help="How long we hold this credit for exchange (default 30 days).",
    )
    expiry_date = fields.Date(
        string="Hold until",
        required=True,
        index=True,
        tracking=True,
    )
    amount = fields.Float(
        string="Credit ($)",
        required=True,
        digits=(16, 2),
        tracking=True,
    )
    amount_used = fields.Float(
        string="Used ($)",
        digits=(16, 2),
        default=0.0,
        tracking=True,
    )
    amount_left = fields.Float(
        string="Left ($)",
        compute="_compute_amount_left",
        store=True,
        digits=(16, 2),
    )
    state = fields.Selection(
        [
            ("open", "Open"),
            ("partial", "Part used"),
            ("used", "Used"),
            ("expired", "Expired"),
            ("cancelled", "Cancelled"),
        ],
        default="open",
        required=True,
        tracking=True,
        index=True,
    )
    source_order_id = fields.Many2one(
        "qs.preorder", string="From order", ondelete="set null", index=True
    )
    return_case_id = fields.Many2one(
        "qs.return.case", string="Return case", ondelete="set null", copy=False
    )
    apply_order_id = fields.Many2one(
        "qs.preorder",
        string="Last used on order",
        ondelete="set null",
        copy=False,
    )
    payment_ids = fields.One2many(
        "qs.customer.payment", "credit_id", string="Applied payments"
    )
    note = fields.Char()
    user_id = fields.Many2one("res.users", default=lambda self: self.env.user)
    days_left = fields.Integer(
        compute="_compute_days_left", store=True, string="Days left"
    )
    is_expiring_soon = fields.Boolean(compute="_compute_days_left", store=True)

    _sql_constraints = [
        ("amount_positive", "CHECK(amount > 0)", "Credit amount must be greater than zero."),
        (
            "amount_used_nonneg",
            "CHECK(amount_used >= 0)",
            "Used amount cannot be negative.",
        ),
    ]

    @api.model
    def _default_hold_days(self):
        raw = (
            self.env["ir.config_parameter"]
            .sudo()
            .get_param("queen_style.credit_hold_days", "30")
        )
        try:
            return max(1, int(float(raw or 30)))
        except (TypeError, ValueError):
            return 30

    @api.model
    def _default_expiry(self, hold_days=None):
        days = hold_days if hold_days is not None else self._default_hold_days()
        return fields.Date.context_today(self) + relativedelta(days=int(days))

    @api.depends("amount", "amount_used")
    def _compute_amount_left(self):
        for rec in self:
            rec.amount_left = round(max(0.0, (rec.amount or 0.0) - (rec.amount_used or 0.0)), 2)

    @api.depends("expiry_date", "state", "amount_left")
    def _compute_days_left(self):
        today = fields.Date.context_today(self)
        for rec in self:
            if rec.state in ("used", "cancelled", "expired") or not rec.expiry_date:
                rec.days_left = 0
                rec.is_expiring_soon = False
                continue
            left = (rec.expiry_date - today).days
            rec.days_left = left
            rec.is_expiring_soon = bool(
                rec.state in ("open", "partial")
                and 0 <= left <= 7
                and (rec.amount_left or 0) > 0
            )

    @api.onchange("hold_days", "date")
    def _onchange_hold_days(self):
        if self.hold_days:
            base = fields.Date.context_today(self)
            self.expiry_date = base + relativedelta(days=int(self.hold_days))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("name", "New") == "New":
                vals["name"] = (
                    self.env["ir.sequence"].next_by_code("qs.customer.credit") or "CR-NEW"
                )
            if not vals.get("expiry_date"):
                days = vals.get("hold_days") or self._default_hold_days()
                vals["hold_days"] = days
                vals["expiry_date"] = self._default_expiry(days)
        return super().create(vals_list)

    def get_kiosk_when(self):
        self.ensure_one()
        return self.env["qs.preorder"]._qs_format_datetime_ampm(self.date) or "—"

    def get_kiosk_expiry(self):
        self.ensure_one()
        if not self.expiry_date:
            return "—"
        return self.expiry_date.strftime("%d/%m/%Y")

    def get_state_label(self):
        self.ensure_one()
        return dict(self._fields["state"].selection).get(self.state, self.state)

    def _sync_state(self):
        today = fields.Date.context_today(self)
        for rec in self:
            if rec.state == "cancelled":
                continue
            if (rec.amount_left or 0) <= 0.001:
                rec.state = "used"
            elif rec.expiry_date and rec.expiry_date < today:
                rec.state = "expired"
            elif (rec.amount_used or 0) > 0.001:
                rec.state = "partial"
            else:
                rec.state = "open"

    @api.model
    def cron_expire_credits(self):
        """Mark open/partial credits past hold-until as expired."""
        today = fields.Date.context_today(self)
        stale = self.search(
            [
                ("state", "in", ("open", "partial")),
                ("expiry_date", "<", today),
                ("amount_left", ">", 0),
            ]
        )
        stale.write({"state": "expired"})
        return True

    @api.model
    def create_from_return(self, order, return_case, amount, hold_days=None, note=""):
        """Create an exchange hold when customer keeps money for another dress."""
        order.ensure_one()
        try:
            amt = round(max(0.0, float(amount or 0.0)), 2)
        except (TypeError, ValueError) as exc:
            raise UserError(_("Invalid credit amount.")) from exc
        if amt <= 0:
            raise UserError(_("Credit amount must be greater than zero."))
        days = hold_days if hold_days is not None else self._default_hold_days()
        try:
            days = max(1, int(days))
        except (TypeError, ValueError):
            days = self._default_hold_days()
        return self.create(
            {
                "partner_id": order.partner_id.id,
                "amount": amt,
                "hold_days": days,
                "expiry_date": self._default_expiry(days),
                "source_order_id": order.id,
                "return_case_id": return_case.id if return_case else False,
                "note": note
                or _("Exchange hold from %s · %s days") % (order.name, days),
                "state": "open",
                "date": fields.Datetime.now(),
            }
        )

    def action_cancel(self):
        for rec in self:
            if rec.amount_used > 0.001:
                raise UserError(
                    _("Cannot cancel %s — already used %.2f$.")
                    % (rec.name, rec.amount_used)
                )
            rec.state = "cancelled"
        return True

    def action_apply_to_order(self, order, amount=None):
        """Use this credit on an order (creates a balance payment)."""
        self.ensure_one()
        order.ensure_one()
        self._sync_state()
        if self.state not in ("open", "partial"):
            raise UserError(_("%s is %s — cannot use.") % (self.name, self.state))
        if self.partner_id != order.partner_id:
            raise UserError(_("Credit belongs to a different customer."))
        if self.expiry_date and self.expiry_date < fields.Date.context_today(self):
            self.state = "expired"
            raise UserError(
                _("Credit %s expired on %s.") % (self.name, self.expiry_date)
            )

        left = round(self.amount_left or 0.0, 2)
        if amount is None or amount == "":
            # Default: cover due, capped by credit left
            due = round(order.amount_due or 0.0, 2)
            use = min(left, due) if due > 0.001 else left
        else:
            try:
                use = round(max(0.0, float(amount)), 2)
            except (TypeError, ValueError) as exc:
                raise UserError(_("Invalid apply amount.")) from exc
        if use <= 0:
            raise UserError(_("Enter an amount to apply from this credit."))
        if use > left + 0.001:
            raise UserError(
                _("Only %.2f$ left on %s.") % (left, self.name)
            )

        Payment = self.env["qs.customer.payment"]
        pay = Payment.create(
            {
                "order_id": order.id,
                "payment_type": "balance",
                "amount": use,
                "method": "other",
                "method_label": _("Store credit · %s") % self.name,
                "note": _("Applied from credit hold %s") % self.name,
                "credit_id": self.id,
                "user_id": self.env.user.id,
            }
        )
        self.write(
            {
                "amount_used": round((self.amount_used or 0.0) + use, 2),
                "apply_order_id": order.id,
            }
        )
        self._sync_state()
        order.message_post(
            body=_("Store credit %s applied: %.2f$ (left %.2f$).")
            % (self.name, use, self.amount_left)
        )
        return pay
