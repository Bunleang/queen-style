# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError


class QsSelectOrdersWizard(models.TransientModel):
    """Pick order lines for this vendor that are not yet ordered/paid."""

    _name = "qs.select.orders.wizard"
    _description = "Queen Style Select Orders Wizard"

    payment_id = fields.Many2one("qs.vendor.payment", required=True)
    vendor_id = fields.Many2one(related="payment_id.vendor_id", string="Vendor / Brand")
    line_ids = fields.One2many(
        "qs.select.orders.wizard.line", "wizard_id", string="Order Lines"
    )

    @api.model
    def _candidate_order_lines(self, payment):
        if not payment or not payment.vendor_id:
            return self.env["qs.preorder.line"]
        already = payment.line_ids.mapped("order_line_id").ids
        domain = self.env["qs.preorder.line"]._domain_not_yet_vendor_ordered(
            payment.vendor_id.id,
            exclude_line_ids=already,
        )
        return self.env["qs.preorder.line"].search(
            domain, order="order_id desc, id asc", limit=200
        )

    @api.model
    def _prepare_line_commands(self, payment, clear=True):
        """Build One2many commands. Use clear=False on create/default_get."""
        lines = self._candidate_order_lines(payment)
        # Default selected so Allocate can take today's pending batch quickly
        commands = [(0, 0, {"order_line_id": line.id, "selected": True}) for line in lines]
        if clear:
            return [(5, 0, 0)] + commands
        return commands

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        payment_id = res.get("payment_id") or self.env.context.get("default_payment_id")
        if payment_id and "line_ids" in (fields_list or res.keys() or ["line_ids"]):
            payment = self.env["qs.vendor.payment"].browse(payment_id)
            res["line_ids"] = self._prepare_line_commands(payment, clear=False)
        return res

    @api.onchange("payment_id")
    def _onchange_payment_id(self):
        for wiz in self:
            wiz.line_ids = self._prepare_line_commands(wiz.payment_id, clear=True)

    def action_allocate(self):
        self.ensure_one()
        if not self.payment_id.vendor_id:
            raise UserError(_("Select a Vendor / Brand on the payment first."))
        selected = self.line_ids.filtered("selected").mapped("order_line_id")
        if not selected:
            raise UserError(_("Tick at least one order line."))
        bad = selected.filtered(
            lambda l: l.brand_id != self.payment_id.vendor_id or l.vendor_paid
        )
        if bad:
            raise UserError(
                _(
                    "Some lines are already paid or belong to another brand. "
                    "Refresh and try again."
                )
            )
        self.payment_id.action_allocate(selected.ids)
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Orders selected"),
                "message": _(
                    "Type Cost (VND) on each line, enter Vendor Discount if any, "
                    "then check exchange rate and Transfer Fee ($)."
                ),
                "type": "success",
                "sticky": False,
                "next": {"type": "ir.actions.act_window_close"},
            },
        }


class QsSelectOrdersWizardLine(models.TransientModel):
    _name = "qs.select.orders.wizard.line"
    _description = "Queen Style Select Orders Wizard Line"

    wizard_id = fields.Many2one(
        "qs.select.orders.wizard", required=True, ondelete="cascade"
    )
    order_line_id = fields.Many2one("qs.preorder.line", required=True)
    order_id = fields.Many2one(related="order_line_id.order_id", string="Order")
    order_date = fields.Datetime(
        related="order_line_id.order_id.order_date",
        string="Order Date & Time",
        readonly=True,
    )
    customer_id = fields.Many2one(
        related="order_line_id.customer_id", string="Customer"
    )
    brand_id = fields.Many2one(related="order_line_id.brand_id", string="Brand")
    size = fields.Selection(related="order_line_id.size", string="Size")
    qty = fields.Integer(related="order_line_id.qty", string="Qty")
    manual_price = fields.Float(
        related="order_line_id.manual_price", string="Price (USD)"
    )
    subtotal = fields.Float(related="order_line_id.subtotal", string="Subtotal")
    selected = fields.Boolean(string="Select")
