from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class QsExpense(models.Model):
    """General or dress-linked expense (Section 5.7, 6.8).

    Link individual dresses so a multi-dress order can allocate Khai Nam /
    shipping to only the dresses that arrived.

    Shipping (Khai Nam) expenses with linked dresses also move those orders
    to Arrived (waiting for delivery) — same outcome as Khai Nam Receive.
    """

    _name = "qs.expense"
    _inherit = ["qs.currency.mixin", "mail.thread"]
    _description = "Queen Style Expense"
    _order = "date desc, id desc"

    name = fields.Char(required=True)
    date = fields.Date(default=fields.Date.context_today, required=True)
    category_id = fields.Many2one("qs.expense.category", required=True)
    usd_currency_id = fields.Many2one(
        "res.currency",
        compute="_compute_usd_currency_id",
        string="USD",
    )
    amount = fields.Monetary(required=True, currency_field="currency_id")
    amount_usd = fields.Monetary(
        compute="_compute_amount_usd",
        store=True,
        string="Amount (USD)",
        currency_field="usd_currency_id",
    )
    order_line_ids = fields.Many2many(
        "qs.preorder.line",
        "qs_expense_preorder_line_rel",
        "expense_id",
        "order_line_id",
        string="Linked dresses",
        help="Select only the dresses this expense is for "
        "(one arrived / one still waiting).",
    )
    order_ids = fields.Many2many(
        "qs.preorder",
        string="Linked Orders",
        help="Filled automatically from linked dresses.",
    )
    allocation_method = fields.Selection(
        [("equal", "Equal Split"), ("by_dress", "By dress qty")],
        default="by_dress",
        required=True,
    )
    note = fields.Text()
    attachment = fields.Binary(string="Receipt")
    attachment_filename = fields.Char()

    _sql_constraints = [
        ("amount_non_negative", "CHECK(amount >= 0)", "Expense amount cannot be negative."),
    ]

    def _compute_usd_currency_id(self):
        usd = self.env.ref("base.USD", raise_if_not_found=False)
        for exp in self:
            exp.usd_currency_id = usd

    @api.depends("amount", "currency_id", "exchange_rate")
    def _compute_amount_usd(self):
        for exp in self:
            exp.amount_usd = exp._compute_amount_usd_value(exp.amount)

    @api.onchange("order_line_ids")
    def _onchange_order_line_ids(self):
        self.order_ids = self.order_line_ids.mapped("order_id")

    def _sync_orders_from_lines(self):
        for exp in self:
            if not exp.order_line_ids:
                continue
            orders = exp.order_line_ids.mapped("order_id")
            if set(orders.ids) != set(exp.order_ids.ids):
                super(QsExpense, exp).write({"order_ids": [(6, 0, orders.ids)]})

    @api.constrains("exchange_rate")
    def _check_rate_positive(self):
        for exp in self:
            if exp.exchange_rate <= 0:
                raise ValidationError(_("Exchange rate must be greater than zero."))

    def _is_khai_nam_shipping(self):
        self.ensure_one()
        shipping = self.env.ref(
            "queen_style.expense_cat_shipping", raise_if_not_found=False
        )
        return bool(shipping and self.category_id == shipping)

    def _apply_arrived_from_shipping(self):
        """Khai Nam / shipping expense + linked dresses → orders Arrived."""
        for exp in self:
            if not exp._is_khai_nam_shipping() or not exp.order_line_ids:
                continue
            for order in exp.order_line_ids.mapped("order_id"):
                if order.state not in ("ordered", "vendor_ordered", "shipping"):
                    continue
                linked = exp.order_line_ids.filtered(lambda l: l.order_id == order)
                # Partial multi-brand: allow Ordered → Arrived when the linked
                # dresses were already paid to vendor (sibling brand may wait).
                if order.state == "ordered" and not any(linked.mapped("vendor_paid")):
                    continue
                order.with_context(
                    qs_allow_backward=True, qs_skip_telegram=False
                )._change_state("arrived")

    def _revert_arrived_for_removed_orders(self, removed_orders):
        """If dresses unlinked from shipping expense, drop Arrived when nothing left."""
        shipping = self.env.ref(
            "queen_style.expense_cat_shipping", raise_if_not_found=False
        )
        if not shipping or not removed_orders:
            return
        for order in removed_orders.filtered(lambda o: o.state == "arrived"):
            still_shipping = order.expense_ids.filtered(
                lambda e: e.category_id == shipping
                and e.order_line_ids.filtered(lambda l: l.order_id == order)
            )
            still_receive = order.line_ids.mapped("khai_nam_line_ids").filtered(
                lambda l: l.receive_id.state == "confirmed"
            )
            if still_shipping or still_receive:
                continue
            target = (
                "vendor_ordered"
                if order.line_ids and all(order.line_ids.mapped("vendor_paid"))
                else "ordered"
            )
            order.with_context(
                qs_allow_backward=True, qs_skip_telegram=True
            )._change_state(target)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            line_cmds = vals.get("order_line_ids")
            if line_cmds and not vals.get("order_ids"):
                line_ids = []
                for cmd in line_cmds:
                    if isinstance(cmd, (list, tuple)) and cmd and cmd[0] == 6:
                        line_ids = list(cmd[2] or [])
                if line_ids:
                    vals["order_ids"] = [
                        (
                            6,
                            0,
                            self.env["qs.preorder.line"]
                            .browse(line_ids)
                            .mapped("order_id")
                            .ids,
                        )
                    ]
        records = super().create(vals_list)
        records._store_exchange_rate_default()
        records._apply_arrived_from_shipping()
        return records

    def write(self, vals):
        before_orders = {}
        if "order_line_ids" in vals:
            for exp in self:
                before_orders[exp.id] = exp.order_line_ids.mapped("order_id")
        res = super().write(vals)
        if "order_line_ids" in vals:
            self._sync_orders_from_lines()
            for exp in self:
                prev = before_orders.get(exp.id) or exp.env["qs.preorder"]
                removed = prev - exp.order_line_ids.mapped("order_id")
                if removed:
                    exp._revert_arrived_for_removed_orders(removed)
        if any(k in vals for k in ("order_line_ids", "category_id", "order_ids")):
            self._apply_arrived_from_shipping()
        return res

    def get_allocated_amount_for_order(self, order):
        """Split expense onto an order by linked dress qty when possible."""
        self.ensure_one()
        if self.order_line_ids:
            linked = self.order_line_ids.filtered(lambda l: l.order_id == order)
            if not linked:
                return 0.0
            total_qty = int(sum(self.order_line_ids.mapped("qty")) or 0)
            order_qty = int(sum(linked.mapped("qty")) or 0)
            if total_qty <= 0:
                return 0.0
            return round((self.amount_usd or 0.0) * order_qty / total_qty, 2)

        if not self.order_ids or order not in self.order_ids:
            return 0.0
        qty_by_order = {
            o.id: int(sum(o.line_ids.mapped("qty")) or 0) for o in self.order_ids
        }
        total_qty = sum(qty_by_order.values())
        if total_qty > 0:
            return round(
                (self.amount_usd or 0.0) * qty_by_order.get(order.id, 0) / total_qty, 2
            )
        return round((self.amount_usd or 0.0) / len(self.order_ids), 2)
