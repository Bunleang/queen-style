# -*- coding: utf-8 -*-
"""Customer return / change-size / refund cases.

change_size  — send dress back to Khai Nam, re-ship VN→KH, charge delivery
refund       — return money; keep stock or put in warehouse; expense shipping
return_credit — customer keeps paid money for another dress; item to warehouse
"""
from odoo import _, api, fields, models
from odoo.exceptions import UserError

SIZE_SEL = [
    ("xs", "XS"),
    ("s", "S"),
    ("m", "M"),
    ("l", "L"),
    ("xl", "XL"),
    ("xxl", "XXL"),
    ("free", "Free Size"),
    ("other", "Other"),
]


class QsReturnCase(models.Model):
    _name = "qs.return.case"
    _description = "Queen Style Return / Change Size / Refund"
    _order = "date desc, id desc"
    _inherit = ["mail.thread"]

    name = fields.Char(required=True, copy=False, default="New", tracking=True)
    date = fields.Datetime(
        string="Date & time",
        default=fields.Datetime.now,
        required=True,
        index=True,
        tracking=True,
        help="When this return / refund / change-size was recorded (Cambodia time in UI).",
    )
    date_only = fields.Date(
        string="Date (Cambodia)",
        compute="_compute_date_only",
        store=True,
        index=True,
    )
    order_id = fields.Many2one(
        "qs.preorder", required=True, ondelete="cascade", index=True, tracking=True
    )
    line_id = fields.Many2one(
        "qs.preorder.line",
        string="Dress",
        required=True,
        ondelete="restrict",
        domain="[('order_id', '=', order_id)]",
    )
    case_type = fields.Selection(
        [
            ("change_size", "Change size"),
            ("refund", "Refund money"),
            ("return_credit", "Keep credit · warehouse"),
        ],
        string="What happened",
        required=True,
        default="change_size",
        tracking=True,
    )
    product_disposition = fields.Selection(
        [
            ("ship_vendor", "Send back to Khai Nam"),
            ("keep_stock", "Keep in shop stock"),
            ("warehouse", "Return to warehouse"),
        ],
        string="Product",
        required=True,
        default="warehouse",
    )
    old_size = fields.Selection(SIZE_SEL, string="Old size")
    new_size = fields.Selection(SIZE_SEL, string="New size")

    # Change-size costs
    transfer_back_amount = fields.Float(
        string="Transfer back to Khai Nam ($)",
        help="Service fee to send the dress Cambodia → Vietnam.",
    )
    reship_amount = fields.Float(
        string="Re-ship VN → KH ($)",
        help="Khai Nam shipping for the new size Vietnam → Cambodia.",
    )
    delivery_charge = fields.Float(
        string="Charge customer delivery ($)",
        help="Extra delivery fee charged to the customer for the new trip.",
    )

    # Refund / return
    refund_amount = fields.Float(string="Refund to customer ($)")
    refund_method = fields.Char(string="Refund method", default="Cash")
    shipping_loss_amount = fields.Float(
        string="Shipping cost expense ($)",
        help="Khai Nam / shipping already paid that we expense on this return.",
    )
    credit_amount = fields.Float(
        string="Credit hold ($)",
        help="Money held for exchange another dress (Keep credit).",
    )
    credit_hold_days = fields.Integer(
        string="Hold days",
        default=30,
        help="How long the shop holds credit for exchange (default 30 = 1 month).",
    )
    credit_id = fields.Many2one(
        "qs.customer.credit", string="Store credit", copy=False, readonly=True
    )

    warehouse_note = fields.Char(string="Warehouse / stock note")
    note = fields.Text()

    transfer_expense_id = fields.Many2one("qs.expense", string="Transfer-back expense", copy=False)
    reship_expense_id = fields.Many2one("qs.expense", string="Re-ship expense", copy=False)
    shipping_loss_expense_id = fields.Many2one(
        "qs.expense", string="Shipping-loss expense", copy=False
    )
    refund_payment_id = fields.Many2one(
        "qs.customer.payment", string="Refund payment", copy=False
    )
    delivery_payment_id = fields.Many2one(
        "qs.customer.payment", string="Delivery charge payment", copy=False
    )
    user_id = fields.Many2one(
        "res.users", string="Staff", default=lambda self: self.env.user
    )
    state = fields.Selection(
        [("draft", "Draft"), ("done", "Done"), ("cancelled", "Cancelled")],
        default="draft",
        required=True,
        tracking=True,
    )
    summary = fields.Char(compute="_compute_summary", string="Summary")

    @api.depends(
        "case_type",
        "old_size",
        "new_size",
        "transfer_back_amount",
        "reship_amount",
        "delivery_charge",
        "refund_amount",
        "shipping_loss_amount",
        "product_disposition",
    )
    def _compute_summary(self):
        for rec in self:
            if rec.case_type == "change_size":
                rec.summary = _(
                    "%(old)s → %(new)s · back %(back).0f$ · reship %(ship).0f$ · delivery %(deliv).0f$"
                ) % {
                    "old": (rec.old_size or "?").upper(),
                    "new": (rec.new_size or "?").upper(),
                    "back": rec.transfer_back_amount or 0,
                    "ship": rec.reship_amount or 0,
                    "deliv": rec.delivery_charge or 0,
                }
            elif rec.case_type == "refund":
                rec.summary = _("Refund %(amt).0f$ · %(disp)s · ship loss %(loss).0f$") % {
                    "amt": rec.refund_amount or 0,
                    "disp": dict(rec._fields["product_disposition"].selection).get(
                        rec.product_disposition, ""
                    ),
                    "loss": rec.shipping_loss_amount or 0,
                }
            else:
                rec.summary = _("Warehouse credit · ship loss %(loss).0f$") % {
                    "loss": rec.shipping_loss_amount or 0,
                }

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("name", "New") == "New":
                vals["name"] = (
                    self.env["ir.sequence"].next_by_code("qs.return.case") or "RC-NEW"
                )
        return super().create(vals_list)

    @api.onchange("line_id")
    def _onchange_line_id(self):
        if self.line_id:
            self.old_size = self.line_id.size
            self.order_id = self.line_id.order_id

    @api.depends("date")
    def _compute_date_only(self):
        Pre = self.env["qs.preorder"]
        for rec in self:
            local = Pre._qs_cambodia_dt(rec.date) if rec.date else False
            rec.date_only = local.date() if local else False

    def get_case_type_label(self):
        self.ensure_one()
        return dict(self._fields["case_type"].selection).get(self.case_type, self.case_type)

    def get_disposition_label(self):
        self.ensure_one()
        return dict(self._fields["product_disposition"].selection).get(
            self.product_disposition, ""
        )

    def get_kiosk_when(self):
        """Cambodia date + time for kiosk / lists (12-hour AM/PM)."""
        self.ensure_one()
        return (
            self.env["qs.preorder"]._qs_format_datetime_ampm(self.date) or "—"
        )

    @api.onchange("case_type")
    def _onchange_case_type(self):
        if self.case_type == "change_size":
            self.product_disposition = "ship_vendor"
        elif self.case_type == "refund":
            self.product_disposition = self.product_disposition or "keep_stock"
        else:
            self.product_disposition = "warehouse"

    def _cat(self, xmlid):
        return self.env.ref(xmlid, raise_if_not_found=False)

    def _make_expense(self, name, amount, category, line, note=""):
        if not amount or amount <= 0 or not category:
            return self.env["qs.expense"]
        Expense = self.env["qs.expense"].sudo()
        return Expense.create(
            {
                "name": name,
                "date": fields.Date.context_today(self),
                "category_id": category.id,
                "amount": round(float(amount), 2),
                "order_line_ids": [(6, 0, [line.id])],
                "order_ids": [(6, 0, [line.order_id.id])],
                "allocation_method": "by_dress",
                "note": note or "",
            }
        )

    def _make_refund_payment(self, order, amount, method_name, note=""):
        if not amount or amount <= 0:
            return self.env["qs.customer.payment"]
        Payment = self.env["qs.customer.payment"]
        code, label = Payment.parse_method_name(method_name or "Cash")
        return Payment.create(
            {
                "order_id": order.id,
                "payment_type": "refund",
                "amount": round(float(amount), 2),
                "method": code,
                "method_label": label,
                "note": note or _("Return case refund"),
                "user_id": self.env.user.id,
            }
        )

    def _make_delivery_charge(self, order, amount, method_name, note=""):
        if not amount or amount <= 0:
            return self.env["qs.customer.payment"]
        Payment = self.env["qs.customer.payment"]
        code, label = Payment.parse_method_name(method_name or "Cash")
        return Payment.create(
            {
                "order_id": order.id,
                "payment_type": "balance",
                "amount": round(float(amount), 2),
                "method": code,
                "method_label": label,
                "note": note or _("Change-size delivery charge"),
                "user_id": self.env.user.id,
            }
        )

    @api.model
    def process_from_kiosk(self, order, vals):
        """Create + apply a return case from staff kiosk (manager)."""
        order.ensure_one()
        case_type = (vals.get("case_type") or "").strip()
        if case_type not in ("change_size", "refund", "return_credit"):
            raise UserError(_("Pick Change size, Refund, or Keep credit."))

        line = order.line_ids.filtered(lambda l: l.id == int(vals.get("line_id") or 0))
        if not line:
            raise UserError(_("Select which dress."))
        line = line[0]

        def f(key):
            try:
                return max(0.0, float(vals.get(key) or 0.0))
            except (TypeError, ValueError) as exc:
                raise UserError(_("Invalid amount for %s.") % key) from exc

        create_vals = {
            "order_id": order.id,
            "line_id": line.id,
            "case_type": case_type,
            "old_size": line.size,
            "note": (vals.get("note") or "").strip(),
            "warehouse_note": (vals.get("warehouse_note") or "").strip(),
            "transfer_back_amount": f("transfer_back_amount"),
            "reship_amount": f("reship_amount"),
            "delivery_charge": f("delivery_charge"),
            "refund_amount": f("refund_amount"),
            "shipping_loss_amount": f("shipping_loss_amount"),
            "refund_method": (vals.get("refund_method") or "Cash").strip() or "Cash",
        }

        if case_type == "change_size":
            new_size = (vals.get("new_size") or "").strip()
            allowed = {s[0] for s in SIZE_SEL}
            if new_size not in allowed:
                raise UserError(_("Pick the new size."))
            if new_size == line.size:
                raise UserError(_("New size is the same as current size."))
            create_vals.update(
                {
                    "new_size": new_size,
                    "product_disposition": "ship_vendor",
                }
            )
        elif case_type == "refund":
            disp = (vals.get("product_disposition") or "keep_stock").strip()
            if disp not in ("keep_stock", "warehouse"):
                disp = "keep_stock"
            create_vals["product_disposition"] = disp
            if create_vals["refund_amount"] <= 0:
                # default: refund what customer paid
                create_vals["refund_amount"] = round(order.paid_total or 0.0, 2)
            if create_vals["refund_amount"] <= 0:
                raise UserError(_("Enter refund amount."))
        else:
            create_vals["product_disposition"] = "warehouse"
            create_vals["refund_amount"] = 0.0
            credit_amt = f("credit_amount")
            if credit_amt <= 0:
                credit_amt = round(order.paid_total or 0.0, 2)
            if credit_amt <= 0:
                raise UserError(_("Enter credit hold amount (what we keep for exchange)."))
            create_vals["credit_amount"] = credit_amt
            try:
                days = int(float(vals.get("credit_hold_days") or 30))
            except (TypeError, ValueError):
                days = 30
            create_vals["credit_hold_days"] = max(1, days)

        create_vals["state"] = "draft"
        create_vals["date"] = fields.Datetime.now()
        case = self.create(create_vals)
        case.action_confirm()
        return case

    def action_confirm(self):
        """Confirm draft → apply money/expenses/state → Done."""
        for case in self:
            if case.state == "cancelled":
                raise UserError(_("Cancelled case cannot be confirmed."))
            if case.state == "done":
                continue
            case._apply_effects()
            # Keep staff-entered datetime; otherwise stamp confirm time
            stamp = case.date or fields.Datetime.now()
            case.write({"state": "done", "date": stamp})
        return True

    def action_apply(self):
        """Alias used by older callers."""
        return self.action_confirm()

    def _apply_effects(self):
        """Write expenses / payments / size / order state (once)."""
        for case in self:
            order = case.order_id
            line = case.line_id
            if line.order_id != order:
                raise UserError(_("Dress does not belong to this order."))

            cat_return = case._cat("queen_style.expense_cat_return_vn")
            cat_ship = case._cat("queen_style.expense_cat_shipping")
            cat_loss = case._cat("queen_style.expense_cat_return_shipping") or cat_ship

            updates = {}

            if case.case_type == "change_size":
                if not case.new_size:
                    raise UserError(_("New size is required."))
                line.write({"size": case.new_size})

                if case.transfer_back_amount > 0:
                    updates["transfer_expense_id"] = case._make_expense(
                        _("Transfer back · %s · %s") % (case.name, order.name),
                        case.transfer_back_amount,
                        cat_return or cat_ship,
                        line,
                        case.note or _("Send dress back to Khai Nam"),
                    ).id

                if case.reship_amount > 0:
                    updates["reship_expense_id"] = case._make_expense(
                        _("Re-ship Khai Nam · %s · %s") % (case.name, order.name),
                        case.reship_amount,
                        cat_ship,
                        line,
                        case.note or _("New size Vietnam → Cambodia"),
                    ).id

                if case.delivery_charge > 0:
                    # Raise order delivery fee so total/due stay correct, then record pay
                    fee = (order.delivery_fee or 0.0) + case.delivery_charge
                    order.write(
                        {
                            "delivery_type": "paid",
                            "delivery_fee": round(fee, 2),
                        }
                    )
                    pay = case._make_delivery_charge(
                        order,
                        case.delivery_charge,
                        case.refund_method,
                        _("Change size delivery · %s") % case.name,
                    )
                    updates["delivery_payment_id"] = pay.id

                # Re-open for vendor / re-ship tracking
                if order.state in (
                    "arrived",
                    "ready",
                    "delivering",
                    "delivered",
                    "done",
                ):
                    order.with_context(
                        qs_allow_backward=True, qs_skip_telegram=True
                    )._change_state("vendor_ordered")

            elif case.case_type == "refund":
                pay = case._make_refund_payment(
                    order,
                    case.refund_amount,
                    case.refund_method,
                    _("Refund · %s · %s")
                    % (
                        case.name,
                        dict(case._fields["product_disposition"].selection).get(
                            case.product_disposition, ""
                        ),
                    ),
                )
                updates["refund_payment_id"] = pay.id

                if case.shipping_loss_amount > 0:
                    updates["shipping_loss_expense_id"] = case._make_expense(
                        _("Return shipping loss · %s · %s") % (case.name, order.name),
                        case.shipping_loss_amount,
                        cat_loss,
                        line,
                        case.warehouse_note or case.note or "",
                    ).id

                order.with_context(qs_allow_backward=True).action_refund()

            else:  # return_credit
                if case.shipping_loss_amount > 0:
                    updates["shipping_loss_expense_id"] = case._make_expense(
                        _("Return shipping · %s · %s") % (case.name, order.name),
                        case.shipping_loss_amount,
                        cat_loss,
                        line,
                        case.warehouse_note
                        or case.note
                        or _("Item to warehouse · credit kept for other dress"),
                    ).id

                credit_amt = case.credit_amount or order.paid_total or 0.0
                credit = self.env["qs.customer.credit"].create_from_return(
                    order,
                    case,
                    amount=credit_amt,
                    hold_days=case.credit_hold_days or 30,
                    note=case.warehouse_note or case.note or "",
                )
                updates["credit_id"] = credit.id
                updates["credit_amount"] = credit.amount

                if order.state not in ("delivering", "delivered", "done", "returned"):
                    raise UserError(
                        _("Keep-credit return is for Delivering / Delivered / Done.")
                    )
                order.with_context(qs_allow_backward=True).action_return()

            if updates:
                case.write(updates)

            # Link expenses on the order M2M (use ids we just wrote)
            exp_ids = [
                updates.get("transfer_expense_id") or case.transfer_expense_id.id,
                updates.get("reship_expense_id") or case.reship_expense_id.id,
                updates.get("shipping_loss_expense_id")
                or case.shipping_loss_expense_id.id,
            ]
            exp_ids = [i for i in exp_ids if i]
            if exp_ids:
                order.write({"expense_ids": [(4, i) for i in exp_ids]})

            msg = {
                "change_size": _(
                    "Change size %s → %s · transfer back %.2f$ · re-ship %.2f$ · "
                    "delivery charge %.2f$"
                )
                % (
                    case.old_size or "?",
                    case.new_size or "?",
                    case.transfer_back_amount,
                    case.reship_amount,
                    case.delivery_charge,
                ),
                "refund": _("Refund %.2f$ · product: %s · shipping loss %.2f$")
                % (
                    case.refund_amount,
                    case.product_disposition,
                    case.shipping_loss_amount,
                ),
                "return_credit": _(
                    "Return to warehouse · credit hold %.2f$ · %s days · ship %.2f$"
                )
                % (
                    case.credit_amount or 0,
                    case.credit_hold_days or 30,
                    case.shipping_loss_amount,
                ),
            }.get(case.case_type, case.name)
            order.message_post(body=msg)
        return True
