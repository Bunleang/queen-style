# -*- coding: utf-8 -*-
from odoo import api, fields, models


class QsVendorPaymentLine(models.Model):
    """One order line on a vendor payment — cost typed in VND."""

    _name = "qs.vendor.payment.line"
    _description = "Queen Style Vendor Payment Allocation"

    payment_id = fields.Many2one("qs.vendor.payment", required=True, ondelete="cascade")
    payment_vendor_id = fields.Many2one(
        related="payment_id.vendor_id",
        string="Payment Vendor",
        store=True,
        readonly=True,
    )
    currency_id = fields.Many2one(
        related="payment_id.currency_id",
        string="Currency",
        store=True,
        readonly=True,
    )
    usd_currency_id = fields.Many2one(
        related="payment_id.usd_currency_id",
        string="USD",
        readonly=True,
    )
    order_line_id = fields.Many2one(
        "qs.preorder.line",
        required=True,
        ondelete="cascade",
        string="Order Line",
    )
    order_id = fields.Many2one(
        "qs.preorder", related="order_line_id.order_id", store=True, string="Order"
    )
    order_date = fields.Datetime(
        related="order_line_id.order_id.order_date",
        string="Order Date & Time",
        store=True,
        readonly=True,
    )
    customer_id = fields.Many2one(
        related="order_line_id.customer_id", string="Customer", store=True, readonly=True
    )
    brand_id = fields.Many2one(
        related="order_line_id.brand_id", string="Brand", store=True, readonly=True
    )
    size = fields.Selection(
        related="order_line_id.size", string="Size", store=True, readonly=True
    )
    qty = fields.Integer(related="order_line_id.qty", string="Qty", readonly=True)
    manual_price = fields.Float(
        related="order_line_id.manual_price",
        string="Sell $",
        readonly=True,
    )
    cost_vnd = fields.Monetary(
        string="Cost (VND)",
        currency_field="currency_id",
        required=True,
        default=0.0,
        help="Vendor cost for this dress in VND — type manually.",
    )
    goods_usd = fields.Monetary(
        string="Goods (USD)",
        currency_field="usd_currency_id",
        compute="_compute_cost_usd",
        store=True,
        help="Share of net VND converted to USD (after discount/shipping).",
    )
    fee_usd = fields.Monetary(
        string="Transfer Fee (USD)",
        currency_field="usd_currency_id",
        compute="_compute_cost_usd",
        store=True,
        help="Equal share of the vendor payment transfer fee.",
    )
    cost_usd = fields.Monetary(
        string="Cost (USD)",
        currency_field="usd_currency_id",
        compute="_compute_cost_usd",
        store=True,
        help="Goods (USD) + Transfer Fee share.",
    )

    _sql_constraints = [
        ("cost_vnd_non_negative", "CHECK(cost_vnd >= 0)", "Cost (VND) cannot be negative."),
    ]

    @api.depends(
        "cost_vnd",
        "payment_id.discount_type",
        "payment_id.discount_percent",
        "payment_id.amount_discount",
        "payment_id.amount_shipping",
        "payment_id.amount_fee",
        "payment_id.exchange_rate",
        "payment_id.currency_id",
        "payment_id.line_ids.cost_vnd",
    )
    def _compute_cost_usd(self):
        # Group by payment so fee/discount/shipping shares stay consistent.
        payments = self.mapped("payment_id")
        for pay in payments:
            lines = pay.line_ids
            if not lines:
                continue
            subtotal = sum(lines.mapped("cost_vnd")) or 0.0
            discount = pay._discount_vnd() if pay else 0.0
            shipping = max(pay.amount_shipping or 0.0, 0.0)
            net = subtotal - discount + shipping
            rate = pay.exchange_rate or 1.0
            if not pay.currency_id or pay.currency_id.name == "USD":
                goods_usd_total = round(net, 2)
            else:
                goods_usd_total = round(net / rate, 2) if rate else 0.0
            fee = pay.amount_fee or 0.0
            n = len(lines)
            allocated_goods = 0.0
            allocated_fee = 0.0
            line_list = list(lines)
            for i, line in enumerate(line_list):
                if i == n - 1:
                    goods_share = round(goods_usd_total - allocated_goods, 2)
                    fee_share = round(fee - allocated_fee, 2)
                elif subtotal:
                    goods_share = round(goods_usd_total * (line.cost_vnd / subtotal), 2)
                    fee_share = round(fee / n, 2)
                    allocated_goods += goods_share
                    allocated_fee += fee_share
                else:
                    goods_share = 0.0
                    fee_share = round(fee / n, 2)
                    allocated_fee += fee_share
                line.goods_usd = goods_share
                line.fee_usd = fee_share
                line.cost_usd = round(goods_share + fee_share, 2)
        # Lines without payment (transient) stay 0
        for line in self.filtered(lambda l: not l.payment_id):
            line.goods_usd = 0.0
            line.fee_usd = 0.0
            line.cost_usd = 0.0

    @api.onchange("order_line_id")
    def _onchange_order_line_id(self):
        for line in self:
            if line.order_line_id and not line.cost_vnd:
                line.cost_vnd = 0.0
