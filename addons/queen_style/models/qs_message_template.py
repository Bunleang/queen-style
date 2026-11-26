from odoo import api, fields, models


class QsMessageTemplate(models.Model):
    """Editable message templates with placeholders (Section 5.3, 6.11)."""

    _name = "qs.message.template"
    _description = "Queen Style Message Template"
    _order = "type, language"

    name = fields.Char(required=True)
    type = fields.Selection(
        [
            ("order_confirmation", "Order Confirmation"),
            ("arrival_notice", "Arrival Notice"),
            ("delivery_notice", "Delivery Notice"),
            ("thank_you", "Thank You"),
            ("telegram_new_order", "Telegram: New Order"),
            ("telegram_daily_summary", "Telegram: Daily Summary"),
        ],
        required=True,
    )
    language = fields.Selection(
        [("en", "English"), ("km", "Khmer")], default="en", required=True
    )
    body = fields.Text(required=True)
    active = fields.Boolean(default=True)

    _sql_constraints = [
        (
            "type_language_uniq",
            "unique(type, language)",
            "A template for this type and language already exists.",
        ),
    ]

    @api.model
    def render_for_order(self, order, template_type):
        """Render the active template of `template_type` (matching the
        order's `language`) with placeholders filled from `order`
        (Section 5.3)."""
        template = self.search(
            [("type", "=", template_type), ("language", "=", order.language or "en")],
            limit=1,
        ) or self.search([("type", "=", template_type)], limit=1)
        if not template:
            return ""

        lines_text = "\n".join(
            "· Brand: {brand}\n· Size: {size}  |  Qty: {qty}\n· Dress: {price}$".format(
                brand=line.brand_id.name,
                size=(line.size or "").upper(),
                qty=line.qty,
                price="%.2f" % line.manual_price,
            )
            for line in order.line_ids
        )
        delivery_text = (
            "Free delivery 🚚"
            if order.delivery_type == "free"
            else "Delivery fee: %.2f$" % order.delivery_fee
        )
        placeholders = {
            "order_no": order.name,
            "order_date": order._qs_format_datetime_ampm(order.order_date)
            if order.order_date
            else "",
            "preorder_days": order.preorder_days,
            "expected_date": order.expected_date and order.expected_date.strftime("%d %b %Y") or "",
            "lines": lines_text,
            "total": "%.2f" % order.total,
            "deposit": "%.2f" % order.deposit_total,
            "amount_due": "%.2f" % order.amount_due,
            "delivery_text": delivery_text,
            "customer": order.partner_id.name or "",
            "address": order.address or "",
            "phone": order.phone or "",
            "brand": ", ".join(order.brand_ids.mapped("name")),
        }
        try:
            return template.body.format(**placeholders)
        except (KeyError, IndexError):
            return template.body
