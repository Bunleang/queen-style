from odoo import fields, models


class QsExpenseCategory(models.Model):
    """Expense categories (Section 5.7, 6.9)."""

    _name = "qs.expense.category"
    _description = "Queen Style Expense Category"
    _order = "sequence, name"

    name = fields.Char(required=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
