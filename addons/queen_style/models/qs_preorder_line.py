from odoo import api, fields, models


class QsPreorderLine(models.Model):
    """One line of a pre-order: brand/vendor, size/qty/price (Section 6.2)."""

    _name = "qs.preorder.line"
    _description = "Queen Style Pre-Order Line"
    _rec_names_search = ["order_id", "customer_id", "brand_id", "note"]

    order_id = fields.Many2one("qs.preorder", required=True, ondelete="cascade", index=True)
    customer_id = fields.Many2one(
        "res.partner",
        related="order_id.partner_id",
        string="Customer",
        store=True,
        readonly=True,
    )
    brand_id = fields.Many2one("qs.vendor", string="Brand / Vendor", required=True)
    size = fields.Selection(
        [
            ("xs", "XS"),
            ("s", "S"),
            ("m", "M"),
            ("l", "L"),
            ("xl", "XL"),
            ("xxl", "XXL"),
            ("free", "Free Size"),
            ("other", "Other"),
        ],
        default="free",
        required=True,
    )
    qty = fields.Integer(default=1, required=True)
    manual_price = fields.Float(string="Manual Price (USD)", required=True)
    subtotal = fields.Float(compute="_compute_subtotal", store=True)

    vendor_cost_usd = fields.Float(
        compute="_compute_vendor_cost", store=True, groups="queen_style.group_qs_manager"
    )
    vendor_goods_usd = fields.Float(
        compute="_compute_vendor_cost",
        store=True,
        string="Vendor Goods (USD)",
        groups="queen_style.group_qs_manager",
    )
    transfer_fee_usd = fields.Float(
        compute="_compute_vendor_cost",
        store=True,
        string="Transfer Fee (USD)",
        groups="queen_style.group_qs_manager",
    )
    vendor_paid = fields.Boolean(
        compute="_compute_vendor_cost",
        store=True,
        string="Vendor Ordered/Paid",
        help="True once this line is linked to a vendor payment allocation.",
    )
    vendor_payment_line_ids = fields.One2many(
        "qs.vendor.payment.line", "order_line_id", string="Vendor Payment Allocations"
    )
    khai_nam_line_ids = fields.One2many(
        "qs.khai.nam.receive.line", "order_line_id", string="Khai Nam Receives"
    )
    note = fields.Char()

    _sql_constraints = [
        ("qty_positive", "CHECK(qty > 0)", "Quantity must be greater than zero."),
        ("price_non_negative", "CHECK(manual_price >= 0)", "Price cannot be negative."),
    ]

    @api.depends("qty", "manual_price")
    def _compute_subtotal(self):
        for line in self:
            line.subtotal = line.qty * line.manual_price

    @api.depends(
        "vendor_payment_line_ids.cost_usd",
        "vendor_payment_line_ids.goods_usd",
        "vendor_payment_line_ids.fee_usd",
        "vendor_payment_line_ids.payment_id.state",
    )
    def _compute_vendor_cost(self):
        for line in self:
            # Prefer confirmed payments; else draft allocations
            confirmed = line.vendor_payment_line_ids.filtered(
                lambda pl: pl.payment_id.state == "confirmed"
            )
            pls = confirmed or line.vendor_payment_line_ids
            line.vendor_goods_usd = sum(pls.mapped("goods_usd"))
            line.transfer_fee_usd = sum(pls.mapped("fee_usd"))
            line.vendor_cost_usd = sum(pls.mapped("cost_usd")) or (
                line.vendor_goods_usd + line.transfer_fee_usd
            )
            # Hide from Select Orders if already on any payment (draft or confirmed)
            line.vendor_paid = bool(line.vendor_payment_line_ids)

    @api.depends(
        "order_id.name",
        "customer_id.name",
        "brand_id.name",
        "size",
        "manual_price",
        "qty",
    )
    def _compute_display_name(self):
        """Readable label in vendor payment dropdowns."""
        size_labels = dict(self._fields["size"].selection)
        for line in self:
            size = size_labels.get(line.size, line.size or "—")
            line.display_name = "%s · %s · %s · %s · $%.2f ×%s" % (
                line.order_id.name or "—",
                line.customer_id.name or "—",
                line.brand_id.name or "—",
                size,
                line.manual_price or 0.0,
                int(line.qty or 0),
            )

    def get_kiosk_progress(self):
        """Per-dress workflow for mixed-brand orders (kiosk pills)."""
        self.ensure_one()
        shipping = self.env.ref(
            "queen_style.expense_cat_shipping", raise_if_not_found=False
        )
        on_ship = False
        if shipping:
            on_ship = bool(
                self.env["qs.expense"].search_count(
                    [
                        ("order_line_ids", "in", self.id),
                        ("category_id", "=", shipping.id),
                    ]
                )
            )
        on_kn = bool(
            self.khai_nam_line_ids.filtered(lambda l: l.receive_id.state == "confirmed")
        )
        if on_ship or on_kn:
            return {"key": "arrived", "label": "Arrived"}
        confirmed = self.vendor_payment_line_ids.filtered(
            lambda pl: pl.payment_id.state == "confirmed"
        )
        if confirmed:
            return {"key": "vendor_ordered", "label": "Vendor ordered"}
        if self.vendor_paid:
            return {"key": "vendor_draft", "label": "Vendor draft"}
        if self.order_id.state == "draft":
            return {"key": "draft", "label": "Draft"}
        return {
            "key": "not_yet_vendor",
            "label": "មិនទាន់កម្មង់ · Not yet ordered",
        }

    @api.model
    def _domain_not_yet_vendor_ordered(self, vendor_id=False, exclude_line_ids=None):
        """Lines for this brand: customer-confirmed, not draft, not yet paid to vendor.

        - Excludes draft / not-yet-confirmed orders
        - Excludes lines already allocated on a vendor payment
        - Allows multi-brand orders already partially paid (state vendor_ordered)
          so the unpaid brand still appears on Load pending / Select Orders
        - Optionally excludes line ids already picked on the current payment
        """
        domain = [
            ("vendor_paid", "=", False),
            # Confirmed customer orders; still include partial vendor_ordered
            ("order_id.state", "in", ("ordered", "vendor_ordered")),
        ]
        if vendor_id:
            domain.append(("brand_id", "=", vendor_id))
        if exclude_line_ids:
            domain.append(("id", "not in", [i for i in exclude_line_ids if i]))
        return domain

    @api.model
    def _qs_vendor_picker_domain(self, base_domain=None):
        """Extra domain when picking lines from a vendor payment (via context)."""
        domain = list(base_domain or [])
        vendor_id = self.env.context.get("qs_vendor_id")
        if vendor_id and isinstance(vendor_id, (list, tuple)):
            vendor_id = vendor_id[0] if vendor_id else False
        exclude = self.env.context.get("qs_exclude_order_line_ids") or []
        if hasattr(exclude, "ids"):
            exclude = exclude.ids
        elif isinstance(exclude, (int,)):
            exclude = [exclude]
        else:
            exclude = list(exclude)
        current = self.env.context.get("qs_current_order_line_id")
        if current:
            if isinstance(current, (list, tuple)):
                current = current[0] if current else False
            if current in exclude:
                exclude = [i for i in exclude if i != current]
        payment_id = self.env.context.get("qs_vendor_payment_id")
        if payment_id and not vendor_id:
            payment = self.env["qs.vendor.payment"].browse(payment_id).exists()
            if payment:
                vendor_id = payment.vendor_id.id
                exclude = list(
                    set(exclude) | set(payment.line_ids.mapped("order_line_id").ids)
                )
                if current and current in exclude:
                    exclude = [i for i in exclude if i != current]
        # Always enforce brand / not-draft / not-paid when picker context is set
        if self.env.context.get("qs_vendor_picker"):
            domain = (
                self._domain_not_yet_vendor_ordered(vendor_id, exclude_line_ids=exclude)
                + domain
            )
        return domain

    @api.model
    def name_search(self, name="", args=None, operator="ilike", limit=100):
        args = self._qs_vendor_picker_domain(args)
        return super().name_search(name=name, args=args, operator=operator, limit=limit)

    @api.model
    def search_fetch(self, domain, field_names, offset=0, limit=None, order=None):
        domain = self._qs_vendor_picker_domain(domain)
        return super().search_fetch(
            domain, field_names, offset=offset, limit=limit, order=order
        )
