# -*- coding: utf-8 -*-
from odoo import api, fields, models


class QsRegisterPaymentWizard(models.TransientModel):
    """Quick wizard opened by the 'Register Payment' button (Section 5.1)."""

    _name = "qs.register.payment.wizard"
    _description = "Queen Style Register Payment Wizard"

    order_id = fields.Many2one("qs.preorder", required=True)
    payment_type = fields.Selection(
        [("deposit", "Deposit"), ("balance", "Balance"), ("refund", "Refund")],
        default="deposit",
        required=True,
    )
    currency_id = fields.Many2one(
        "res.currency", required=True, default=lambda self: self.env.ref("base.USD")
    )
    amount = fields.Monetary(required=True, currency_field="currency_id")
    exchange_rate = fields.Float(default=1.0, digits=(16, 0))
    method_id = fields.Many2one(
        "qs.payment.method",
        string="Method",
        required=True,
        default=lambda self: self.env["qs.payment.method"].search([], limit=1),
    )
    receipt_image = fields.Image()
    note = fields.Char()

    @api.onchange("currency_id")
    def _onchange_currency_id(self):
        for wiz in self:
            if wiz.currency_id and wiz.currency_id.name == "USD":
                wiz.exchange_rate = 1.0
            elif wiz.currency_id:
                wiz.exchange_rate = self.env["qs.exchange.rate.default"].get_default_rate(
                    wiz.currency_id.id
                )

    def action_confirm(self):
        self.ensure_one()
        self.env["qs.customer.payment"].create(
            {
                "order_id": self.order_id.id,
                "payment_type": self.payment_type,
                "currency_id": self.currency_id.id,
                "amount": self.amount,
                "exchange_rate": self.exchange_rate,
                "method": self.method_id.name if self.method_id else "Cash",
                "receipt_image": self.receipt_image,
                "note": self.note,
            }
        )
        return {"type": "ir.actions.act_window_close"}
