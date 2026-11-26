from odoo import _, api, fields, models


class ResPartner(models.Model):
    """Customer history / CRM-lite additions (Section 5.11)."""

    _inherit = "res.partner"

    qs_order_ids = fields.One2many("qs.preorder", "partner_id", string="Pre-Orders")
    qs_credit_ids = fields.One2many(
        "qs.customer.credit", "partner_id", string="Store credits"
    )
    qs_order_count = fields.Integer(compute="_compute_qs_stats", compute_sudo=False)
    qs_total_spent = fields.Float(
        compute="_compute_qs_stats", compute_sudo=False, string="Total Spent (USD)"
    )
    qs_credit_balance = fields.Float(
        compute="_compute_qs_credit_balance",
        string="Exchange credit ($)",
        help="Open store credit still held for another dress.",
    )
    qs_last_order_date = fields.Date(compute="_compute_qs_stats", compute_sudo=False)
    qs_customer_tag = fields.Selection(
        [("new", "New"), ("repeat", "Repeat"), ("vip", "VIP")],
        compute="_compute_qs_customer_tag",
        compute_sudo=False,
        store=True,
        string="Customer Tag",
    )
    qs_blacklist_note = fields.Text(string="Blacklist / Note")

    def _compute_qs_credit_balance(self):
        Credit = self.env["qs.customer.credit"]
        today = fields.Date.context_today(self)
        for partner in self:
            opens = Credit.search(
                [
                    ("partner_id", "=", partner.id),
                    ("state", "in", ("open", "partial")),
                    ("expiry_date", ">=", today),
                    ("amount_left", ">", 0),
                ]
            )
            partner.qs_credit_balance = round(sum(opens.mapped("amount_left")), 2)

    @api.depends("qs_order_ids.paid_total", "qs_order_ids.order_date_only", "qs_order_ids.state")
    def _compute_qs_stats(self):
        for partner in self:
            orders = partner.qs_order_ids.filtered(lambda o: o.state != "cancelled")
            partner.qs_order_count = len(orders)
            partner.qs_total_spent = sum(orders.mapped("paid_total"))
            dates = orders.mapped("order_date_only")
            partner.qs_last_order_date = max(dates) if dates else False

    @api.depends("qs_order_ids.paid_total", "qs_order_ids.state")
    def _compute_qs_customer_tag(self):
        for partner in self:
            orders = partner.qs_order_ids.filtered(lambda o: o.state != "cancelled")
            spent = sum(orders.mapped("paid_total"))
            if len(orders) >= 10 or spent >= 1000:
                partner.qs_customer_tag = "vip"
            elif len(orders) > 1:
                partner.qs_customer_tag = "repeat"
            else:
                partner.qs_customer_tag = "new"

    def action_view_qs_orders(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": "Pre-Orders",
            "res_model": "qs.preorder",
            "view_mode": "list,form",
            "domain": [("partner_id", "=", self.id)],
            "context": {"default_partner_id": self.id},
        }

    def action_view_qs_credits(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Exchange credits"),
            "res_model": "qs.customer.credit",
            "view_mode": "list,form",
            "domain": [("partner_id", "=", self.id)],
            "context": {"default_partner_id": self.id},
        }
