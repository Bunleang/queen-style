# -*- coding: utf-8 -*-
"""Queen Style Telegram notifications — 3 groups: Orders / Vendor / Delivery."""
import html
import json
import logging

import requests

from odoo import fields, models

_logger = logging.getLogger(__name__)

TELEGRAM_API_URL = "https://api.telegram.org/bot{token}/sendMessage"
TELEGRAM_PHOTO_URL = "https://api.telegram.org/bot{token}/sendPhoto"
TIMEOUT_SECONDS = 15

# State → (auto flag, method, telegram channel)
STATE_NOTIFY = {
    "ordered": ("queen_style.telegram_auto_new_order", "send_new_order", "orders"),
    "vendor_ordered": (
        "queen_style.telegram_auto_vendor_ordered",
        "send_vendor_ordered",
        "vendor",
    ),
    "arrived": ("queen_style.telegram_auto_arrived", "send_arrived", "orders"),
    "delivering": (
        "queen_style.telegram_auto_delivering",
        "send_delivering",
        "delivery",
    ),
    "delivered": (
        "queen_style.telegram_auto_delivered",
        "send_delivered",
        "delivery",
    ),
}

CHANNEL_PARAMS = {
    "orders": "queen_style.telegram_chat_orders",
    "vendor": "queen_style.telegram_chat_vendor",
    "delivery": "queen_style.telegram_chat_delivery",
}


