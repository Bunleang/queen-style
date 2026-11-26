# -*- coding: utf-8 -*-
"""Receive dresses from Vietnam via Khai Nam → creates expense + marks Arrived."""
from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError


class QsKhaiNamReceive(models.Model):
    """Select vendor-ordered dresses that arrived with Khai Nam; submit shipping expense."""

    _name = "qs.khai.nam.receive"
    _inherit = ["qs.currency.mixin", "mail.thread"]
    _description = "Khai Nam Receive (Arrived)"
    _order = "date desc, id desc"

    name = fields.Char(default="New", readonly=True, copy=False)
    date = fields.Date(default=fields.Date.context_today, required=True)
    vendor_id = fields.Many2one(
        "qs.vendor",
        string="Brand (optional filter)",
        help="Optional — filter Select Orders by brand.",
    )
    currency_id = fields.Many2one(
        "res.currency",
        required=True,
        default=lambda self: self.env.ref("base.USD", raise_if_not_found=False),
    )
    usd_currency_id = fields.Many2one(
        "res.currency",
        compute="_compute_usd_currency_id",
        string="USD",
    )
    amount = fields.Monetary(
        string="Khai Nam Fee",
        currency_field="currency_id",
        required=True,
        help="Shipping fee paid to Khai Nam for this batch.",
    )
    amount_usd = fields.Monetary(
        compute="_compute_amount_usd",
        store=True,
        currency_field="usd_currency_id",
        string="Fee (USD)",
    )
    dress_count = fields.Integer(compute="_compute_dress_count", store=True)
    line_ids = fields.One2many(
        "qs.khai.nam.receive.line", "receive_id", string="Dresses"
    )
    selected_order_line_ids = fields.Many2many(
        "qs.preorder.line",
        compute="_compute_selected_order_line_ids",
    )
    expense_id = fields.Many2one("qs.expense", string="Expense", readonly=True, copy=False)
    note = fields.Text()
    attachment = fields.Binary(string="Proof")
    attachment_filename = fields.Char()
    state = fields.Selection(
        [("draft", "Draft"), ("confirmed", "Confirmed")],
        default="draft",
        tracking=True,
    )

    _sql_constraints = [
        ("amount_non_negative", "CHECK(amount >= 0)", "Fee cannot be negative."),
    ]

    def _compute_usd_currency_id(self):
        usd = self.env.ref("base.USD", raise_if_not_found=False)
        for rec in self:
            rec.usd_currency_id = usd

    @api.depends("amount", "currency_id", "exchange_rate")
    def _compute_amount_usd(self):
        for rec in self:
            rec.amount_usd = rec._compute_amount_usd_value(rec.amount or 0.0)

    @api.depends("line_ids.qty")
    def _compute_dress_count(self):
        for rec in self:
            rec.dress_count = int(sum(rec.line_ids.mapped("qty")) or 0)

    @api.depends("line_ids.order_line_id")
    def _compute_selected_order_line_ids(self):
        for rec in self:
            rec.selected_order_line_ids = rec.line_ids.mapped("order_line_id")

    @api.onchange("currency_id")
    def _onchange_qs_currency_id(self):
        super(QsKhaiNamReceive, self)._onchange_qs_currency_id()

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("name", "New") == "New":
                vals["name"] = (
                    self.env["ir.sequence"].next_by_code("qs.khai.nam.receive") or "New"
                )
        records = super().create(vals_list)
        records._store_exchange_rate_default()
        return records

    def write(self, vals):
        res = super().write(vals)
        if any(k in vals for k in ("currency_id", "exchange_rate")):
            self._store_exchange_rate_default()
        return res

    def action_open_select_orders(self):
        self.ensure_one()
        Wizard = self.env["qs.khai.nam.select.wizard"]
        wizard = Wizard.create(
            {
                "receive_id": self.id,
                "line_ids": Wizard._prepare_line_commands(self, clear=False),
            }
        )
        return {
            "type": "ir.actions.act_window",
            "name": _("Select dresses — Vendor Ordered (not yet arrived)"),
            "res_model": "qs.khai.nam.select.wizard",
            "res_id": wizard.id,
            "view_mode": "form",
            "views": [(False, "form")],
            "target": "new",
        }

    def action_set_lines(self, order_line_ids):
        self.ensure_one()
        lines = self.env["qs.preorder.line"].browse(order_line_ids)
        self.line_ids.unlink()
        self.env["qs.khai.nam.receive.line"].create(
            [{"receive_id": self.id, "order_line_id": line.id} for line in lines]
        )
        return True

    def action_confirm(self):
        Cat = self.env.ref("queen_style.expense_cat_shipping", raise_if_not_found=False)
        if not Cat:
            raise UserError(_("Khai Nam expense category is missing. Upgrade the module."))
        for rec in self:
            if rec.state == "confirmed":
                continue
            if not rec.line_ids:
                raise UserError(_("Select at least one dress before confirming."))
            dress_lines = rec.line_ids.mapped("order_line_id")
            orders = dress_lines.mapped("order_id")
            # Allow Ordered when selected dresses are already vendor-paid
            # (other brands on the same order may still be unpaid).
            bad = orders.filtered(
                lambda o: o.state not in ("ordered", "vendor_ordered", "shipping")
            )
            if bad:
                raise UserError(
                    _(
                        "Only Ordered / Vendor Ordered / Shipping orders can be marked Arrived.\n"
                        "Check: %s"
                    )
                    % ", ".join(bad.mapped("name"))
                )
            unpaid_pick = dress_lines.filtered(lambda l: not l.vendor_paid)
            if unpaid_pick:
                raise UserError(
                    _(
                        "Selected dresses must already be on a confirmed Vendor Payment.\n"
                        "Not paid yet: %s"
                    )
                    % ", ".join(
                        "%s · %s" % (l.order_id.name, l.brand_id.name or "?")
                        for l in unpaid_pick
                    )
                )
            # Expense create also marks Arrived for shipping category.
            expense = self.env["qs.expense"].with_context(
                qs_skip_telegram=True
            ).create(
                {
                    "name": _("Khai Nam · %s") % rec.name,
                    "date": rec.date,
                    "category_id": Cat.id,
                    "currency_id": rec.currency_id.id,
                    "amount": rec.amount,
                    "exchange_rate": rec.exchange_rate,
                    "order_line_ids": [(6, 0, dress_lines.ids)],
                    "order_ids": [(6, 0, orders.ids)],
                    "note": rec.note or "",
                    "attachment": rec.attachment,
                    "attachment_filename": rec.attachment_filename,
                }
            )
            rec.write({"expense_id": expense.id, "state": "confirmed"})
            # Ensure Arrived (expense may have done it; keep telegram once here)
            for order in orders:
                if order.state in ("ordered", "vendor_ordered", "shipping"):
                    order.with_context(qs_allow_backward=True)._change_state("arrived")
                elif order.state != "arrived":
                    continue
        return True

    def action_reset_draft(self):
        for rec in self:
            if rec.state != "confirmed":
                continue
            orders = rec.line_ids.mapped("order_line_id.order_id").filtered(
                lambda o: o.state == "arrived"
            )
            # Only revert if no other confirmed Khai Nam receive still covers them
            for order in orders:
                other = order.line_ids.mapped("khai_nam_line_ids").filtered(
                    lambda l: l.receive_id.state == "confirmed" and l.receive_id != rec
                )
                if not other:
                    order.with_context(
                        qs_skip_telegram=True, qs_allow_backward=True
                    )._change_state("vendor_ordered")
            if rec.expense_id:
                rec.expense_id.unlink()
            rec.state = "draft"
        return True


