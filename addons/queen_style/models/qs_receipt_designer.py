# -*- coding: utf-8 -*-
from odoo import api, models

RECEIPT_SETTING_KEYS = {
    "receipt_shop_name": "QUEEN-STYLE",
    "receipt_shop_address": "Borey Bunly D79, Street BL02, Phnom Penh",
    "receipt_shop_phone": "077630939",
    "receipt_title": "វិក័យប័ត្រ / Invoice",
    "receipt_invoice_label": "Invoice No",
    "receipt_logo_mm": "11",
    "receipt_qr_mm": "16",
    "receipt_print_qr_pct": "82",
    "receipt_section_order": "header,info,lines,delivery,totals,pay,thanks",
    "receipt_show_logo": "True",
    "receipt_show_shop_name": "True",
    "receipt_show_address": "True",
    "receipt_show_phone": "False",
    "receipt_show_title": "True",
    "receipt_show_invoice": "True",
    "receipt_show_customer": "True",
    "receipt_show_customer_phone": "True",
    "receipt_show_customer_address": "False",
    "receipt_show_sale_date": "True",
    "receipt_show_unit_price": "True",
    "receipt_show_line_amount": "True",
    "receipt_show_total": "True",
    "receipt_show_deposit_row": "True",
    "receipt_show_due_row": "True",
    "receipt_show_delivery": "True",
    "receipt_show_remark": "True",
    "receipt_show_bank": "True",
    "receipt_show_qr": "True",
    "receipt_show_thanks": "True",
    "receipt_bank_line_1": "Account Name: Sok Dani",
    "receipt_bank_line_2": "ABA: 001 560 546 (USD)",
    "receipt_bank_line_3": "ACLEDA: 077 630 939 (USD/Riel)",
    "receipt_bank_font_px": "11",
    "receipt_bank_line_height": "1.55",
    "receipt_label_total": "សរុប / Total",
    "receipt_label_deposit": "ប្រាក់កក់ (Deposit)",
    "receipt_label_due": "នៅខ្វះ (Amount Due)",
    "receipt_label_remark": "Remark",
    "receipt_qr_caption": "Scan Pay",
    "receipt_thanks_text": "Thanks for supporting us ❤️",
    "receipt_footer_text": "",
}

# Delivery note (80mm) — courier slip (does NOT change receipt printer).
DN_SETTING_KEYS = {
    "dn_title": "ប័ណ្ណដឹកជញ្ជូន / Delivery Note",
    "dn_section_order": "header,info,lines,delivery,thanks",
    "dn_show_logo": "True",
    "dn_show_shop_name": "True",
    "dn_show_address": "True",
    "dn_show_shop_phone": "True",
    "dn_show_title": "True",
    "dn_show_order": "True",
    "dn_show_customer": "True",
    "dn_show_customer_phone": "True",
    "dn_show_customer_address": "True",
    "dn_show_delivery_man": "False",
    "dn_show_sale_date": "False",
    "dn_show_size": "False",
    "dn_show_delivery": "False",
    "dn_show_remark": "True",
    "dn_show_thanks": "True",
    "dn_show_sign": "False",
    "dn_label_remark": "Remark",
    "dn_thanks_text": "Thanks for supporting us ❤️",
}

ALL_SETTING_KEYS = {**RECEIPT_SETTING_KEYS, **DN_SETTING_KEYS}
BOOL_KEYS = {
    k
    for k in ALL_SETTING_KEYS
    if k.startswith("receipt_show_") or k.startswith("dn_show_")
}


