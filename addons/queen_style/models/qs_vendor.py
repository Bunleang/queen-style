from odoo import fields, models


class QsVendor(models.Model):
    """The Vietnam shop Queen Style buys from. In this business the "brand"
    shown to customers and the vendor sourced from are the same shop, so a
    single model represents both (Section 6.3/6.4)."""

    _name = "qs.vendor"
    _description = "Queen Style Brand / Vendor"
    _order = "name"

    name = fields.Char(required=True)
    image = fields.Image(max_width=256, max_height=256)
    phone = fields.Char()
    zalo = fields.Char(string="Zalo")
    facebook = fields.Char(string="Facebook")
    bank_info = fields.Text(string="Bank Info", groups="queen_style.group_qs_manager")
    default_preorder_days = fields.Integer(
        string="Default Pre-Order Days",
        default=15,
        help="Default number of days used to compute the expected arrival date "
        "for orders of this brand/vendor (Section 5.1, Open Question 5).",
    )
    note = fields.Text()
    active = fields.Boolean(default=True)

    _sql_constraints = [
        ("name_uniq", "unique(name)", "A brand/vendor with this name already exists."),
    ]