class QsKhaiNamReceiveLine(models.Model):
    _name = "qs.khai.nam.receive.line"
    _description = "Khai Nam Receive Line"

    receive_id = fields.Many2one(
        "qs.khai.nam.receive", required=True, ondelete="cascade"
    )
    order_line_id = fields.Many2one(
        "qs.preorder.line", required=True, ondelete="cascade", string="Order Line"
    )
    order_id = fields.Many2one(related="order_line_id.order_id", store=True)
    customer_id = fields.Many2one(related="order_line_id.customer_id", store=True)
    brand_id = fields.Many2one(related="order_line_id.brand_id", store=True)
    size = fields.Selection(related="order_line_id.size", store=True)
    qty = fields.Integer(related="order_line_id.qty")
    manual_price = fields.Float(related="order_line_id.manual_price", string="Sell $")


class QsKhaiNamSelectWizard(models.TransientModel):
    _name = "qs.khai.nam.select.wizard"
    _description = "Select dresses for Khai Nam receive"

    receive_id = fields.Many2one("qs.khai.nam.receive", required=True)
    vendor_id = fields.Many2one(related="receive_id.vendor_id")
    line_ids = fields.One2many("qs.khai.nam.select.wizard.line", "wizard_id")

    @api.model
    def _candidate_lines(self, receive):
        already = receive.line_ids.mapped("order_line_id").ids
        # Also exclude lines already on any confirmed Khai Nam receive
        taken = (
            self.env["qs.khai.nam.receive.line"]
            .search([("receive_id.state", "=", "confirmed")])
            .mapped("order_line_id")
            .ids
        )
        # Paid-to-vendor dresses count even if order still Ordered
        # (other brands on same order unpaid).
        domain = [
            "|",
            ("vendor_paid", "=", True),
            ("order_id.state", "in", ("vendor_ordered", "shipping")),
            ("id", "not in", already + taken),
        ]
        if receive.vendor_id:
            domain.append(("brand_id", "=", receive.vendor_id.id))
        return self.env["qs.preorder.line"].search(
            domain, order="order_id desc, id asc", limit=300
        )

    @api.model
    def _prepare_line_commands(self, receive, clear=True):
        lines = self._candidate_lines(receive)
        cmds = [(0, 0, {"order_line_id": l.id, "selected": False}) for l in lines]
        return ([(5, 0, 0)] + cmds) if clear else cmds

    def action_add(self):
        self.ensure_one()
        selected = self.line_ids.filtered("selected").mapped("order_line_id")
        if not selected:
            raise UserError(_("Tick at least one dress."))
        # Merge with already selected
        ids = list(set(self.receive_id.line_ids.mapped("order_line_id").ids + selected.ids))
        self.receive_id.action_set_lines(ids)
        return {"type": "ir.actions.act_window_close"}


class QsKhaiNamSelectWizardLine(models.TransientModel):
    _name = "qs.khai.nam.select.wizard.line"
    _description = "Khai Nam select wizard line"

    wizard_id = fields.Many2one(
        "qs.khai.nam.select.wizard", required=True, ondelete="cascade"
    )
    order_line_id = fields.Many2one("qs.preorder.line", required=True)
    order_id = fields.Many2one(related="order_line_id.order_id")
    customer_id = fields.Many2one(related="order_line_id.customer_id")
    brand_id = fields.Many2one(related="order_line_id.brand_id")
    size = fields.Selection(related="order_line_id.size")
    qty = fields.Integer(related="order_line_id.qty")
    manual_price = fields.Float(related="order_line_id.manual_price", string="Price $")
    selected = fields.Boolean(string="Select")
