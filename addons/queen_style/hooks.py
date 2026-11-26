# -*- coding: utf-8 -*-
"""Module install/upgrade hooks."""
import base64
import logging

from odoo.tools.misc import file_path

_logger = logging.getLogger(__name__)


def post_init_hook(env):
    """Reload Queen Style app icon from disk into the root menu."""
    try:
        menu = env.ref("queen_style.menu_qs_root", raise_if_not_found=False)
        if not menu:
            return
        path = file_path("queen_style/static/description/icon.png")
        with open(path, "rb") as fh:
            raw = fh.read()
        menu.write(
            {
                "web_icon": "queen_style,static/description/icon.png",
                "web_icon_data": base64.b64encode(raw),
            }
        )
        # Drop stale image attachments so browsers fetch the new icon.
        env["ir.attachment"].sudo().search(
            [("res_model", "=", "ir.ui.menu"), ("res_id", "=", menu.id)]
        ).unlink()
        _logger.info("Queen Style app icon refreshed on menu %s", menu.id)
    except Exception:  # noqa: BLE001 — never block install on icon refresh
        _logger.exception("Could not refresh Queen Style app icon")
