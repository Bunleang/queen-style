from odoo import fields, models


class QsPreorderStatusLog(models.Model):
    """Audit trail of status changes (Section 4.3, 6.10)."""

    _name = "qs.preorder.status.log"
    _description = "Queen Style Pre-Order Status Log"
    _order = "date desc, id desc"

    order_id = fields.Many2one(
        "qs.preorder", required=True, ondelete="cascade", index=True
    )
    from_state = fields.Char()
    to_state = fields.Char(required=True)
    user_id = fields.Many2one(
        "res.users", required=True, default=lambda self: self.env.user
    )
    date = fields.Datetime(default=fields.Datetime.now, required=True)