class QsPreorderReceiptDesigner(models.Model):
    _inherit = "qs.preorder"

    @api.model
    def get_receipt_designer_data(self):
        ICP = self.env["ir.config_parameter"].sudo()
        settings = {}
        for key, default in ALL_SETTING_KEYS.items():
            full = "queen_style.%s" % key
            raw = ICP.get_param(full, default)
            if key in BOOL_KEYS:
                settings[key] = str(raw).lower() in ("1", "true", "yes")
            else:
                settings[key] = raw if raw not in (None, False) else default

        order = self.search([], order="id desc", limit=1)
        if order:
            sample = order.get_receipt_layout()
            sample_dn = order.get_delivery_note_layout()
            sample_order_name = order.name
        else:
            sample = self._sample_receipt_layout(settings)
            sample_dn = self._sample_delivery_note_layout(settings)
            sample_order_name = "QS-SAMPLE"

        company = self.env.company

        def _uri(data):
            if not data:
                return False
            if isinstance(data, bytes):
                data = data.decode()
            try:
                import base64 as _b64

                head = _b64.b64decode(data[:64], validate=False)[:4]
            except Exception:
                head = b""
            mime = "image/jpeg" if head[:2] == b"\xff\xd8" else "image/png"
            if head[:4] == b"GIF8":
                mime = "image/gif"
            return "data:%s;base64,%s" % (mime, data)

        return {
            "settings": settings,
            "sample": sample,
            "sample_dn": sample_dn,
            "sample_order_name": sample_order_name,
            "logo_uri": _uri(company.qs_receipt_logo) or _uri(company.logo) or sample.get("logo_uri"),
            "qr_uri": _uri(company.qs_receipt_qr) or sample.get("qr_uri"),
            "company_id": company.id,
            "section_keys": [
                {"key": "header", "label": "Header (logo + shop)"},
                {"key": "info", "label": "Title / customer / date"},
                {"key": "lines", "label": "Products table"},
                {"key": "delivery", "label": "Delivery + Remark"},
                {"key": "totals", "label": "Totals"},
                {"key": "pay", "label": "Banks + QR"},
                {"key": "thanks", "label": "Thank you"},
            ],
            "dn_section_keys": [
                {"key": "header", "label": "Header (logo + shop + phone)"},
                {"key": "info", "label": "Title / customer (large)"},
                {"key": "lines", "label": "Item count (1 Item…)"},
                {"key": "delivery", "label": "Remark only"},
                {"key": "thanks", "label": "Thank you"},
            ],
        }

    @api.model
    def save_receipt_settings(self, settings):
        if not isinstance(settings, dict):
            return False
        ICP = self.env["ir.config_parameter"].sudo()
        for key, default in ALL_SETTING_KEYS.items():
            if key not in settings:
                continue
            val = settings[key]
            if key in BOOL_KEYS:
                val = "True" if val else "False"
            elif val is None:
                val = default
            else:
                val = str(val)
            ICP.set_param("queen_style.%s" % key, val)
        return True

    @api.model
    def save_receipt_image(self, kind, image_b64):
        """Upload logo or payment QR from the designer (kind: logo|qr)."""
        company = self.env.company
        if kind == "logo":
            company.write({"qs_receipt_logo": image_b64 or False})
        elif kind == "qr":
            company.write({"qs_receipt_qr": image_b64 or False})
        else:
            return False
        return True

    @api.model
    def _sample_receipt_layout(self, settings):
        return {
            "shop_name": settings.get("receipt_shop_name") or "QUEEN-STYLE",
            "shop_address": settings.get("receipt_shop_address")
            or "Borey Bunly D79, Street BL02, Phnom Penh",
            "shop_phone": settings.get("receipt_shop_phone") or "077630939",
            "title": settings.get("receipt_title") or "វិក័យប័ត្រ / Invoice",
            "invoice_label": settings.get("receipt_invoice_label") or "Invoice No",
            "invoice_no": "QS-00076",
            "customer_name": "sim",
            "customer_address": "",
            "customer_phone": "0221",
            "sale_date": "19-11-2026 14:20",
            "remark": "",
            "lines": [
                {"no": 1, "product": "BYDI (S)", "qty": 1, "unit_price": "150", "amount": "150"},
            ],
            "label_total": settings.get("receipt_label_total") or "សរុប / Total",
            "label_deposit": settings.get("receipt_label_deposit") or "ប្រាក់កក់ (Deposit)",
            "label_due": settings.get("receipt_label_due") or "នៅខ្វះ (Amount Due)",
            "label_remark": settings.get("receipt_label_remark") or "Remark",
            "qr_caption": settings.get("receipt_qr_caption") or "Scan Pay",
            "total_disp": "$150",
            "deposit_disp": "$45",
            "arrears_disp": "$105",
            "delivery_free": True,
            "delivery_fee_disp": "$0",
            "thanks_text": settings.get("receipt_thanks_text") or "Thanks for supporting us ❤️",
            "banks": [
                b
                for b in [
                    settings.get("receipt_bank_line_1"),
                    settings.get("receipt_bank_line_2"),
                    settings.get("receipt_bank_line_3"),
                ]
                if b
            ]
            or [
                "Account Name: Sok Dani",
                "ABA: 001 560 546 (USD)",
                "ACLEDA: 077 630 939 (USD/Riel)",
            ],
            "logo_uri": False,
            "qr_uri": False,
            "logo_mm": 11,
            "qr_mm": 16,
        }

    @api.model
    def _sample_delivery_note_layout(self, settings):
        item_count = 1
        item_label = "1 Item" if item_count == 1 else "%s Items" % item_count
        return {
            "shop_name": settings.get("receipt_shop_name") or "QUEEN-STYLE",
            "shop_address": settings.get("receipt_shop_address")
            or "Borey Bunly D79, Street BL02, Phnom Penh",
            "shop_phone": settings.get("receipt_shop_phone") or "077630939",
            "title": settings.get("dn_title") or "ប័ណ្ណដឹកជញ្ជូន / Delivery Note",
            "invoice_no": "QS-00076",
            "customer_name": "sim",
            "customer_address": "Phnom Penh",
            "customer_phone": "0221",
            "delivery_man": "",
            "sale_date": "19-11-2026 14:20",
            "remark": "",
            "item_count": item_count,
            "item_count_label": item_label,
            "lines": [],
            "label_remark": settings.get("dn_label_remark") or "Remark",
            "thanks_text": settings.get("dn_thanks_text")
            or "Thanks for supporting us ❤️",
            "delivery_free": True,
            "logo_uri": False,
            "logo_mm": 11,
            "sections": ["header", "info", "lines", "delivery", "thanks"],
            "show_logo": True,
            "show_shop_name": True,
            "show_address": True,
            "show_shop_phone": True,
            "show_title": True,
            "show_order": True,
            "show_customer": True,
            "show_customer_phone": True,
            "show_customer_address": True,
            "show_delivery_man": False,
            "show_sale_date": False,
            "show_size": False,
            "show_delivery": False,
            "show_remark": True,
            "show_thanks": True,
            "show_sign": False,
        }

    def get_delivery_note_layout(self):
        """Courier slip layout — large customer block, item count only.
        Does not change the sales receipt printer layout."""
        self.ensure_one()
        ICP = self.env["ir.config_parameter"].sudo()

        def param(key, default=""):
            val = ICP.get_param(key, default)
            return val if val not in (None, False) else default

        def flag(key, default=True):
            raw = ICP.get_param(key, "True" if default else "False")
            return str(raw).lower() in ("1", "true", "yes")

        R = self.get_receipt_layout()
        default_order = "header,info,lines,delivery,thanks"
        raw_order = param("queen_style.dn_section_order", default_order)
        allowed = {"header", "info", "lines", "delivery", "thanks"}
        sections = []
        for part in (raw_order or default_order).split(","):
            key = part.strip().lower()
            if key == "sign":
                continue
            if key in allowed and key not in sections:
                sections.append(key)
        for key in default_order.split(","):
            if key not in sections:
                sections.append(key)

        item_count = int(sum(self.line_ids.mapped("qty") or [0]) or 0)
        if item_count <= 0:
            item_count = len(self.line_ids)
        if item_count == 1:
            item_label = "1 Item"
        else:
            item_label = "%s Items" % item_count

        # List dresses with Arrived / Not yet (same status as receipt)
        dn_lines = []
        for row in self.get_kiosk_line_balances():
            dn_lines.append(
                {
                    "label": row["label"],
                    "status": row["progress_label"],
                    "is_arrived": row["is_arrived"],
                }
            )

        thanks = param("queen_style.dn_thanks_text", "") or "Thanks for supporting us ❤️"
        shop_phone = R.get("shop_phone") or param(
            "queen_style.receipt_shop_phone", "077630939"
        )

        logo_mm = R.get("logo_mm") or 11
        thermal = bool(self.env.context.get("qs_thermal_print"))
        if thermal:
            logo_mm = max(int(logo_mm or 11), 22)

        # Remark = courier (J&T / VET / Capitol / Guide) + tracking / ship note
        courier_short = {
            "jt": "J&T",
            "vet": "VET",
            "capitol": "Capitol",
            "guide": "Delivery Guide",
            "other": "Other courier",
        }
        method = self.shipping_method or ""
        courier = courier_short.get(
            method,
            dict(self._fields["shipping_method"].selection).get(method, "") if method else "",
        )
        remark_bits = []
        if courier:
            remark_bits.append(courier)
        if (self.delivery_reference or "").strip():
            remark_bits.append((self.delivery_reference or "").strip())
        if (self.ship_remark or "").strip():
            remark_bits.append((self.ship_remark or "").strip())
        remark = " · ".join(remark_bits)

        # Always show remark block on delivery note (courier)
        show_remark = flag("queen_style.dn_show_remark", True)
        show_delivery_sec = flag("queen_style.dn_show_delivery", True) or show_remark
        if show_delivery_sec and "delivery" not in sections:
            sections.append("delivery")

        return {
            "thermal": thermal,
            "shop_name": R.get("shop_name"),
            "shop_address": R.get("shop_address"),
            "shop_phone": shop_phone,
            "logo_uri": R.get("logo_uri"),
            "logo_mm": logo_mm,
            "title": param(
                "queen_style.dn_title", "ប័ណ្ណដឹកជញ្ជូន / Delivery Note"
            ),
            "invoice_no": self.name,
            "customer_name": self.partner_id.name or "",
            "customer_address": self.address or "",
            "customer_phone": self.phone or "",
            "delivery_man": self.delivery_man_id.name if self.delivery_man_id else "",
            "sale_date": R.get("sale_date"),
            "remark": remark,
            "courier": courier,
            "item_count": item_count,
            "item_count_label": item_label,
            "lines": dn_lines,
            "label_remark": param("queen_style.dn_label_remark", "Remark"),
            "thanks_text": thanks,
            "delivery_free": self.delivery_type == "free",
            "sections": sections,
            "show_logo": flag("queen_style.dn_show_logo", True),
            "show_shop_name": flag("queen_style.dn_show_shop_name", True),
            "show_address": flag("queen_style.dn_show_address", True),
            "show_shop_phone": flag("queen_style.dn_show_shop_phone", True),
            "show_title": flag("queen_style.dn_show_title", True),
            "show_order": flag("queen_style.dn_show_order", True),
            "show_customer": flag("queen_style.dn_show_customer", True),
            "show_customer_phone": flag("queen_style.dn_show_customer_phone", True),
            "show_customer_address": flag("queen_style.dn_show_customer_address", True),
            "show_delivery_man": flag("queen_style.dn_show_delivery_man", False),
            "show_sale_date": flag("queen_style.dn_show_sale_date", False),
            "show_size": False,
            "show_delivery": show_delivery_sec,
            "show_remark": show_remark,
            "show_thanks": flag("queen_style.dn_show_thanks", True),
            "show_sign": False,
        }