class TelegramService(models.AbstractModel):
    """Thin wrapper around the Telegram Bot API.

    Never raises: a Telegram failure must not block the business flow.
    """

    _name = "queen_style.telegram_service"
    _description = "Queen Style Telegram Service"

    def _get_param(self, key, default=""):
        return self.env["ir.config_parameter"].sudo().get_param(key, default=default)

    def _flag(self, key):
        return self._get_param(key) in ("1", "True", "true")

    def is_enabled(self):
        return self._flag("queen_style.telegram_enabled")

    def _chat_for(self, channel):
        """Resolve chat id for orders / vendor / delivery.

        Vendor & Delivery never fall back to the Orders (pre-order) group —
        VENDOR PURCHASED / delivery alerts only go to their own group.
        Orders may still use the legacy single chat_id.
        """
        channel = channel or "orders"
        key = CHANNEL_PARAMS.get(channel)
        chat = self._get_param(key) if key else ""
        if not chat and channel == "orders":
            # Legacy single chat id → Orders group only
            chat = self._get_param("queen_style.telegram_chat_id")
        return (chat or "").strip()

    def _shop_name(self):
        return (
            self._get_param("queen_style.receipt_shop_name")
            or self.env.company.name
            or "Queen Style"
        )

    def _esc(self, value):
        return html.escape(str(value or ""), quote=False)

    def _money(self, amount):
        try:
            return "%.2f" % (float(amount) or 0.0)
        except (TypeError, ValueError):
            return "0.00"

    def _fmt_date(self, value):
        if not value:
            return "—"
        if isinstance(value, str):
            return value
        try:
            from datetime import datetime, date

            # Datetime → Cambodia 12-hour AM/PM; Date → day only
            if isinstance(value, datetime):
                return self.env["qs.preorder"]._qs_format_datetime_ampm(value) or "—"
            if isinstance(value, date):
                return value.strftime("%d %b %Y")
            return str(value)
        except Exception:
            return str(value)

    def _order_lines_html(self, order, lines=None):
        bits = []
        for line in lines if lines is not None else order.line_ids:
            brand = line.brand_id.name if line.brand_id else "—"
            size = (line.size or "—").upper()
            bits.append(
                "· %s · Size %s · Qty %s · %s$"
                % (
                    self._esc(brand),
                    self._esc(size),
                    int(line.qty or 0),
                    self._money(line.manual_price),
                )
            )
        return "\n".join(bits) if bits else "· —"

    def _delivery_text(self, order):
        if order.delivery_type == "free":
            return "Free delivery"
        return "Delivery fee: %s$" % self._money(order.delivery_fee)

    def _source_label(self, order):
        """Facebook / Telegram / Instagram / Other."""
        field = order._fields.get("order_source")
        if not field or not order.order_source:
            return "—"
        return dict(field.selection).get(order.order_source, order.order_source)

    def _source_icon(self, order):
        icons = {
            "facebook": "📘",
            "telegram": "✈️",
            "instagram": "📷",
            "other": "💬",
        }
        return icons.get(order.order_source or "", "💬")

    def _urgent_line(self, order):
        if order.is_urgent:
            return "⚡ Priority: <b>URGENT</b> 🔴"
        return "⚡ Priority: Normal"

    def _source_line(self, order):
        return "%s From: <b>%s</b>" % (
            self._source_icon(order),
            self._esc(self._source_label(order)),
        )

    def _header(self, emoji, title):
        shop = self._esc(self._shop_name())
        return "<b>%s %s</b>\n<i>%s</i>\n" % (emoji, self._esc(title), shop)

    def _customer_block(self, order):
        return (
            "👤 <b>%s</b>\n"
            "📞 %s\n"
            "📍 %s"
            % (
                self._esc(order.partner_id.name if order.partner_id else "—"),
                self._esc(order.phone or "—"),
                self._esc((order.address or "—").replace("\n", ", ")),
            )
        )

    def _money_block(self, order):
        return (
            "💵 Total <b>%s$</b>  ·  Deposit %s$  ·  Due <b>%s$</b>"
            % (
                self._money(order.total),
                self._money(order.deposit_total),
                self._money(order.amount_due),
            )
        )

    def _web_base_url(self):
        """Public URL phones can open (set in Telegram config if not localhost)."""
        custom = (self._get_param("queen_style.telegram_web_base_url") or "").strip()
        if custom:
            return custom.rstrip("/")
        base = (self._get_param("web.base.url") or "").rstrip("/")
        return base

    def _is_public_http_url(self, url):
        """Telegram rejects localhost / private URLs on inline keyboard buttons."""
        if not url:
            return False
        lower = url.lower()
        if not (lower.startswith("http://") or lower.startswith("https://")):
            return False
        blocked = (
            "://localhost",
            "://127.0.0.1",
            "://0.0.0.0",
            "://[::1]",
        )
        return not any(b in lower for b in blocked)

    def _action_list_url(self, xmlid, model):
        base = self._web_base_url()
        if not base:
            return ""
        action = self.env.ref(xmlid, raise_if_not_found=False)
        if action:
            return "%s/web#action=%s&model=%s&view_type=list" % (base, action.id, model)
        return "%s/web#model=%s&view_type=list" % (base, model)

    def _action_form_url(self, xmlid, model, res_id):
        base = self._web_base_url()
        if not base or not res_id:
            return ""
        action = self.env.ref(xmlid, raise_if_not_found=False)
        if action:
            return "%s/web#id=%s&action=%s&model=%s&view_type=form" % (
                base,
                res_id,
                action.id,
                model,
            )
        return "%s/web#id=%s&model=%s&view_type=form" % (base, res_id, model)

    def _order_form_url(self, order):
        if not order or not order.id:
            return ""
        return self._action_form_url(
            "queen_style.action_qs_preorder", "qs.preorder", order.id
        )

    def _order_list_url(self):
        return self._action_list_url("queen_style.action_qs_preorder", "qs.preorder")

    def _vendor_payment_form_url(self, payment):
        if not payment or not payment.id:
            return ""
        return self._action_form_url(
            "queen_style.action_qs_vendor_payment",
            "qs.vendor.payment",
            payment.id,
        )

    def _vendor_payment_list_url(self):
        return self._action_list_url(
            "queen_style.action_qs_vendor_payment", "qs.vendor.payment"
        )

    def _kiosk_order_url(self, order):
        base = self._web_base_url()
        if not base or not order or not order.id:
            return ""
        return "%s/qs/kiosk/order/%s" % (base, order.id)

    def _open_links_html(self, order=None, payment=None):
        """Clickable open links at the bottom of the message."""
        base = self._web_base_url()
        if not base:
            return ""
        bits = []
        if payment:
            form_url = self._vendor_payment_form_url(payment)
            list_url = self._vendor_payment_list_url()
            if form_url:
                bits.append(
                    '📂 <a href="%s">Open payment</a>' % self._esc(form_url)
                )
            if list_url:
                bits.append(
                    '📋 <a href="%s">Open payment list</a>' % self._esc(list_url)
                )
        elif order:
            form_url = self._order_form_url(order)
            list_url = self._order_list_url()
            kiosk_url = self._kiosk_order_url(order)
            if form_url:
                bits.append('📂 <a href="%s">Open order</a>' % self._esc(form_url))
            if list_url:
                bits.append(
                    '📋 <a href="%s">Open order list</a>' % self._esc(list_url)
                )
            if kiosk_url:
                bits.append(
                    '📱 <a href="%s">Open in kiosk</a>' % self._esc(kiosk_url)
                )
        else:
            list_url = self._order_list_url()
            if list_url:
                bits.append('📋 <a href="%s">Open list</a>' % self._esc(list_url))
        if not bits:
            return ""
        return "\n────────────────\n" + "\n".join(bits)

    def _inline_keyboard(self, order=None, payment=None):
        """Amru-style full-width URL buttons (Telegram adds the ↗ icon).

        Requires a public http(s) host — Telegram rejects localhost / LAN IPs.
        """
        base = self._web_base_url()
        if not base or not (
            base.lower().startswith("http://") or base.lower().startswith("https://")
        ):
            return None
        rows = []
        if payment:
            list_url = self._vendor_payment_list_url()
            form_url = self._vendor_payment_form_url(payment)
            # Primary = list (like Amru "Review and approve in dashboard")
            if list_url:
                rows.append([{"text": "Open payment list", "url": list_url}])
            if form_url:
                rows.append([{"text": "Open payment", "url": form_url}])
        elif order:
            list_url = self._order_list_url()
            form_url = self._order_form_url(order)
            if list_url:
                rows.append([{"text": "Open order list", "url": list_url}])
            if form_url:
                rows.append([{"text": "Open order", "url": form_url}])
        else:
            list_url = self._order_list_url()
            if list_url:
                rows.append([{"text": "Open order list", "url": list_url}])
        if not rows:
            return None
        return {"inline_keyboard": rows}

    def send_message(
        self,
        text,
        chat_id=None,
        channel=None,
        parse_mode="HTML",
        order=None,
        payment=None,
        with_open_links=True,
    ):
        """Send text. Use channel=orders|vendor|delivery or explicit chat_id."""
        if not self.is_enabled():
            return False
        token = self._get_param("queen_style.telegram_bot_token")
        chat_id = chat_id or self._chat_for(channel or "orders")
        if not token or not chat_id:
            _logger.warning("Queen Style Telegram: bot token or chat id not configured.")
            return False
        body = text
        reply_markup = None
        if with_open_links:
            # Real ↗ buttons when public URL is set (Amru style).
            # Localhost → Telegram blocks buttons; fall back to text links.
            if self._is_public_http_url(self._web_base_url()):
                reply_markup = self._inline_keyboard(order=order, payment=payment)
                body = text
            else:
                body = text + self._open_links_html(order=order, payment=payment)
        payload = {"chat_id": chat_id, "text": body, "disable_web_page_preview": True}
        if parse_mode:
            payload["parse_mode"] = parse_mode
        if reply_markup:
            payload["reply_markup"] = reply_markup
        try:
            response = requests.post(
                TELEGRAM_API_URL.format(token=token),
                json=payload,
                timeout=TIMEOUT_SECONDS,
            )
            if not response.ok:
                detail = ""
                try:
                    detail = response.json().get("description") or response.text
                except Exception:
                    detail = response.text
                _logger.warning("Queen Style Telegram send failed: %s", detail)
                if reply_markup:
                    # Keep Amru look if possible; else text links.
                    payload.pop("reply_markup", None)
                    payload["text"] = text + self._open_links_html(
                        order=order, payment=payment
                    )
                    response = requests.post(
                        TELEGRAM_API_URL.format(token=token),
                        json=payload,
                        timeout=TIMEOUT_SECONDS,
                    )
                    response.raise_for_status()
                    return True
                response.raise_for_status()
            return True
        except requests.RequestException as exc:
            _logger.warning("Queen Style Telegram send failed: %s", exc)
            return False

    def send_photo(
        self,
        image_bytes,
        caption="",
        chat_id=None,
        channel="delivery",
        order=None,
        payment=None,
    ):
        """Send a photo (e.g. payment proof) to a Telegram group."""
        if not self.is_enabled() or not image_bytes:
            return False
        token = self._get_param("queen_style.telegram_bot_token")
        chat_id = chat_id or self._chat_for(channel)
        if not token or not chat_id:
            return False
        use_buttons = self._is_public_http_url(self._web_base_url())
        full_caption = caption or ""
        if not use_buttons:
            full_caption = full_caption + self._open_links_html(
                order=order, payment=payment
            )
        data = {
            "chat_id": chat_id,
            "caption": full_caption[:1024],
            "parse_mode": "HTML",
        }
        if use_buttons:
            markup = self._inline_keyboard(order=order, payment=payment)
            if markup:
                data["reply_markup"] = json.dumps(markup)
        try:
            response = requests.post(
                TELEGRAM_PHOTO_URL.format(token=token),
                data=data,
                files={"photo": ("payment.jpg", image_bytes, "image/jpeg")},
                timeout=TIMEOUT_SECONDS,
            )
            response.raise_for_status()
            return True
        except requests.RequestException as exc:
            _logger.warning("Queen Style Telegram photo send failed: %s", exc)
            return False

    def notify_state(self, order, new_state):
        """Dispatch auto notification for a workflow state change."""
        if not self.is_enabled():
            return False
        if new_state == "ordered" and order.is_urgent and self._flag(
            "queen_style.telegram_auto_urgent"
        ):
            return self.send_new_order(order, force=True)

        meta = STATE_NOTIFY.get(new_state)
        if not meta:
            return False
        param, method, _channel = meta
        if not self._flag(param):
            return False
        return getattr(self, method)(order)

    def send_test(self, chat_id=None, channel=None):
        label = (channel or "orders").title()
        text = (
            self._header("✅", "Telegram connected · %s" % label)
            + "Configuration looks good.\n"
            + "Time: <code>%s</code>"
            % self._esc(fields.Datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        )
        return self.send_message(
            text, chat_id=chat_id, channel=channel or "orders", with_open_links=True
        )

    def send_new_order(self, order, force=False):
        if not force and not self._flag("queen_style.telegram_auto_new_order"):
            if not (
                order.is_urgent and self._flag("queen_style.telegram_auto_urgent")
            ):
                return False
        urgent = " 🔴 URGENT" if order.is_urgent else ""
        text = (
            self._header("🆕", "NEW ORDER%s" % urgent)
            + "%s\n"
            "%s\n"
            "🧾 Order <b>%s</b>\n"
            "%s\n"
            "────────────────\n"
            "%s\n"
            "────────────────\n"
            "%s\n"
            "📅 Expected: <b>%s</b>\n"
            "🚚 %s"
            % (
                self._source_line(order),
                self._urgent_line(order),
                self._esc(order.name),
                self._customer_block(order),
                self._order_lines_html(order),
                self._money_block(order),
                self._esc(self._fmt_date(order.expected_date)),
                self._esc(self._delivery_text(order)),
            )
        )
        return self.send_message(text, channel="orders", order=order)

    def send_vendor_ordered(self, order, lines=None, payment=None):
        """VENDOR PURCHASED — only the brand/lines from this payment when known.

        Multi-brand orders must not list every dress when only one brand was paid.
        """
        payment = payment or self.env["qs.vendor.payment"].browse(
            self.env.context.get("qs_vendor_payment_id")
        ).exists()
        ctx_ids = self.env.context.get("qs_vendor_telegram_line_ids")
        if lines is None and ctx_ids:
            lines = order.line_ids.filtered(lambda l: l.id in set(ctx_ids))
        if lines is None and payment:
            lines = payment.line_ids.filtered(
                lambda pl: pl.order_id == order
            ).mapped("order_line_id")
        if lines is None:
            lines = order.line_ids

        brands = ", ".join(lines.mapped("brand_id.name")) or "—"
        qty = int(sum(lines.mapped("qty")) or 0)
        if payment:
            cost = sum(
                payment.line_ids.filtered(
                    lambda pl: pl.order_line_id in lines
                ).mapped("cost_usd")
            )
        else:
            cost = sum(lines.mapped("vendor_cost_usd")) or (
                getattr(order, "vendor_cost_usd", 0.0) or 0.0
            )
        text = (
            self._header("🛒", "VENDOR PURCHASED")
            + "🧾 Order <b>%s</b>\n"
            "%s\n"
            "────────────────\n"
            "🏷 Brand: <b>%s</b>\n"
            "👗 Items: <b>%s</b> pcs\n"
            "%s\n"
            "💸 Vendor cost: <b>%s$</b>\n"
            "📅 Expected: <b>%s</b>\n"
            "\n<i>Status → Vendor Ordered</i>"
            % (
                self._esc(order.name),
                self._customer_block(order),
                self._esc(brands),
                qty,
                self._order_lines_html(order, lines=lines),
                self._money(cost),
                self._esc(self._fmt_date(order.expected_date)),
            )
        )
        return self.send_message(text, channel="vendor", order=order)

    def send_vendor_payment(self, payment):
        """One Vendor Payment message → Vendor group (no customer-order alert)."""
        if not payment:
            return False
        vendor = payment.vendor_id.name if payment.vendor_id else "—"
        lines = payment.line_ids
        order_names = ", ".join(
            dict.fromkeys(lines.mapped("order_id.name"))
        ) or "—"
        bits = []
        for pl in lines:
            # Order ref + size + cost only — no customer name in vendor group.
            bits.append(
                "· %s · Size %s · Qty %s · %s₫"
                % (
                    self._esc(pl.order_id.name if pl.order_id else "—"),
                    self._esc((pl.size or "—").upper()),
                    int(pl.qty or 0),
                    self._esc("{:,.0f}".format(pl.cost_vnd or 0)),
                )
            )
        profit = getattr(payment, "estimate_profit_usd", None)
        profit_line = ""
        if profit is not None:
            profit_line = (
                "📈 Est. profit: <b>%s$</b> (%s%%)\n"
                % (
                    self._money(payment.estimate_profit_usd),
                    self._esc("%.1f" % (payment.estimate_margin_pct or 0)),
                )
            )
        text = (
            self._header("💳", "VENDOR PAYMENT")
            + "📄 <b>%s</b> · %s\n"
            "🏷 Brand: <b>%s</b>\n"
            "👗 Dresses: <b>%s</b>\n"
            "🧾 Orders: <b>%s</b>\n"
            "────────────────\n"
            "%s\n"
            "────────────────\n"
            "💰 Subtotal: <b>%s₫</b>\n"
            "🏷 Discount: <b>%s₫</b>%s\n"
            "🚚 Shipping: <b>%s₫</b>\n"
            "✅ Net: <b>%s₫</b>\n"
            "💱 Rate: <b>%s</b>\n"
            "💸 Fee: <b>%s$</b>\n"
            "💵 Total: <b>%s$</b>\n"
            "%s"
            % (
                self._esc(payment.name),
                self._esc(self._fmt_date(payment.date)),
                self._esc(vendor),
                int(payment.dress_count or 0),
                self._esc(order_names),
                "\n".join(bits) if bits else "· —",
                self._esc("{:,.0f}".format(payment.amount_goods or 0)),
                self._esc("{:,.0f}".format(payment._discount_vnd() if hasattr(payment, "_discount_vnd") else (payment.amount_discount or 0))),
                (" (%s%%)" % self._esc("%.2f" % (payment.discount_percent or 0)))
                if payment.discount_type == "percent"
                else "",
                self._esc("{:,.0f}".format(payment.amount_shipping or 0)),
                self._esc("{:,.0f}".format(payment.amount_net or 0)),
                self._esc("{:,.0f}".format(payment.exchange_rate or 0)),
                self._money(payment.amount_fee),
                self._money(payment.amount_usd),
                profit_line,
            )
        )
        return self.send_message(
            text, channel="vendor", payment=payment, with_open_links=True
        )

    def send_arrived(self, order):
        text = (
            self._header("📦", "ARRIVED IN PHNOM PENH")
            + "🧾 Order <b>%s</b>\n"
            "%s\n"
            "────────────────\n"
            "%s\n"
            "%s\n"
            "\n⚠️ Please prepare <b>%s$</b>\n"
            "📅 Arrived: <b>%s</b>"
            % (
                self._esc(order.name),
                self._customer_block(order),
                self._order_lines_html(order),
                self._money_block(order),
                self._money(order.amount_due),
                self._esc(self._fmt_date(fields.Date.context_today(order))),
            )
        )
        return self.send_message(text, channel="orders", order=order)

    def send_delivering(self, order):
        courier = ""
        if order.delivery_man_id:
            courier = "\n🛵 Courier: <b>%s</b>" % self._esc(order.delivery_man_id.name)
        ref = ""
        if getattr(order, "delivery_reference", None):
            ref = "\n🔗 Ref: <code>%s</code>" % self._esc(order.delivery_reference)
        text = (
            self._header("🚚", "OUT FOR DELIVERY")
            + "🧾 Order <b>%s</b>\n"
            "%s\n"
            "────────────────\n"
            "%s\n"
            "%s%s%s\n"
            "\n<i>Courier is on the way</i>"
            % (
                self._esc(order.name),
                self._customer_block(order),
                self._order_lines_html(order),
                self._money_block(order),
                courier,
                ref,
            )
        )
        return self.send_message(text, channel="delivery", order=order)

    def send_delivered(self, order, payment=None):
        unpaid = ""
        if (order.amount_due or 0) > 0:
            unpaid = "\n⚠️ Balance still unpaid: <b>%s$</b>" % self._money(
                order.amount_due
            )
        pay_block = ""
        if payment:
            pay_block = (
                "\n💳 Collected <b>%s$</b> · %s"
                % (
                    self._money(payment.amount),
                    self._esc(payment.get_method_label()),
                )
            )
            if payment.note:
                pay_block += "\n🔗 Ref: <code>%s</code>" % self._esc(payment.note)
        courier = ""
        if order.delivery_man_id:
            courier = "\n🛵 Courier: <b>%s</b>" % self._esc(order.delivery_man_id.name)
        text = (
            self._header("✅", "DELIVERED")
            + "🧾 Order <b>%s</b>\n"
            "%s\n"
            "────────────────\n"
            "%s%s%s\n"
            "📅 Delivered: <b>%s</b>%s\n"
            "\n<i>Thank you — Queen Style</i>"
            % (
                self._esc(order.name),
                self._customer_block(order),
                self._money_block(order),
                pay_block,
                courier,
                self._esc(self._fmt_date(fields.Date.context_today(order))),
                unpaid,
            )
        )
        return self.send_message(text, channel="delivery", order=order)

    def send_delivery_payment(self, order, payment, image_bytes=None):
        """Notify delivery group when courier collects payment (+ optional photo)."""
        caption = (
            self._header("💳", "DELIVERY PAYMENT")
            + "🧾 Order <b>%s</b>\n"
            "%s\n"
            "💵 Amount <b>%s$</b>\n"
            "🏦 Method: <b>%s</b>\n"
            "🔗 Ref: <code>%s</code>\n"
            "🛵 %s"
            % (
                self._esc(order.name),
                self._customer_block(order),
                self._money(payment.amount),
                self._esc(payment.get_method_label()),
                self._esc(payment.note or "—"),
                self._esc(order.delivery_man_id.name if order.delivery_man_id else "—"),
            )
        )
        if image_bytes:
            return self.send_photo(
                image_bytes, caption=caption, channel="delivery", order=order
            )
        return self.send_message(caption, channel="delivery", order=order)

    def send_counter_dropoff(self, order, image_bytes=None):
        """Notify when province package is dropped at J&T / VET / Capitol."""
        courier = order.get_kiosk_courier_short() or (order.shipping_method or "—")
        caption = (
            self._header("📦", "COUNTER DROP-OFF")
            + "🧾 Order <b>%s</b>\n"
            "%s\n"
            "🏪 Courier: <b>%s</b>\n"
            "🔗 Tracking: <code>%s</code>\n"
            "👤 %s"
            % (
                self._esc(order.name),
                self._customer_block(order),
                self._esc(courier),
                self._esc(order.delivery_reference or "—"),
                self._esc(order.delivery_man_id.name if order.delivery_man_id else "—"),
            )
        )
        if image_bytes:
            return self.send_photo(
                image_bytes, caption=caption, channel="delivery", order=order
            )
        return self.send_message(caption, channel="delivery", order=order)

    def send_daily_summary(self, stats):
        text = (
            self._header("📊", "DAILY SUMMARY")
            + "🆕 New orders yesterday: <b>%(new_orders)s</b>\n"
            "⚠️ Overdue: <b>%(overdue)s</b>\n"
            "📦 Arriving in 7 days: <b>%(arriving_7)s</b>\n"
            "🚚 To deliver today: <b>%(to_deliver)s</b>\n"
            "💰 Unpaid balance: <b>%(unpaid)s$</b>"
            % {
                k: self._esc(stats.get(k, 0))
                for k in (
                    "new_orders",
                    "overdue",
                    "arriving_7",
                    "to_deliver",
                    "unpaid",
                )
            }
        )
        chat_id = self._get_param("queen_style.telegram_summary_chat_id") or None
        return self.send_message(
            text, chat_id=chat_id, channel="orders", with_open_links=True
        )
