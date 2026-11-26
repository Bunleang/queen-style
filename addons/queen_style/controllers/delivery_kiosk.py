# -*- coding: utf-8 -*-
"""Delivery Guide kiosk — to-deliver list, payment photo, mark delivered."""
import base64
import logging
from urllib.parse import quote

from odoo import _, fields, http
from odoo.exceptions import AccessError, UserError
from odoo.http import request

_logger = logging.getLogger(__name__)

STATE_LABEL = {
    "ready": "Ready",
    "delivering": "Out for delivery",
    "delivered": "Delivered",
    "done": "Done",
}

def _payment_method_choices(env):
    methods = env["qs.payment.method"].get_kiosk_methods()
    return [(m.name, m.name) for m in methods] or [("Cash", "Cash")]


class QueenStyleDeliveryKioskController(http.Controller):
    """Mobile kiosk for delivery guides only."""

    def _ensure_delivery_user(self):
        user = request.env.user
        if user._is_public():
            raise AccessError(_("Please sign in to use the Delivery kiosk."))
        # Staff / manager / delivery / owner can open it
        groups = {
            "queen_style.group_qs_delivery",
            "queen_style.group_qs_staff",
            "queen_style.group_qs_manager",
            "queen_style.group_qs_owner",
        }
        if not any(user.has_group(g) for g in groups):
            raise AccessError(_("You need Queen Style access to use Delivery kiosk."))
        return user

    _ACTIVE = ("arrived", "ready", "delivering")
    _COURIERS = ("jt", "vet", "capitol", "other")

    def _guide_domain(self):
        """ដឹកអោយភ្ញៀវ — Guide method, or PP with method not set yet.

        Province without a courier must NOT appear here (they belong in
        ដាក់ផ្ញើរខេត្ត after J&T/VET/Capitol is chosen).
        """
        return [
            ("state", "in", self._ACTIVE),
            "|",
            ("shipping_method", "=", "guide"),
            "&",
            ("shipping_method", "=", False),
            ("delivery_zone", "=", "pp"),
        ]

    def _counter_domain(self):
        """ដាក់ផ្ញើរខេត្ត — province packages for J&T / VET / Capitol."""
        return [
            ("state", "in", self._ACTIVE),
            ("shipping_method", "in", self._COURIERS),
        ]

    def _pay_per_guest(self):
        """USD earned per delivered guest (default 2$)."""
        raw = (
            request.env["ir.config_parameter"]
            .sudo()
            .get_param("queen_style.delivery_pay_per_guest", "2")
        )
        try:
            return max(0.0, float(raw or 2))
        except (TypeError, ValueError):
            return 2.0

    def _done_today_domain(self, mine=True):
        domain = [
            ("state", "in", ("delivered", "done")),
            ("delivered_date", "=", fields.Date.context_today(request.env.user)),
        ]
        if mine:
            domain.append(("delivery_man_id", "=", request.env.user.id))
        return domain

    def _delivery_report_today(self):
        """Today's completed deliveries + pay for the logged-in guide."""
        Preorder = request.env["qs.preorder"]
        rate = self._pay_per_guest()
        orders = Preorder.search(
            self._done_today_domain(mine=True),
            order="delivered_date desc, id desc",
            limit=100,
        )
        guests = len(orders)
        guide_n = len(
            orders.filtered(
                lambda o: (o.shipping_method or "guide") == "guide"
            )
        )
        counter_n = guests - guide_n
        earn = round(sum(o.get_delivery_staff_pay_amount() for o in orders), 2)
        return {
            "guests": guests,
            "guide_guests": guide_n,
            "counter_guests": counter_n,
            "rate": rate,
            "earn": earn,
            "orders": orders,
            "today": fields.Date.context_today(request.env.user),
        }

    def _counts(self):
        Preorder = request.env["qs.preorder"]
        return {
            "guide": Preorder.search_count(self._guide_domain()),
            "counter": Preorder.search_count(self._counter_domain()),
            "ready": Preorder.search_count(
                [
                    ("state", "in", ("arrived", "ready")),
                    "|",
                    ("shipping_method", "=", "guide"),
                    "&",
                    ("shipping_method", "=", False),
                    ("delivery_zone", "=", "pp"),
                ]
            ),
            "delivering": Preorder.search_count(
                [
                    ("state", "=", "delivering"),
                    "|",
                    ("shipping_method", "=", "guide"),
                    "&",
                    ("shipping_method", "=", False),
                    ("delivery_zone", "=", "pp"),
                ]
            ),
            "done_today": Preorder.search_count(self._done_today_domain(mine=False)),
            "my_done_today": Preorder.search_count(self._done_today_domain(mine=True)),
        }

    def _parse_staff_pay(self, raw):
        """Safe staff-pay parse; blank → default; clamp 0–50$."""
        text = (raw or "").strip() if isinstance(raw, str) else raw
        if text in (None, ""):
            return self._pay_per_guest()
        try:
            return max(0.0, min(50.0, float(text)))
        except (TypeError, ValueError):
            return self._pay_per_guest()

    def _render(self, template, **values):
        self._ensure_delivery_user()
        values.setdefault("user", request.env.user)
        values.setdefault("state_label", STATE_LABEL)
        values.setdefault("counts", self._counts())
        values.setdefault("error", None)
        values.setdefault("notice", None)
        values.setdefault("csrf_token", request.csrf_token())
        values.setdefault("staff_pay_default", self._pay_per_guest())
        values.setdefault(
            "payment_methods", _payment_method_choices(request.env)
        )
        return request.render(template, values)

    def _queue_domain(self, filter_key="guide"):
        # Guide = PP local; Counter = province drop at courier shop
        if filter_key in ("all", "guide"):
            return self._guide_domain()
        if filter_key == "counter":
            return self._counter_domain()
        if filter_key == "ready":
            return [
                ("state", "in", ("arrived", "ready")),
                "|",
                ("shipping_method", "=", "guide"),
                "&",
                ("shipping_method", "=", False),
                ("delivery_zone", "=", "pp"),
            ]
        if filter_key == "delivering":
            return [
                ("state", "=", "delivering"),
                "|",
                ("shipping_method", "=", "guide"),
                "&",
                ("shipping_method", "=", False),
                ("delivery_zone", "=", "pp"),
            ]
        if filter_key == "done":
            return [
                ("state", "in", ("delivered", "done")),
                ("delivered_date", "=", fields.Date.context_today(request.env.user)),
            ]
        return self._guide_domain()

    @http.route(
        ["/qs/delivery", "/qs/delivery/", "/qs/delivery/list", "/qs/delivery/list/<string:filter_key>"],
        type="http",
        auth="user",
        website=False,
        sitemap=False,
    )
    def delivery_home(self, filter_key="guide", **kwargs):
        titles = {
            "all": "ដឹកអោយភ្ញៀវ",
            "guide": "ដឹកអោយភ្ញៀវ",
            "counter": "ដាក់ផ្ញើរខេត្ត",
            "ready": "ដឹកអោយភ្ញៀវ · Ready",
            "delivering": "ដឹកអោយភ្ញៀវ · Out",
            "done": "Done today",
            "report": "Report · ថ្ងៃនេះ",
        }
        if filter_key == "report":
            return self._render(
                "queen_style.qs_delivery_report",
                filter_key="report",
                page_title=titles["report"],
                report=self._delivery_report_today(),
                notice=kwargs.get("notice"),
                error=kwargs.get("error"),
            )
        if filter_key not in titles:
            filter_key = "guide"
        orders = request.env["qs.preorder"].search(
            self._queue_domain(filter_key),
            order="is_urgent desc, expected_date asc, id asc",
            limit=100,
        )
        return self._render(
            "queen_style.qs_delivery_list",
            orders=orders,
            filter_key=filter_key,
            page_title=titles[filter_key],
            notice=kwargs.get("notice"),
            error=kwargs.get("error"),
        )

    @http.route(
        ["/qs/delivery/order/<int:order_id>"],
        type="http",
        auth="user",
        website=False,
        sitemap=False,
    )
    def delivery_order(self, order_id, notice=None, error=None, **kwargs):
        order = request.env["qs.preorder"].browse(order_id).exists()
        if not order:
            return request.redirect("/qs/delivery")
        filter_key = "counter" if order.is_counter_shipment() else "guide"
        return self._render(
            "queen_style.qs_delivery_order",
            order=order,
            page_title=order.name,
            filter_key=filter_key,
            staff_pay_default=self._pay_per_guest(),
            notice=notice,
            error=error,
        )

    @http.route(
        ["/qs/delivery/order/<int:order_id>/start"],
        type="http",
        auth="user",
        website=False,
        sitemap=False,
        methods=["POST"],
        csrf=True,
    )
    def delivery_start(self, order_id, **kwargs):
        self._ensure_delivery_user()
        order = request.env["qs.preorder"].browse(order_id).exists()
        if not order:
            return request.redirect("/qs/delivery")
        try:
            if order.state in ("arrived", "ready"):
                order.action_delivering()
            notice = _("Out for delivery — Telegram notified.")
            return request.redirect(
                "/qs/delivery/order/%s?notice=%s" % (order_id, quote(notice))
            )
        except (UserError, AccessError) as exc:
            return self.delivery_order(order_id, error=str(exc))

    @http.route(
        ["/qs/delivery/order/<int:order_id>/complete"],
        type="http",
        auth="user",
        website=False,
        sitemap=False,
        methods=["POST"],
        csrf=True,
    )
    def delivery_complete(self, order_id, **kwargs):
        self._ensure_delivery_user()
        order = request.env["qs.preorder"].browse(order_id).exists()
        if not order:
            return request.redirect("/qs/delivery")
        try:
            amount_raw = (kwargs.get("amount") or "").strip()
            amount = float(amount_raw) if amount_raw else 0.0
            method = (kwargs.get("method") or "Cash").strip() or "Cash"
            allowed = dict(_payment_method_choices(request.env))
            if method not in allowed:
                method = "Cash"
            reference = (kwargs.get("reference") or "").strip()
            mark_done = kwargs.get("mark_done") != "0"
            staff_pay = self._parse_staff_pay(kwargs.get("staff_pay"))

            receipt_b64 = False
            image_bytes = None
            upload = request.httprequest.files.get("receipt_photo")
            if upload and upload.filename:
                image_bytes = upload.read()
                if image_bytes:
                    receipt_b64 = base64.b64encode(image_bytes)

            order.action_delivery_collect_and_complete(
                amount=amount,
                method=method,
                reference=reference,
                receipt_image=receipt_b64,
                image_bytes=image_bytes,
                mark_done=mark_done,
                staff_pay=staff_pay,
            )
            notice = _("Delivery completed.")
            if amount > 0:
                notice = _("Payment recorded · delivery completed.")
            back = (
                "counter"
                if order.shipping_method in self._COURIERS
                else "guide"
            )
            return request.redirect(
                "/qs/delivery/list/%s?notice=%s" % (back, quote(notice))
            )
        except (UserError, AccessError, ValueError) as exc:
            return self.delivery_order(order_id, error=str(exc))

    @http.route(
        ["/qs/delivery/order/<int:order_id>/staff_pay"],
        type="http",
        auth="user",
        website=False,
        sitemap=False,
        methods=["POST"],
        csrf=True,
    )
    def delivery_staff_pay(self, order_id, **kwargs):
        """Report: change this guest's pay (2 / 3 / 4$)."""
        self._ensure_delivery_user()
        order = request.env["qs.preorder"].browse(order_id).exists()
        if not order:
            return request.redirect("/qs/delivery/list/report")
        try:
            pay = self._parse_staff_pay(kwargs.get("staff_pay"))
            order.action_set_delivery_staff_pay(pay)
            notice = _("Pay set to %.0f$.") % order.delivery_staff_pay
            return request.redirect(
                "/qs/delivery/list/report?notice=%s" % quote(notice)
            )
        except (UserError, AccessError, ValueError) as exc:
            return request.redirect(
                "/qs/delivery/list/report?error=%s" % quote(str(exc))
            )

    @http.route(
        ["/qs/delivery/order/<int:order_id>/dn"],
        type="http",
        auth="user",
        website=False,
        sitemap=False,
        methods=["GET", "POST"],
        csrf=True,
    )
    def delivery_print_dn(self, order_id, **kwargs):
        """Print delivery note on WiFi thermal — stay on order page (no preview tab)."""
        self._ensure_delivery_user()
        order = request.env["qs.preorder"].browse(order_id).exists()
        if not order:
            return request.redirect("/qs/delivery")
        cfg = request.env["queen_style.escpos_service"]._cfg()
        if not cfg.get("enabled"):
            return self.delivery_order(
                order_id,
                error=_("Printer disabled. Enable in Configuration → Receipt Printer."),
            )
        if cfg.get("mode") == "bluetooth":
            return self.delivery_order(
                order_id,
                error=_("WiFi printer mode is not enabled."),
            )
        ok, msg = request.env["queen_style.escpos_service"].print_delivery_note_wifi(
            order
        )
        if ok:
            return request.redirect(
                "/qs/delivery/order/%s?notice=%s"
                % (order_id, quote(msg or _("Delivery note printed.")))
            )
        return self.delivery_order(order_id, error=msg or _("Print failed."))
