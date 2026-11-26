# -*- coding: utf-8 -*-
from collections import defaultdict
from datetime import timedelta

from odoo import api, fields, models


class QsPreorderDashboard(models.Model):
    """Dashboard KPIs + chart series for the modern Queen Style home."""

    _inherit = "qs.preorder"

    @api.model
    def get_dashboard_data(self):
        """Return KPIs and chart payloads for the OWL dashboard client action."""
        today = fields.Date.context_today(self)
        week_start = today - timedelta(days=6)
        Preorder = self.env["qs.preorder"]
        active_domain = [("state", "not in", ("cancelled", "refunded"))]

        def count(domain):
            return Preorder.search_count(domain)

        def sum_field(domain, fname):
            groups = Preorder.read_group(domain, [fname], [])
            return round(groups[0][fname] or 0.0, 2) if groups else 0.0

        today_orders = Preorder.search(
            active_domain + [("order_date_only", "=", today)]
        )
        today_sales = round(sum(today_orders.mapped("total")), 2)
        today_deposits = round(sum(today_orders.mapped("deposit_total")), 2)

        kpis = {
            "today_orders": len(today_orders),
            "today_sales": today_sales,
            "today_deposits": today_deposits,
            "urgent": count(
                [("is_urgent", "=", True)]
                + [("state", "not in", ("done", "cancelled", "refunded"))]
            ),
            "overdue": count([("is_overdue", "=", True)]),
            "to_deliver": count([("state", "in", ("ready", "delivering"))]),
            "draft": count([("state", "=", "draft")]),
            "amount_due": sum_field(
                active_domain + [("amount_due", ">", 0), ("state", "not in", ("done",))],
                "amount_due",
            ),
            "open_orders": count(
                active_domain + [("state", "not in", ("done",))]
            ),
        }

        # Sales last 7 days (bar)
        day_map = {(week_start + timedelta(days=i)): 0.0 for i in range(7)}
        week_orders = Preorder.search(
            active_domain
            + [
                ("order_date_only", ">=", week_start),
                ("order_date_only", "<=", today),
            ]
        )
        for order in week_orders:
            if order.order_date_only in day_map:
                day_map[order.order_date_only] += order.total or 0.0
        sales_week = [
            {
                "label": d.strftime("%a %d"),
                "value": round(day_map[d], 2),
                "date": fields.Date.to_string(d),
            }
            for d in sorted(day_map)
        ]
        max_sales = max((r["value"] for r in sales_week), default=0) or 1.0
        for row in sales_week:
            row["pct"] = round(100.0 * row["value"] / max_sales, 1)
            row["bar_style"] = "height: %.1f%%;" % row["pct"]
            row["value_disp"] = "%.0f$" % row["value"]

        # Orders by status (pipeline)
        status_order = [
            "draft",
            "ordered",
            "vendor_ordered",
            "shipping",
            "arrived",
            "ready",
            "delivering",
            "delivered",
            "done",
        ]
        status_labels = dict(self._fields["state"].selection)
        status_groups = Preorder.read_group(
            [("state", "in", status_order)],
            ["state"],
            ["state"],
        )
        status_counts = {g["state"]: g["state_count"] for g in status_groups}
        by_status = [
            {
                "key": key,
                "label": status_labels.get(key, key),
                "value": status_counts.get(key, 0),
            }
            for key in status_order
            if status_counts.get(key, 0)
        ]
        max_status = max((r["value"] for r in by_status), default=0) or 1
        for row in by_status:
            row["pct"] = round(100.0 * row["value"] / max_status, 1)
            row["bar_style"] = "width: %.1f%%;" % row["pct"]

        # Order source mix
        source_labels = dict(self._fields["order_source"].selection)
        source_groups = Preorder.read_group(
            active_domain + [("order_source", "!=", False)],
            ["order_source"],
            ["order_source"],
        )
        by_source = [
            {
                "key": g["order_source"],
                "label": source_labels.get(g["order_source"], g["order_source"] or "—"),
                "value": g["order_source_count"],
            }
            for g in source_groups
            if g.get("order_source")
        ]
        total_src = sum(r["value"] for r in by_source) or 1
        for row in by_source:
            row["pct"] = round(100.0 * row["value"] / total_src, 1)
            row["bar_style"] = "width: %.1f%%;" % row["pct"]
            row["label_disp"] = "%s · %s%%" % (row["value"], row["pct"])

        # Top brands (by line qty * revenue approx via order lines)
        Line = self.env["qs.preorder.line"]
        brand_revenue = defaultdict(float)
        brand_qty = defaultdict(int)
        lines = Line.search([("order_id.state", "not in", ("cancelled", "refunded"))], limit=2000)
        for line in lines:
            name = line.brand_id.name if line.brand_id else "—"
            brand_revenue[name] += line.subtotal or 0.0
            brand_qty[name] += line.qty or 0
        top_brands = sorted(
            (
                {
                    "label": name,
                    "value": round(brand_revenue[name], 2),
                    "qty": brand_qty[name],
                }
                for name in brand_revenue
            ),
            key=lambda r: r["value"],
            reverse=True,
        )[:6]
        max_brand = max((r["value"] for r in top_brands), default=0) or 1.0
        for row in top_brands:
            row["pct"] = round(100.0 * row["value"] / max_brand, 1)

        # Recent orders for the activity strip
        recent = Preorder.search(active_domain, order="order_date desc", limit=8)
        recent_orders = []
        for o in recent:
            prog = o.get_kiosk_progress_summary()
            waiting = [
                "%s · %s" % (row["brand"], row["label"])
                for row in (prog.get("by_line") or [])
                if row.get("key") != "arrived"
            ]
            recent_orders.append(
                {
                    "id": o.id,
                    "name": o.name,
                    "customer": o.partner_id.name or "",
                    "when": o.get_kiosk_when(),
                    "total": round(o.total or 0.0, 2),
                    "due": round(o.amount_due or 0.0, 2),
                    "state": (
                        "Partial"
                        if prog.get("mixed")
                        else status_labels.get(o.state, o.state)
                    ),
                    "state_key": "partial" if prog.get("mixed") else o.state,
                    "mixed": bool(prog.get("mixed")),
                    "progress_detail": prog.get("detail") or "",
                    "waiting": " · ".join(waiting) if prog.get("mixed") else "",
                }
            )

        return {
            "today": fields.Date.to_string(today),
            "kpis": kpis,
            "sales_week": sales_week,
            "by_status": by_status,
            "by_source": by_source,
            "top_brands": top_brands,
            "recent_orders": recent_orders,
        }
