# -*- coding: utf-8 -*-
"""Customer pay-in methods for Mark Paid (Cash, ABA, ABA 2, …)."""
from odoo import api, fields, models


class QsPaymentMethod(models.Model):
    _name = "qs.payment.method"
    _description = "Queen Style Customer Payment Method"
    _order = "sequence, name, id"

    name = fields.Char(string="Method", required=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    alert_app = fields.Boolean(
        string="Confirm in app",
        help="Show alert to open the app (Wing / TrueMoney) before saving.",
    )

    _sql_constraints = [
        (
            "qs_pay_method_name_uniq",
            "unique(name)",
            "This payment method already exists.",
        ),
    ]

    @api.model
    def get_kiosk_methods(self):
        """Active methods for Mark Paid dropdown."""
        return self.sudo().search([])

    @api.model
    def ensure_method(self, name):
        """Find or create by name (for ＋ Add method…)."""
        name = (name or "").strip()
        if not name:
            return self.browse()
        existing = self.sudo().search([("name", "=", name)], limit=1)
        if existing:
            if not existing.active:
                existing.active = True
            return existing
        return self.sudo().create({"name": name, "sequence": 50})
