# -*- coding: utf-8 -*-
"""Modern OWL report pages — KPIs + charts + detail rows per report menu."""
from collections import defaultdict
from datetime import timedelta

from odoo import api, fields, models

REPORT_META = [
    {"key": "sales_trend", "label": "Sales Trend", "classic": "queen_style.action_qs_report_sales_trend"},
    {"key": "deposits", "label": "Deposits", "classic": "queen_style.action_qs_report_deposits"},
    {"key": "outstanding", "label": "Outstanding", "classic": "queen_style.action_qs_report_outstanding"},
    {"key": "by_status", "label": "By Status", "classic": "queen_style.action_qs_report_by_status"},
    {"key": "by_source", "label": "By Source", "classic": "queen_style.action_qs_report_by_source"},
    {"key": "by_brand", "label": "Brand Performance", "classic": "queen_style.action_qs_report_by_brand"},
    {"key": "pnl", "label": "Profit & Loss", "classic": "queen_style.action_qs_report_pnl"},
    {"key": "vendor_cost", "label": "Vendor Cost", "classic": "queen_style.action_qs_report_vendor_cost"},
    {"key": "overdue", "label": "Overdue Report", "classic": "queen_style.action_qs_report_overdue"},
]


def _pct_rows(rows, value_key="value"):
    max_v = max((r.get(value_key) or 0 for r in rows), default=0) or 1.0
    for row in rows:
        v = row.get(value_key) or 0
        row["pct"] = round(100.0 * float(v) / float(max_v), 1)
        row["bar_style"] = "width: %.1f%%;" % row["pct"]
        row["col_style"] = "height: %.1f%%;" % row["pct"]
    return rows


