import logging

from odoo import http
from odoo.http import request

_logger = logging.getLogger(__name__)

RATE_LIMIT_MAX_PER_MINUTE = 10


class QueenStyleWebsiteController(http.Controller):
    """Public "Check my order" page and optional pre-order request form
    (Section 12, Phase 3)."""

    @http.route(["/qs/track"], type="http", auth="public", website=True, sitemap=False)
    def track_order_form(self, **kwargs):
        """Simple form: customer enters order no. + phone."""
        return request.render("queen_style.qs_track_form_template", {})

    @http.route(["/qs/track/result"], type="http", auth="public", website=True, sitemap=False, methods=["POST"], csrf=True)
    def track_order_result(self, order_no=None, phone=None, **kwargs):
        if not self._rate_limit_ok(request.httprequest.remote_addr):
            return request.render(
                "queen_style.qs_track_result_template",
                {"error": "Too many requests. Please try again later."},
            )
        order = request.env["qs.preorder"].sudo().search(
            [("name", "=", (order_no or "").strip()), ("phone", "=", (phone or "").strip())],
            limit=1,
        )
        if not order:
            return request.render(
                "queen_style.qs_track_result_template",
                {"error": "Order not found. Please check your order number and phone."},
            )
        # No internal costs or other customers' data are exposed.
        data = {
            "order_no": order.name,
            "state": order.state,
            "expected_date": order.expected_date,
            "is_overdue": order.is_overdue,
        }
        return request.render("queen_style.qs_track_result_template", {"order": data})

    @http.route(["/qs/request"], type="http", auth="public", website=True, sitemap=False)
    def preorder_request_form(self, **kwargs):
        return request.render("queen_style.qs_request_form_template", {})

    @http.route(
        ["/qs/request/submit"],
        type="http",
        auth="public",
        website=True,
        sitemap=False,
        methods=["POST"],
        csrf=True,
    )
    def preorder_request_submit(self, name=None, phone=None, brand=None, size=None, note=None, **kwargs):
        if not self._rate_limit_ok(request.httprequest.remote_addr):
            return request.render(
                "queen_style.qs_request_result_template",
                {"error": "Too many requests. Please try again later."},
            )
        if not (name and phone):
            return request.render(
                "queen_style.qs_request_result_template",
                {"error": "Name and phone are required."},
            )
        partner = request.env["res.partner"].sudo().search([("phone", "=", phone)], limit=1)
        if not partner:
            partner = request.env["res.partner"].sudo().create({"name": name, "phone": phone})
        note_bits = ["[Website request]"]
        if brand:
            note_bits.append("brand=%s" % brand)
        if size:
            note_bits.append("size=%s" % size)
        if note:
            note_bits.append(note)
        order = request.env["qs.preorder"].sudo().create(
            {
                "partner_id": partner.id,
                "order_source": "other",
                "note": " ".join(note_bits),
            }
        )
        request.env["queen_style.telegram_service"].sudo().send_message(
            "🌐 New pre-order request from website: %s (%s)" % (name, phone)
        )
        return request.render(
            "queen_style.qs_request_result_template", {"order_no": order.name}
        )

    def _rate_limit_ok(self, remote_addr):
        """Very small in-memory rate limiter per IP (Section 12)."""
        key = "queen_style_rate_%s" % remote_addr
        cache = request.session
        import time

        now = time.time()
        history = [t for t in cache.get(key, []) if now - t < 60]
        if len(history) >= RATE_LIMIT_MAX_PER_MINUTE:
            return False
        history.append(now)
        cache[key] = history
        return True
