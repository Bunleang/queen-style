# -*- coding: utf-8 -*-
"""Standalone Telegram configuration form (Configuration → Telegram)."""
from odoo import _, api, fields, models
from odoo.exceptions import UserError

ICP_KEYS = {
    "enabled": "queen_style.telegram_enabled",
    "bot_token": "queen_style.telegram_bot_token",
    "chat_orders": "queen_style.telegram_chat_orders",
    "chat_vendor": "queen_style.telegram_chat_vendor",
    "chat_delivery": "queen_style.telegram_chat_delivery",
    "web_base_url": "queen_style.telegram_web_base_url",
    "summary_chat_id": "queen_style.telegram_summary_chat_id",
    "auto_new_order": "queen_style.telegram_auto_new_order",
    "auto_urgent": "queen_style.telegram_auto_urgent",
    "auto_vendor_ordered": "queen_style.telegram_auto_vendor_ordered",
    "auto_arrived": "queen_style.telegram_auto_arrived",
    "auto_delivering": "queen_style.telegram_auto_delivering",
    "auto_delivered": "queen_style.telegram_auto_delivered",
}


class QsTelegramConfig(models.TransientModel):
    _name = "qs.telegram.config"
    _description = "Queen Style Telegram Configuration"
    _rec_name = "name"

    name = fields.Char(default="Telegram Notifications", readonly=True)
    enabled = fields.Boolean(string="Enable Telegram Notifications")
    bot_token = fields.Char(string="Bot Token")
    chat_orders = fields.Char(
        string="① Customer Orders Group",
        help="Telegram group for new orders & arrived alerts.",
    )
    chat_vendor = fields.Char(
        string="② Vendor Orders Group",
        help="Telegram group when purchased from vendor.",
    )
    chat_delivery = fields.Char(
        string="③ Delivery Group",
        help="Telegram group for out-for-delivery, payment photos, delivered.",
    )
    web_base_url = fields.Char(
        string="Public web URL (Telegram Open buttons)",
        help="URL phones can open, e.g. https://your-domain.com — required if Odoo runs on localhost.",
    )
    summary_chat_id = fields.Char(string="Daily Summary Chat ID")
    auto_new_order = fields.Boolean(string="New Order confirmed", default=True)
    auto_urgent = fields.Boolean(string="Urgent orders (always)", default=True)
    auto_vendor_ordered = fields.Boolean(string="Purchased from Vendor", default=True)
    auto_arrived = fields.Boolean(string="Arrived in Phnom Penh", default=True)
    auto_delivering = fields.Boolean(string="Out for Delivery", default=True)
    auto_delivered = fields.Boolean(string="Delivered", default=True)
    test_channel = fields.Selection(
        [
            ("orders", "Customer Orders group"),
            ("vendor", "Vendor Orders group"),
            ("delivery", "Delivery group"),
        ],
        string="Test target",
        default="orders",
    )

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        icp = self.env["ir.config_parameter"].sudo()

        def flag(key, default=True):
            val = icp.get_param(key, default="True" if default else "False")
            return val in ("1", "True", "true")

        # Migrate legacy single chat_id into orders if new keys empty
        legacy = icp.get_param("queen_style.telegram_chat_id", default="") or ""
        orders = icp.get_param(ICP_KEYS["chat_orders"], default="") or legacy
        res.update(
            {
                "name": _("Telegram Notifications"),
                "enabled": flag(ICP_KEYS["enabled"], default=False),
                "bot_token": icp.get_param(ICP_KEYS["bot_token"], default="") or "",
                "chat_orders": orders,
                "chat_vendor": icp.get_param(ICP_KEYS["chat_vendor"], default="") or "",
                "chat_delivery": icp.get_param(ICP_KEYS["chat_delivery"], default="")
                or "",
                "web_base_url": icp.get_param(ICP_KEYS["web_base_url"], default="")
                or icp.get_param("web.base.url", default="")
                or "",
                "summary_chat_id": icp.get_param(ICP_KEYS["summary_chat_id"], default="")
                or "",
                "auto_new_order": flag(ICP_KEYS["auto_new_order"]),
                "auto_urgent": flag(ICP_KEYS["auto_urgent"]),
                "auto_vendor_ordered": flag(ICP_KEYS["auto_vendor_ordered"]),
                "auto_arrived": flag(ICP_KEYS["auto_arrived"]),
                "auto_delivering": flag(ICP_KEYS["auto_delivering"]),
                "auto_delivered": flag(ICP_KEYS["auto_delivered"]),
            }
        )
        return res

    def _save_to_icp(self):
        self.ensure_one()
        icp = self.env["ir.config_parameter"].sudo()
        icp.set_param(ICP_KEYS["enabled"], "True" if self.enabled else "False")
        icp.set_param(ICP_KEYS["bot_token"], self.bot_token or "")
        icp.set_param(ICP_KEYS["chat_orders"], self.chat_orders or "")
        icp.set_param(ICP_KEYS["chat_vendor"], self.chat_vendor or "")
        icp.set_param(ICP_KEYS["chat_delivery"], self.chat_delivery or "")
        icp.set_param(ICP_KEYS["web_base_url"], (self.web_base_url or "").rstrip("/"))
        # Keep legacy key in sync with orders group for older code paths
        icp.set_param("queen_style.telegram_chat_id", self.chat_orders or "")
        icp.set_param(ICP_KEYS["summary_chat_id"], self.summary_chat_id or "")
        for field, key in (
            ("auto_new_order", ICP_KEYS["auto_new_order"]),
            ("auto_urgent", ICP_KEYS["auto_urgent"]),
            ("auto_vendor_ordered", ICP_KEYS["auto_vendor_ordered"]),
            ("auto_arrived", ICP_KEYS["auto_arrived"]),
            ("auto_delivering", ICP_KEYS["auto_delivering"]),
            ("auto_delivered", ICP_KEYS["auto_delivered"]),
        ):
            icp.set_param(key, "True" if getattr(self, field) else "False")

    def action_save(self):
        self.ensure_one()
        self._save_to_icp()
        # Simple notification only — nested act_window without "views" crashes web client.
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Telegram"),
                "message": _("Settings saved."),
                "type": "success",
                "sticky": False,
            },
        }

    def action_test(self):
        self.ensure_one()
        self._save_to_icp()
        tg = self.env["queen_style.telegram_service"]
        if not self.enabled:
            raise UserError(_("Turn on Enable Telegram Notifications first."))
        if not self.bot_token:
            raise UserError(_("Please set Bot Token first."))
        channel = self.test_channel or "orders"
        chat = {
            "orders": self.chat_orders,
            "vendor": self.chat_vendor,
            "delivery": self.chat_delivery,
        }.get(channel)
        if not chat:
            raise UserError(_("Please set the Chat ID for the selected group first."))
        ok = tg.send_test(channel=channel)
        if not ok:
            raise UserError(
                _(
                    "Telegram test failed. Check Bot Token, Chat ID, and that the "
                    "bot is added to the group."
                )
            )
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Telegram"),
                "message": _("Test message sent to %s group.")
                % dict(self._fields["test_channel"].selection).get(channel, channel),
                "type": "success",
                "sticky": False,
            },
        }

    @api.model
    def action_open(self):
        wiz = self.create({"name": _("Telegram Notifications")})
        return {
            "type": "ir.actions.act_window",
            "name": _("Telegram Notifications"),
            "res_model": "qs.telegram.config",
            "res_id": wiz.id,
            "view_mode": "form",
            "views": [(False, "form")],
            "target": "current",
            "context": {"form_view_initial_mode": "edit"},
        }
