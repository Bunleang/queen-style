# -*- coding: utf-8 -*-
from odoo import fields, models


class ResCompany(models.Model):
    """Receipt brand images (logo + payment QR) editable from Receipt Designer."""

    _inherit = "res.company"

    qs_receipt_logo = fields.Binary(
        string="Receipt Logo",
        attachment=True,
        help="Logo shown on the left of the receipt header (Queen Style).",
    )
    qs_receipt_qr = fields.Binary(
        string="Payment QR (Scan Pay)",
        attachment=True,
        help="QR code shown next to ABA / ACLEDA on the receipt.",
    )