class QsPreorderModernReports(models.Model):
    _inherit = "qs.preorder"

    @api.model
    def get_modern_report(self, report_key):
        """Payload for the modern OWL report detail screen."""
        report_key = (report_key or "sales_trend").strip()
        meta = next((m for m in REPORT_META if m["key"] == report_key), REPORT_META[0])
        today = fields.Date.context_today(self)
        builders = {
            "sales_trend": self._mr_sales_trend,
            "deposits": self._mr_deposits,
            "outstanding": self._mr_outstanding,
            "by_status": self._mr_by_status,
            "by_source": self._mr_by_source,
            "by_brand": self._mr_by_brand,
            "pnl": self._mr_pnl,
            "vendor_cost": self._mr_vendor_cost,
            "overdue": self._mr_overdue,
        }
        builder = builders.get(meta["key"], self._mr_sales_trend)
        payload = builder(today)
        payload.update(
            {
                "key": meta["key"],
                "title": meta["label"],
                "classic_xmlid": meta["classic"],
                "today": fields.Date.to_string(today),
                "reports": REPORT_META,
            }
        )
        return payload

    def _mr_active(self):
        return [("state", "not in", ("cancelled", "refunded"))]

    def _mr_sales_trend(self, today):
        start = today - timedelta(days=29)
        Preorder = self.env["qs.preorder"]
        orders = Preorder.search(
            self._mr_active()
            + [("order_date_only", ">=", start), ("order_date_only", "<=", today)]
        )
        day_map = {(start + timedelta(days=i)): {"sales": 0.0, "count": 0} for i in range(30)}
        for o in orders:
            if o.order_date_only in day_map:
                day_map[o.order_date_only]["sales"] += o.total or 0.0
                day_map[o.order_date_only]["count"] += 1
        chart = []
        for d in sorted(day_map):
            chart.append(
                {
                    "label": d.strftime("%d/%m"),
                    "value": round(day_map[d]["sales"], 2),
                    "count": day_map[d]["count"],
                }
            )
        chart = _pct_rows(chart)
        total_sales = round(sum(r["value"] for r in chart), 2)
        total_orders = sum(r["count"] for r in chart)
        avg = round(total_sales / total_orders, 2) if total_orders else 0.0
        rows = []
        for o in orders.sorted(key=lambda x: x.order_date or fields.Datetime.now(), reverse=True)[:40]:
            rows.append(
                {
                    "id": o.id,
                    "name": o.name,
                    "customer": o.partner_id.name or "",
                    "date": o.get_kiosk_when() if hasattr(o, "get_kiosk_when") else "",
                    "a": round(o.total or 0, 2),
                    "b": round(o.deposit_total or 0, 2),
                    "c": round(o.amount_due or 0, 2),
                    "state": dict(o._fields["state"].selection).get(o.state, o.state),
                }
            )
        return {
            "subtitle": "Sales over the last 30 days",
            "chart_type": "columns",
            "chart_title": "Daily sales ($)",
            "chart": chart,
            "kpis": [
                {"label": "30-day sales", "value": "$%s" % total_sales, "tone": "primary"},
                {"label": "Orders", "value": str(total_orders), "tone": ""},
                {"label": "Avg order", "value": "$%s" % avg, "tone": "mint"},
                {
                    "label": "Best day",
                    "value": "$%s" % (max((r["value"] for r in chart), default=0)),
                    "tone": "warn",
                },
            ],
            "columns": [
                {"key": "name", "label": "Order"},
                {"key": "customer", "label": "Customer"},
                {"key": "date", "label": "When"},
                {"key": "a", "label": "Total $", "money": True},
                {"key": "b", "label": "Deposit $", "money": True},
                {"key": "c", "label": "Due $", "money": True},
                {"key": "state", "label": "Status"},
            ],
            "rows": rows,
        }

    def _mr_deposits(self, today):
        start = today - timedelta(days=29)
        Preorder = self.env["qs.preorder"]
        orders = Preorder.search(
            self._mr_active()
            + [
                ("deposit_total", ">", 0),
                ("order_date_only", ">=", start),
                ("order_date_only", "<=", today),
            ]
        )
        week_map = defaultdict(float)
        for o in orders:
            # Monday-based week key
            d = o.order_date_only or today
            week = d - timedelta(days=d.weekday())
            week_map[week] += o.deposit_total or 0.0
        chart = [
            {"label": w.strftime("W%V"), "value": round(week_map[w], 2)}
            for w in sorted(week_map)
        ]
        chart = _pct_rows(chart)
        total = round(sum(o.deposit_total or 0 for o in orders), 2)
        rows = [
            {
                "id": o.id,
                "name": o.name,
                "customer": o.partner_id.name or "",
                "date": fields.Date.to_string(o.order_date_only) if o.order_date_only else "",
                "a": round(o.total or 0, 2),
                "b": round(o.deposit_total or 0, 2),
                "c": round(100.0 * (o.deposit_total or 0) / (o.total or 1), 1),
                "state": dict(o._fields["state"].selection).get(o.state, o.state),
            }
            for o in orders[:40]
        ]
        return {
            "subtitle": "Deposits collected · last 30 days",
            "chart_type": "columns",
            "chart_title": "Deposits by week ($)",
            "chart": chart,
            "kpis": [
                {"label": "Total deposits", "value": "$%s" % total, "tone": "primary"},
                {"label": "Orders w/ deposit", "value": str(len(orders)), "tone": ""},
                {
                    "label": "Avg deposit",
                    "value": "$%s" % (round(total / len(orders), 2) if orders else 0),
                    "tone": "mint",
                },
            ],
            "columns": [
                {"key": "name", "label": "Order"},
                {"key": "customer", "label": "Customer"},
                {"key": "date", "label": "Date"},
                {"key": "a", "label": "Total $", "money": True},
                {"key": "b", "label": "Deposit $", "money": True},
                {"key": "c", "label": "Deposit %"},
                {"key": "state", "label": "Status"},
            ],
            "rows": rows,
        }

    def _mr_outstanding(self, today):
        Preorder = self.env["qs.preorder"]
        orders = Preorder.search(
            self._mr_active()
            + [("amount_due", ">", 0), ("state", "not in", ("done",))],
            order="amount_due desc",
        )
        buckets = [
            ("0–25$", 0, 25),
            ("25–50$", 25, 50),
            ("50–100$", 50, 100),
            ("100$+", 100, 10**9),
        ]
        chart = []
        for label, lo, hi in buckets:
            cnt = len(orders.filtered(lambda o, a=lo, b=hi: a < (o.amount_due or 0) <= b))
            chart.append({"label": label, "value": cnt})
        chart = _pct_rows(chart)
        total_due = round(sum(orders.mapped("amount_due")), 2)
        overdue_due = round(
            sum(orders.filtered("is_overdue").mapped("amount_due")), 2
        )
        rows = [
            {
                "id": o.id,
                "name": o.name,
                "customer": o.partner_id.name or "",
                "phone": o.phone or "",
                "a": round(o.total or 0, 2),
                "b": round(o.deposit_total or 0, 2),
                "c": round(o.amount_due or 0, 2),
                "state": dict(o._fields["state"].selection).get(o.state, o.state),
                "flag": "Overdue" if o.is_overdue else "",
            }
            for o in orders[:50]
        ]
        return {
            "subtitle": "Open balances waiting for payment",
            "chart_type": "bars",
            "chart_title": "Orders by amount due",
            "chart": chart,
            "kpis": [
                {"label": "Total outstanding", "value": "$%s" % total_due, "tone": "danger"},
                {"label": "Open invoices", "value": str(len(orders)), "tone": ""},
                {"label": "Overdue $", "value": "$%s" % overdue_due, "tone": "warn"},
            ],
            "columns": [
                {"key": "name", "label": "Order"},
                {"key": "customer", "label": "Customer"},
                {"key": "phone", "label": "Phone"},
                {"key": "a", "label": "Total $", "money": True},
                {"key": "b", "label": "Deposit $", "money": True},
                {"key": "c", "label": "Due $", "money": True},
                {"key": "state", "label": "Status"},
                {"key": "flag", "label": ""},
            ],
            "rows": rows,
        }

    def _mr_by_status(self, today):
        Preorder = self.env["qs.preorder"]
        labels = dict(self._fields["state"].selection)
        order_keys = [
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
        groups = Preorder.read_group(
            [("state", "in", order_keys)], ["state"], ["state"]
        )
        counts = {g["state"]: g["state_count"] for g in groups}
        chart = [
            {"label": labels.get(k, k), "value": counts.get(k, 0), "key": k}
            for k in order_keys
            if counts.get(k, 0)
        ]
        total = sum(r["value"] for r in chart) or 1
        for row in chart:
            row["pct"] = round(100.0 * row["value"] / total, 1)
            row["bar_style"] = "width: %.1f%%;" % row["pct"]
        rows = [
            {
                "id": 0,
                "name": r["label"],
                "customer": "",
                "a": r["value"],
                "b": r["pct"],
                "c": "",
                "state": r["key"],
            }
            for r in chart
        ]
        return {
            "subtitle": "Pipeline distribution by order status",
            "chart_type": "bars",
            "chart_title": "Orders by status",
            "chart": chart,
            "kpis": [
                {"label": "Total tracked", "value": str(sum(r["value"] for r in chart)), "tone": "primary"},
                {
                    "label": "In delivery",
                    "value": str(counts.get("ready", 0) + counts.get("delivering", 0)),
                    "tone": "mint",
                },
                {"label": "Done", "value": str(counts.get("done", 0)), "tone": ""},
            ],
            "columns": [
                {"key": "name", "label": "Status"},
                {"key": "a", "label": "Orders"},
                {"key": "b", "label": "Share %"},
            ],
            "rows": rows,
        }

    def _mr_by_source(self, today):
        Preorder = self.env["qs.preorder"]
        labels = dict(self._fields["order_source"].selection)
        groups = Preorder.read_group(
            self._mr_active() + [("order_source", "!=", False)],
            ["order_source", "total:sum"],
            ["order_source"],
        )
        chart = []
        for g in groups:
            if not g.get("order_source"):
                continue
            chart.append(
                {
                    "label": labels.get(g["order_source"], g["order_source"]),
                    "value": g["order_source_count"],
                    "sales": round(g.get("total") or 0, 2),
                    "key": g["order_source"],
                }
            )
        total = sum(r["value"] for r in chart) or 1
        for row in chart:
            row["pct"] = round(100.0 * row["value"] / total, 1)
            row["bar_style"] = "width: %.1f%%;" % row["pct"]
        sales_total = round(sum(r["sales"] for r in chart), 2)
        rows = [
            {
                "id": 0,
                "name": r["label"],
                "a": r["value"],
                "b": r["sales"],
                "c": r["pct"],
            }
            for r in chart
        ]
        return {
            "subtitle": "Where orders come from",
            "chart_type": "bars",
            "chart_title": "Orders by source",
            "chart": chart,
            "kpis": [
                {"label": "Sources", "value": str(len(chart)), "tone": ""},
                {"label": "Orders", "value": str(sum(r["value"] for r in chart)), "tone": "primary"},
                {"label": "Sales $", "value": "$%s" % sales_total, "tone": "mint"},
            ],
            "columns": [
                {"key": "name", "label": "Source"},
                {"key": "a", "label": "Orders"},
                {"key": "b", "label": "Sales $", "money": True},
                {"key": "c", "label": "Share %"},
            ],
            "rows": rows,
        }

    def _mr_by_brand(self, today):
        Line = self.env["qs.preorder.line"]
        lines = Line.search(
            [("order_id.state", "not in", ("cancelled", "refunded"))], limit=3000
        )
        rev = defaultdict(float)
        qty = defaultdict(int)
        for line in lines:
            name = line.brand_id.name if line.brand_id else "—"
            rev[name] += line.subtotal or 0.0
            qty[name] += int(line.qty or 0)
        chart = sorted(
            (
                {"label": n, "value": round(rev[n], 2), "qty": qty[n]}
                for n in rev
            ),
            key=lambda r: r["value"],
            reverse=True,
        )[:10]
        chart = _pct_rows(chart)
        rows = [
            {
                "id": 0,
                "name": r["label"],
                "a": r["qty"],
                "b": r["value"],
                "c": r["pct"],
            }
            for r in chart
        ]
        return {
            "subtitle": "Top brands by revenue",
            "chart_type": "bars",
            "chart_title": "Brand revenue ($)",
            "chart": chart,
            "kpis": [
                {"label": "Brands", "value": str(len(rev)), "tone": ""},
                {
                    "label": "Top brand $",
                    "value": "$%s" % (chart[0]["value"] if chart else 0),
                    "tone": "primary",
                },
                {
                    "label": "Units sold",
                    "value": str(sum(qty.values())),
                    "tone": "mint",
                },
            ],
            "columns": [
                {"key": "name", "label": "Brand"},
                {"key": "a", "label": "Qty"},
                {"key": "b", "label": "Revenue $", "money": True},
                {"key": "c", "label": "Share %"},
            ],
            "rows": rows,
        }

    def _mr_pnl(self, today):
        start = today.replace(day=1) - timedelta(days=150)
        Preorder = self.env["qs.preorder"]
        orders = Preorder.search(
            self._mr_active() + [("order_date_only", ">=", start)]
        )
        month_map = defaultdict(lambda: {"sales": 0.0, "cost": 0.0, "exp": 0.0, "profit": 0.0})
        for o in orders:
            d = o.order_date_only or today
            key = d.replace(day=1)
            month_map[key]["sales"] += o.total or 0.0
            month_map[key]["cost"] += o.vendor_cost_usd or 0.0
            month_map[key]["exp"] += o.expense_usd or 0.0
            month_map[key]["profit"] += o.profit_usd or 0.0
        chart = []
        for m in sorted(month_map):
            chart.append(
                {
                    "label": m.strftime("%b %y"),
                    "value": round(month_map[m]["profit"], 2),
                    "sales": round(month_map[m]["sales"], 2),
                }
            )
        chart = _pct_rows(chart)
        sales = round(sum(v["sales"] for v in month_map.values()), 2)
        profit = round(sum(v["profit"] for v in month_map.values()), 2)
        cost = round(sum(v["cost"] for v in month_map.values()), 2)
        rows = []
        for m in sorted(month_map):
            v = month_map[m]
            rows.append(
                {
                    "id": 0,
                    "name": m.strftime("%b %Y"),
                    "a": round(v["sales"], 2),
                    "b": round(v["cost"], 2),
                    "c": round(v["exp"], 2),
                    "d": round(v["profit"], 2),
                }
            )
        return {
            "subtitle": "Monthly revenue, cost and profit",
            "chart_type": "columns",
            "chart_title": "Profit by month ($)",
            "chart": chart,
            "kpis": [
                {"label": "Sales", "value": "$%s" % sales, "tone": "primary"},
                {"label": "Vendor cost", "value": "$%s" % cost, "tone": "warn"},
                {"label": "Profit", "value": "$%s" % profit, "tone": "mint"},
                {
                    "label": "Margin",
                    "value": "%s%%" % (round(100 * profit / sales, 1) if sales else 0),
                    "tone": "",
                },
            ],
            "columns": [
                {"key": "name", "label": "Month"},
                {"key": "a", "label": "Sales $", "money": True},
                {"key": "b", "label": "Vendor $", "money": True},
                {"key": "c", "label": "Expense $", "money": True},
                {"key": "d", "label": "Profit $", "money": True},
            ],
            "rows": rows,
        }

    def _mr_vendor_cost(self, today):
        VP = self.env["qs.vendor.payment"]
        pays = VP.search([], order="date desc", limit=200)
        by_vendor = defaultdict(float)
        for p in pays:
            name = p.vendor_id.name if p.vendor_id else "—"
            by_vendor[name] += p.amount_usd or 0.0
        chart = sorted(
            ({"label": n, "value": round(v, 2)} for n, v in by_vendor.items()),
            key=lambda r: r["value"],
            reverse=True,
        )[:10]
        chart = _pct_rows(chart)
        total = round(sum(by_vendor.values()), 2)
        rows = [
            {
                "id": p.id,
                "name": p.name,
                "customer": p.vendor_id.name if p.vendor_id else "",
                "date": self.env["qs.preorder"]._qs_format_datetime_ampm(p.date)
                if p.date
                else "",
                "a": round(p.amount_total or 0, 2),
                "b": round(p.amount_usd or 0, 2),
                "state": dict(p._fields["state"].selection).get(p.state, p.state)
                if "state" in p._fields
                else "",
            }
            for p in pays[:40]
        ]
        return {
            "subtitle": "Vendor payments & cost allocation",
            "chart_type": "bars",
            "chart_title": "Cost by vendor ($)",
            "chart": chart,
            "kpis": [
                {"label": "Total USD", "value": "$%s" % total, "tone": "primary"},
                {"label": "Payments", "value": str(len(pays)), "tone": ""},
                {"label": "Vendors", "value": str(len(by_vendor)), "tone": "mint"},
            ],
            "columns": [
                {"key": "name", "label": "Payment"},
                {"key": "customer", "label": "Vendor"},
                {"key": "date", "label": "Date"},
                {"key": "a", "label": "Amount", "money": True},
                {"key": "b", "label": "USD", "money": True},
                {"key": "state", "label": "State"},
            ],
            "rows": rows,
            "model": "qs.vendor.payment",
        }

    def _mr_overdue(self, today):
        Preorder = self.env["qs.preorder"]
        orders = Preorder.search([("is_overdue", "=", True)], order="expected_date asc")
        # Days overdue buckets
        buckets = [("1–3d", 1, 3), ("4–7d", 4, 7), ("8–14d", 8, 14), ("15d+", 15, 10**9)]
        chart = []
        for label, lo, hi in buckets:
            cnt = 0
            for o in orders:
                if not o.expected_date:
                    continue
                days = (today - o.expected_date).days
                if lo <= days <= hi:
                    cnt += 1
            chart.append({"label": label, "value": cnt})
        chart = _pct_rows(chart)
        due = round(sum(orders.mapped("amount_due")), 2)
        rows = [
            {
                "id": o.id,
                "name": o.name,
                "customer": o.partner_id.name or "",
                "phone": o.phone or "",
                "date": fields.Date.to_string(o.expected_date) if o.expected_date else "",
                "a": round(o.amount_due or 0, 2),
                "state": dict(o._fields["state"].selection).get(o.state, o.state),
                "flag": "Urgent" if o.is_urgent else "",
            }
            for o in orders[:50]
        ]
        return {
            "subtitle": "Orders past expected date",
            "chart_type": "bars",
            "chart_title": "Overdue by age",
            "chart": chart,
            "kpis": [
                {"label": "Overdue orders", "value": str(len(orders)), "tone": "danger"},
                {"label": "Amount due", "value": "$%s" % due, "tone": "warn"},
                {
                    "label": "Urgent",
                    "value": str(len(orders.filtered("is_urgent"))),
                    "tone": "",
                },
            ],
            "columns": [
                {"key": "name", "label": "Order"},
                {"key": "customer", "label": "Customer"},
                {"key": "phone", "label": "Phone"},
                {"key": "date", "label": "Expected"},
                {"key": "a", "label": "Due $", "money": True},
                {"key": "state", "label": "Status"},
                {"key": "flag", "label": ""},
            ],
            "rows": rows,
        }
