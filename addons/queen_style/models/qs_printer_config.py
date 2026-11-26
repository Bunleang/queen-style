# -*- coding: utf-8 -*-
"""Receipt printer settings — WiFi (IP/port/DMZ) + Bluetooth + cutter."""
from odoo import _, api, fields, models
from odoo.exceptions import UserError

ICP_KEYS = {
    "enabled": "queen_style.printer_enabled",
    "mode": "queen_style.printer_mode",
    "wifi_host": "queen_style.printer_wifi_host",
    "wifi_port": "queen_style.printer_wifi_port",
    "auto_cut": "queen_style.printer_auto_cut",
    "cut_partial": "queen_style.printer_cut_partial",
    "paper_chars": "queen_style.printer_paper_chars",
    "feed_lines": "queen_style.printer_feed_lines",
    "bt_name_hint": "queen_style.printer_bt_name_hint",
    "show_bluetooth": "queen_style.printer_show_bluetooth",
}


class QsPrinterConfig(models.TransientModel):
    _name = "qs.printer.config"
    _description = "Queen Style Receipt Printer"
    _rec_name = "name"

    name = fields.Char(default="Receipt Printer", readonly=True)
    enabled = fields.Boolean(string="Enable thermal printing", default=True)
    mode = fields.Selection(
        [
            ("wifi", "WiFi / LAN (IP + port)"),
            ("bluetooth", "Bluetooth (phone / tablet / PC browser)"),
            ("both", "Both WiFi and Bluetooth"),
        ],
        string="Connection",
        default="both",
        required=True,
    )
    wifi_host = fields.Char(
        string="Printer IP / Host",
        help="Use the printer's LAN IP on the same WiFi (e.g. 192.168.1.100). "
        "Do not use your public/DMZ IP — Odoo talks to the printer from this server, "
        "and CGNAT/public IPs usually time out.",
    )
    wifi_port = fields.Integer(
        string="Port",
        default=9100,
        help="Usually 9100 (raw ESC/POS). Printer and this Odoo host must be on the same LAN.",
    )
    auto_cut = fields.Boolean(string="Auto cutter after print", default=True)
    cut_partial = fields.Boolean(
        string="Partial cut",
        help="Leave a small uncut tab (some cutters prefer this).",
    )
    paper_chars = fields.Selection(
        [("32", "58mm (~32 chars)"), ("42", "80mm (~42 chars)"), ("48", "80mm wide (~48)")],
        string="Paper width",
        default="42",
        required=True,
    )
    feed_lines = fields.Integer(string="Feed lines before cut", default=3)
    show_bluetooth = fields.Boolean(
        string="Show Print Bluetooth on kiosk",
        default=False,
        help="Off by default so kiosk only shows Print WiFi. "
        "Tick this to also show the Print Bluetooth button.",
    )
    bt_name_hint = fields.Char(
        string="Bluetooth name hint",
        help="Optional name hint (e.g. BlueTooth Printer / RPP02). "
        "Pairing is done in the browser (Chrome / Android / desktop).",
    )

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        icp = self.env["ir.config_parameter"].sudo()

        def flag(key, default=True):
            val = icp.get_param(key, default="True" if default else "False")
            return val in ("1", "True", "true")

        port = icp.get_param(ICP_KEYS["wifi_port"], default="9100")
        try:
            port = int(port)
        except (TypeError, ValueError):
            port = 9100
        feed = icp.get_param(ICP_KEYS["feed_lines"], default="3")
        try:
            feed = int(feed)
        except (TypeError, ValueError):
            feed = 3
        chars = icp.get_param(ICP_KEYS["paper_chars"], default="42") or "42"
        if chars not in ("32", "42", "48"):
            chars = "42"
        res.update(
            {
                "name": _("Receipt Printer"),
                "enabled": flag(ICP_KEYS["enabled"], default=False),
                "mode": icp.get_param(ICP_KEYS["mode"], default="both") or "both",
                "wifi_host": icp.get_param(ICP_KEYS["wifi_host"], default="") or "",
                "wifi_port": port,
                "auto_cut": flag(ICP_KEYS["auto_cut"], default=True),
                "cut_partial": flag(ICP_KEYS["cut_partial"], default=False),
                "paper_chars": chars,
                "feed_lines": feed,
                "show_bluetooth": flag(ICP_KEYS["show_bluetooth"], default=False),
                "bt_name_hint": icp.get_param(ICP_KEYS["bt_name_hint"], default="") or "",
            }
        )
        return res

    def action_save(self):
        self.ensure_one()
        icp = self.env["ir.config_parameter"].sudo()
        icp.set_param(ICP_KEYS["enabled"], "True" if self.enabled else "False")
        icp.set_param(ICP_KEYS["mode"], self.mode or "wifi")
        icp.set_param(ICP_KEYS["wifi_host"], (self.wifi_host or "").strip())
        icp.set_param(ICP_KEYS["wifi_port"], str(self.wifi_port or 9100))
        icp.set_param(ICP_KEYS["auto_cut"], "True" if self.auto_cut else "False")
        icp.set_param(ICP_KEYS["cut_partial"], "True" if self.cut_partial else "False")
        icp.set_param(ICP_KEYS["paper_chars"], self.paper_chars or "42")
        icp.set_param(ICP_KEYS["feed_lines"], str(self.feed_lines or 3))
        icp.set_param(
            ICP_KEYS["show_bluetooth"], "True" if self.show_bluetooth else "False"
        )
        icp.set_param(ICP_KEYS["bt_name_hint"], (self.bt_name_hint or "").strip())
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Printer"),
                "message": _("Printer settings saved."),
                "type": "success",
                "sticky": False,
            },
        }

    def action_test_wifi(self):
        self.ensure_one()
        self.action_save()
        if not self.enabled:
            raise UserError(_("Enable thermal printing first."))
        if self.mode == "bluetooth":
            raise UserError(_("Switch Connection to WiFi / LAN (or Both) to test TCP."))
        if not (self.wifi_host or "").strip():
            raise UserError(_("Enter Printer IP / Host."))
        payload = (
            b"\x1b@"
            + b"\x1ba\x01"
            + b"Queen Style\nPrinter OK\n"
            + b"\x1bd\x03"
        )
        if self.auto_cut:
            payload += b"\x1dV" + (b"\x01" if self.cut_partial else b"\x00")
        ok, msg = self.env["queen_style.escpos_service"].send_tcp(
            payload, host=self.wifi_host, port=self.wifi_port
        )
        if not ok:
            raise UserError(msg)
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Printer test"),
                "message": msg,
                "type": "success",
                "sticky": False,
            },
        }

    @api.model
    def action_open(self):
        """Open printer settings as a normal Configuration page (not Odoo Settings)."""
        wiz = self.create({})
        view = self.env.ref(
            "queen_style.view_qs_printer_config_form", raise_if_not_found=False
        )
        return {
            "type": "ir.actions.act_window",
            "name": _("Receipt Printer"),
            "res_model": "qs.printer.config",
            "res_id": wiz.id,
            "view_mode": "form",
            "views": [(view.id, "form")] if view else [(False, "form")],
            "target": "current",
            "context": {"form_view_initial_mode": "edit"},
        }

    @api.model
    def get_public_config(self):
        """JSON for kiosk (no secrets)."""
        cfg = self.env["queen_style.escpos_service"]._cfg()
        return {
            "enabled": cfg["enabled"],
            "mode": cfg["mode"],
            "wifi_host": cfg["host"],
            "wifi_port": cfg["port"],
            "auto_cut": cfg["auto_cut"],
            "bt_name_hint": self.env["ir.config_parameter"]
            .sudo()
            .get_param("queen_style.printer_bt_name_hint", default="")
            or "",
            "wifi_ok": bool(cfg["host"]),
            # Web Bluetooth: Chrome / Edge / Android. Not iOS Safari.
            "bluetooth_browser": True,
        }
