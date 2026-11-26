import logging

from odoo import http
from odoo.http import request

_logger = logging.getLogger(__name__)


class QueenStyleApiController(http.Controller):
    """Foundation REST API for the future mobile app (Section 13, Phase 4).

    Token auth: staff authenticate with a per-user API key passed as the
    `Authorization: Bearer <token>` header. Tokens are plain Odoo API keys
    (res.users.apikeys), so no extra token storage is needed. Methods on
    qs.preorder (get_summary(), action_confirm-style buttons) are reused
    so that the web UI and the API stay in sync (Section 13 design note).
    """

    def _authenticate(self):
        """Resolve the requesting user from the Bearer token, or return
        None if invalid. Mobile app keeps auth.api_key / JSON-RPC pattern
        so this controller can be swapped for full JSON-RPC later."""
        auth_header = request.httprequest.headers.get("Authorization", "")
        if not auth_header.startswith("Bearer "):
            return None
        token = auth_header[len("Bearer "):].strip()
        if not token:
            return None
        # Odoo 17: validate against res.users.apikeys via public env, then
        # switch the request env to that user for subsequent ORM calls.
        try:
            uid = request.env["res.users.apikeys"]._check_credentials(
                scope="rpc", key=token
            )
        except Exception:  # noqa: BLE001 - never leak internals to the API
            uid = None
        if not uid:
            return None
        return request.env(user=uid)

    @http.route("/api/qs/orders", type="json", auth="none", methods=["POST"], csrf=False)
    def list_orders(self, **kwargs):
        env = self._authenticate()
        if not env:
            return {"error": "unauthorized"}, 401
        domain = []
        if kwargs.get("state"):
            domain.append(("state", "=", kwargs["state"]))
        if kwargs.get("delivery_man_id"):
            domain.append(("delivery_man_id", "=", kwargs["delivery_man_id"]))
        orders = env["qs.preorder"].search(domain, limit=kwargs.get("limit", 50))
        return {"orders": [o.get_summary() for o in orders]}

    @http.route("/api/qs/orders/<int:order_id>", type="json", auth="none", methods=["POST"], csrf=False)
    def get_order(self, order_id, **kwargs):
        env = self._authenticate()
        if not env:
            return {"error": "unauthorized"}, 401
        order = env["qs.preorder"].browse(order_id).exists()
        if not order:
            return {"error": "not_found"}, 404
        return order.get_summary()

    @http.route(
        "/api/qs/orders/<int:order_id>/status", type="json", auth="none", methods=["POST"], csrf=False
    )
    def update_order_status(self, order_id, action=None, **kwargs):
        """Change status, e.g. action='action_delivered', reusing the same
        button methods as the backend UI (Section 13 design note)."""
        env = self._authenticate()
        if not env:
            return {"error": "unauthorized"}, 401
        order = env["qs.preorder"].browse(order_id).exists()
        if not order:
            return {"error": "not_found"}, 404
        allowed = {
            "action_order",
            "action_vendor_ordered",
            "action_shipping",
            "action_arrived",
            "action_ready",
            "action_delivering",
            "action_delivered",
        }
        if action not in allowed:
            return {"error": "invalid_action"}, 400
        getattr(order, action)()
        return order.get_summary()

    @http.route(
        "/api/qs/orders/<int:order_id>/label_scan",
        type="json",
        auth="none",
        methods=["POST"],
        csrf=False,
    )
    def scan_label(self, order_id, **kwargs):
        """Lookup by scanned label QR value = order name (Section 5.10,
        13: "scan label QR")."""
        env = self._authenticate()
        if not env:
            return {"error": "unauthorized"}, 401
        order = env["qs.preorder"].search([("name", "=", str(order_id))], limit=1)
        if not order:
            order = env["qs.preorder"].browse(order_id).exists()
        if not order:
            return {"error": "not_found"}, 404
        return order.get_summary()
