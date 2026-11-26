from odoo import _, fields, models
from odoo.exceptions import UserError


class ResConfigSettings(models.TransientModel):
    """Queen Style settings section (Section 5.12)."""

    _inherit = "res.config.settings"

    qs_default_preorder_days = fields.Integer(
        string="Default Pre-Order Days",
        config_parameter="queen_style.default_preorder_days",
        default=15,
    )
    qs_delivery_pay_per_guest = fields.Float(
        string="Delivery pay per guest (USD)",
        config_parameter="queen_style.delivery_pay_per_guest",
        default=2.0,
        help="Default guide pay when completing a delivery. Staff can still pick 3$ or 4$ per trip.",
    )
    qs_credit_hold_days = fields.Integer(
        string="Exchange credit hold (days)",
        config_parameter="queen_style.credit_hold_days",
        default=30,
        help="Default days we hold customer credit for another dress (1 month = 30).",
    )
    qs_overdue_threshold_days = fields.Integer(
        string="Overdue Threshold (days)",
        config_parameter="queen_style.overdue_threshold_days",
        default=0,
    )
    qs_telegram_bot_token = fields.Char(
        string="Telegram Bot Token", config_parameter="queen_style.telegram_bot_token"
    )
    qs_telegram_chat_id = fields.Char(
        string="Telegram Chat ID", config_parameter="queen_style.telegram_chat_id"
    )
    qs_telegram_summary_chat_id = fields.Char(
        string="Telegram Daily-Summary Chat ID",
        config_parameter="queen_style.telegram_summary_chat_id",
    )
    qs_telegram_enabled = fields.Boolean(
        string="Enable Telegram Notifications",
        config_parameter="queen_style.telegram_enabled",
    )
    qs_telegram_auto_new_order = fields.Boolean(
        string="Auto-send on New Order",
        config_parameter="queen_style.telegram_auto_new_order",
        default=True,
    )
    qs_telegram_auto_urgent = fields.Boolean(
        string="Auto-send on Urgent Order",
        config_parameter="queen_style.telegram_auto_urgent",
        default=True,
    )
    qs_telegram_auto_vendor_ordered = fields.Boolean(
        string="Auto-send when Purchased from Vendor",
        config_parameter="queen_style.telegram_auto_vendor_ordered",
        default=True,
    )
    qs_telegram_auto_arrived = fields.Boolean(
        string="Auto-send on Arrived",
        config_parameter="queen_style.telegram_auto_arrived",
        default=True,
    )
    qs_telegram_auto_delivering = fields.Boolean(
        string="Auto-send on Out for Delivery",
        config_parameter="queen_style.telegram_auto_delivering",
        default=True,
    )
    qs_telegram_auto_delivered = fields.Boolean(
        string="Auto-send on Delivered",
        config_parameter="queen_style.telegram_auto_delivered",
        default=True,
    )

    def action_qs_telegram_test(self):
        """Send a test Telegram message using current settings."""
        self.ensure_one()
        # Persist current form values to ICP first so the test uses what staff typed.
        self.set_values()
        tg = self.env["queen_style.telegram_service"]
        if not tg.is_enabled():
            raise UserError(
                _("Enable Telegram Notifications first, then save and try again.")
            )
        if not tg._get_param("queen_style.telegram_bot_token") or not tg._get_param(
            "queen_style.telegram_chat_id"
        ):
            raise UserError(
                _("Please set Bot Token and Chat ID, save, then test again.")
            )
        ok = tg.send_test()
        if not ok:
            raise UserError(
                _(
                    "Telegram test failed. Check Bot Token, Chat ID, and that the "
                    "bot can reach Telegram (internet / firewall)."
                )
            )
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Telegram"),
                "message": _("Test message sent. Check your Telegram chat."),
                "type": "success",
                "sticky": False,
            },
        }

    # ---- Receipt layout (edit / move / show-hide) ----
    qs_receipt_shop_name = fields.Char(
        string="Shop name on receipt",
        config_parameter="queen_style.receipt_shop_name",
    )
    qs_receipt_shop_address = fields.Char(
        string="Shop address on receipt",
        config_parameter="queen_style.receipt_shop_address",
    )
    qs_receipt_shop_phone = fields.Char(
        string="Shop phone on receipt",
        config_parameter="queen_style.receipt_shop_phone",
    )
    qs_receipt_title = fields.Char(
        string="Receipt title",
        config_parameter="queen_style.receipt_title",
        default="SALES RECEIPT",
    )
    qs_receipt_invoice_label = fields.Char(
        string="Invoice label",
        config_parameter="queen_style.receipt_invoice_label",
        default="Invoice No",
    )
    qs_receipt_logo_mm = fields.Char(
        string="Logo size (mm)",
        config_parameter="queen_style.receipt_logo_mm",
        default="28",
    )
    qs_receipt_section_order = fields.Char(
        string="Section order (move blocks)",
        config_parameter="queen_style.receipt_section_order",
        default="header,customer,lines,totals,bank,footer,thanks",
        help="Comma-separated: header, customer, lines, totals, bank, footer, thanks. "
        "Reorder to move blocks on the receipt.",
    )

    qs_receipt_show_logo = fields.Boolean(
        string="Show logo", config_parameter="queen_style.receipt_show_logo", default=True
    )
    qs_receipt_show_shop_name = fields.Boolean(
        string="Show shop name",
        config_parameter="queen_style.receipt_show_shop_name",
        default=True,
    )
    qs_receipt_show_address = fields.Boolean(
        string="Show shop address",
        config_parameter="queen_style.receipt_show_address",
        default=True,
    )
    qs_receipt_show_phone = fields.Boolean(
        string="Show shop phone",
        config_parameter="queen_style.receipt_show_phone",
        default=True,
    )
    qs_receipt_show_title = fields.Boolean(
        string="Show title (SALES RECEIPT)",
        config_parameter="queen_style.receipt_show_title",
        default=True,
    )
    qs_receipt_show_invoice = fields.Boolean(
        string="Show invoice number",
        config_parameter="queen_style.receipt_show_invoice",
        default=True,
    )
    qs_receipt_show_customer = fields.Boolean(
        string="Show customer name",
        config_parameter="queen_style.receipt_show_customer",
        default=True,
    )
    qs_receipt_show_customer_phone = fields.Boolean(
        string="Show customer phone",
        config_parameter="queen_style.receipt_show_customer_phone",
        default=True,
    )
    qs_receipt_show_customer_address = fields.Boolean(
        string="Show customer address",
        config_parameter="queen_style.receipt_show_customer_address",
        default=True,
    )
    qs_receipt_show_sale_date = fields.Boolean(
        string="Show sale date",
        config_parameter="queen_style.receipt_show_sale_date",
        default=True,
    )
    qs_receipt_show_unit_price = fields.Boolean(
        string="Show unit price column",
        config_parameter="queen_style.receipt_show_unit_price",
        default=True,
    )
    qs_receipt_show_line_amount = fields.Boolean(
        string="Show line amount column",
        config_parameter="queen_style.receipt_show_line_amount",
        default=True,
    )
    qs_receipt_show_total = fields.Boolean(
        string="Show total",
        config_parameter="queen_style.receipt_show_total",
        default=True,
    )
    qs_receipt_show_deposit_row = fields.Boolean(
        string="Show deposit row",
        config_parameter="queen_style.receipt_show_deposit_row",
        default=True,
    )
    qs_receipt_show_due_row = fields.Boolean(
        string="Show arrears / amount due",
        config_parameter="queen_style.receipt_show_due_row",
        default=True,
    )
    qs_receipt_show_delivery = fields.Boolean(
        string="Show delivery line",
        config_parameter="queen_style.receipt_show_delivery",
        default=True,
    )
    qs_receipt_show_bank = fields.Boolean(
        string="Show bank / payment info",
        config_parameter="queen_style.receipt_show_bank",
        default=True,
    )
    qs_receipt_show_thanks = fields.Boolean(
        string="Show thank-you line",
        config_parameter="queen_style.receipt_show_thanks",
        default=True,
    )

    qs_receipt_bank_line_1 = fields.Char(
        string="Bank line 1", config_parameter="queen_style.receipt_bank_line_1"
    )
    qs_receipt_bank_line_2 = fields.Char(
        string="Bank line 2", config_parameter="queen_style.receipt_bank_line_2"
    )
    qs_receipt_bank_line_3 = fields.Char(
        string="Bank line 3", config_parameter="queen_style.receipt_bank_line_3"
    )
    qs_receipt_label_total = fields.Char(
        string="Label: Total",
        config_parameter="queen_style.receipt_label_total",
        default="សរុប / Total",
    )
    qs_receipt_label_deposit = fields.Char(
        string="Label: Deposit",
        config_parameter="queen_style.receipt_label_deposit",
        default="ប្រាក់កក់ (Deposit)",
    )
    qs_receipt_label_due = fields.Char(
        string="Label: Amount due / Arrears",
        config_parameter="queen_style.receipt_label_due",
        default="Arrears",
    )
    qs_receipt_thanks_text = fields.Char(
        string="Thank-you text",
        config_parameter="queen_style.receipt_thanks_text",
        default="Thanks for supporting us ❤️",
    )
    qs_receipt_footer_text = fields.Char(
        string="Extra footer text",
        config_parameter="queen_style.receipt_footer_text",
    )

    qs_label_size = fields.Selection(
        [("60x40", "60 x 40 mm"), ("50x30", "50 x 30 mm")],
        string="Label Size",
        config_parameter="queen_style.label_size",
        default="60x40",
    )
