import base64
import logging
from urllib.parse import quote

from odoo import _, fields, http
from odoo.exceptions import AccessError, UserError
from odoo.http import request

_logger = logging.getLogger(__name__)

# Next workflow step shown as one big button on the order detail screen.
NEXT_ACTION = {
    "draft": ("action_order", "Confirm Order"),
    # vendor_ordered ← Vendor Payment · arrived ← Khai Nam Receive
    "arrived": ("action_push_to_delivery", "Push to Delivery"),
    "ready": ("action_push_to_delivery", "Push to Delivery"),
    "delivering": ("action_delivered", "Mark Delivered"),
}

STATE_LABEL = {
    "draft": "Draft",
    "ordered": "Ordered",
    "vendor_ordered": "Vendor Ordered",
    "shipping": "Shipping",
    "arrived": "Arrived",
    "ready": "Ready",
    "delivering": "Delivering",
    "delivered": "Delivered",
    "done": "Done",
    "cancelled": "Cancelled",
    "refunded": "Refunded",
    "returned": "Returned",
}

VENDOR_PAY_STATE = {
    "draft": "Draft",
    "confirmed": "Confirmed",
}

SIZE_OPTIONS = [
    ("xs", "XS"),
    ("s", "S"),
    ("m", "M"),
    ("l", "L"),
    ("xl", "XL"),
    ("xxl", "XXL"),
    ("free", "Free Size"),
    ("other", "Other"),
]


class QueenStyleKioskController(http.Controller):
    """Touch-first kiosk for staff phones / tablets. Separate from the
    desktop Odoo backend — leave that UI alone. Requires a logged-in
    Queen Style user (auth=user)."""

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _ensure_staff(self):
        user = request.env.user
        if user._is_public():
            raise AccessError(_("Please sign in to use the Queen Style kiosk."))
        return user

    # Date period dropdown (professional filter bar)
    ORDER_DATE_PERIODS = [
        ("today", "Today"),
        ("yesterday", "Yesterday"),
        ("week", "This week"),
        ("month", "This month"),
        ("last_month", "Last month"),
        ("custom", "Custom range"),
        ("all", "All dates"),
    ]
    ORDER_STATUS_FILTERS = [
        ("all", "All"),
        ("arrived", "Arrived"),
        ("waiting_arrive", "Waiting arrive"),
        ("delivery_guide", "ដឹកអោយភ្ញៀវ"),
        ("take_to_counter", "ដាក់ផ្ញើរខេត្ត"),
        ("urgent", "Urgent"),
        ("awaiting_vendor", "Not yet ordered"),
        ("delivered", "Delivered"),
        ("returned", "Return / Refund"),
        ("overdue", "Overdue"),
        ("draft", "Draft"),
    ]
    # Legacy date chip keys still accepted in URLs
    ORDER_DATE_FILTERS = ORDER_DATE_PERIODS
    ORDER_FILTERS = ORDER_DATE_PERIODS + ORDER_STATUS_FILTERS

    SHIP_METHODS = [
        ("guide", "Delivery Guide"),
        ("jt", "J&T"),
        ("vet", "VET"),
        ("capitol", "Capitol"),
        ("other", "Other"),
    ]

    VENDOR_STATUS_FILTERS = [
        ("all", "All"),
        ("draft", "Draft"),
        ("confirmed", "Confirmed"),
    ]
    # Legacy path keys still accepted (/vendor/today)
    VENDOR_FILTERS = ORDER_DATE_PERIODS + VENDOR_STATUS_FILTERS

    EXPENSE_TYPE_FILTERS = [
        ("all", "All"),
        ("khai_nam", "Khai Nam"),
        ("delivery", "Delivery"),
    ]
    EXPENSE_FILTERS = ORDER_DATE_PERIODS + EXPENSE_TYPE_FILTERS

    RETURN_FILTERS = [
        ("today", "Today"),
        ("change_size", "Change size"),
        ("refund", "Refund"),
        ("return_credit", "Keep credit"),
        ("all", "All"),
    ]

    CREDIT_FILTERS = [
        ("open", "Open"),
        ("expiring", "Expiring soon"),
        ("used", "Used"),
        ("expired", "Expired"),
        ("all", "All"),
    ]

    def _today(self):
        return fields.Date.context_today(request.env.user)

    def _yesterday(self):
        return fields.Date.subtract(self._today(), days=1)

    def _days_ago(self, days):
        return fields.Date.subtract(self._today(), days=int(days))

    def _month_bounds(self, offset=0):
        """Return (first_day, last_day) for calendar month; offset -1 = last month."""
        from calendar import monthrange
        from dateutil.relativedelta import relativedelta

        today = self._today()
        base = today.replace(day=1) + relativedelta(months=int(offset))
        last = monthrange(base.year, base.month)[1]
        return base, base.replace(day=last)

    def _parse_custom_day(self, day_raw, default=None):
        """Parse YYYY-MM-DD → date."""
        raw = (day_raw or "").strip()
        if not raw:
            return default if default is not None else self._today()
        try:
            return fields.Date.to_date(raw[:10])
        except (TypeError, ValueError):
            return default if default is not None else self._today()

    def _custom_range(self, date_from_raw=None, date_to_raw=None, day_raw=None):
        """Normalize from/to dates (swap if reversed). Legacy `day` = single day."""
        today = self._today()
        if day_raw and not date_from_raw and not date_to_raw:
            one = self._parse_custom_day(day_raw, today)
            return one, one
        date_from = self._parse_custom_day(date_from_raw, today)
        date_to = self._parse_custom_day(date_to_raw, date_from)
        if date_from > date_to:
            date_from, date_to = date_to, date_from
        return date_from, date_to

    def _local_day_bounds_utc(self, day):
        """Local calendar day → (utc_start, utc_end) naive datetimes."""
        import pytz
        from datetime import datetime, time, timedelta

        tz = self._user_tz()
        start_local = tz.localize(datetime.combine(day, time.min))
        end_local = tz.localize(
            datetime.combine(day + timedelta(days=1), time.min)
        ) - timedelta(microseconds=1)
        return (
            start_local.astimezone(pytz.UTC).replace(tzinfo=None),
            end_local.astimezone(pytz.UTC).replace(tzinfo=None),
        )

    def _period_domain_for(
        self, field, period, custom_day=None, date_from=None, date_to=None, kind="date"
    ):
        """Date/datetime domain for a period key on `field`."""
        today = self._today()
        period = (period or "today").strip()

        def _range(d0, d1):
            if kind == "datetime":
                start, _ = self._local_day_bounds_utc(d0)
                _, end = self._local_day_bounds_utc(d1)
                return [(field, ">=", start), (field, "<=", end)]
            return [(field, ">=", d0), (field, "<=", d1)]

        def _eq(day):
            if kind == "datetime":
                return _range(day, day)
            return [(field, "=", day)]

        if period in ("days_2", "2days"):
            return _eq(self._days_ago(2))
        if period in ("days_3", "3days"):
            return _eq(self._days_ago(3))
        if period == "today":
            return _eq(today)
        if period == "yesterday":
            return _eq(self._yesterday())
        if period == "week":
            return _range(self._days_ago(6), today)
        if period == "month":
            start, end = self._month_bounds(0)
            return _range(start, end)
        if period == "last_month":
            start, end = self._month_bounds(-1)
            return _range(start, end)
        if period == "custom":
            if date_from is None and date_to is None:
                one = custom_day or today
                date_from = date_to = one
            return _range(date_from, date_to)
        if period == "all":
            return []
        return _eq(today)

    def _period_domain(self, period, custom_day=None, date_from=None, date_to=None):
        """Domain for order_date_only from a date-period key."""
        return self._period_domain_for(
            "order_date_only",
            period,
            custom_day=custom_day,
            date_from=date_from,
            date_to=date_to,
            kind="date",
        )

    def _resolve_period_args(self, period=None, day=None, date_from=None, date_to=None, **kwargs):
        period_raw = (period or kwargs.get("period") or "").strip()
        day_raw = day if day is not None else kwargs.get("day")
        from_raw = date_from if date_from is not None else kwargs.get("date_from")
        to_raw = date_to if date_to is not None else kwargs.get("date_to")
        range_from, range_to = self._custom_range(from_raw, to_raw, day_raw)
        return period_raw, range_from, range_to

    def _period_counts(self, model_name, field, kind="date"):
        """Counts per date-period for a model/field (Vendor / Expense / Orders)."""
        Model = request.env[model_name]
        out = {}
        for k, _lab in self.ORDER_DATE_PERIODS:
            if k == "custom":
                out[k] = 0
                continue
            out[k] = Model.search_count(
                self._period_domain_for(field, k, kind=kind)
            )
        return out

    def _date_chip_list(
        self,
        base_path,
        date_period,
        status_key=None,
        range_from=None,
        range_to=None,
        period_counts=None,
        query_extra="",
    ):
        """Build date-period chips with counts + hrefs (same look as Orders)."""
        counts = period_counts or {}
        chips = []
        for k, lab in self.ORDER_DATE_PERIODS:
            if status_key and status_key != "all":
                href = "%s/%s?period=%s" % (base_path, status_key, k)
            else:
                href = "%s/%s" % (base_path, k)
            if k == "custom":
                sep = "&" if "?" in href else "?"
                if "period=" not in href:
                    href += "%speriod=custom" % sep
                    sep = "&"
                if range_from and range_to:
                    href += "%sdate_from=%s&date_to=%s" % (sep, range_from, range_to)
            if query_extra:
                sep = "&" if "?" in href else "?"
                href += "%s%s" % (sep, query_extra.lstrip("?&"))
            chips.append(
                {
                    "key": k,
                    "label": lab,
                    "count": counts.get(k, 0) if k != "custom" else 0,
                    "href": href,
                }
            )
        return chips

    def _period_label(self, period, custom_day=None, date_from=None, date_to=None):
        labels = dict(self.ORDER_DATE_PERIODS)
        if period == "custom":
            if date_from and date_to:
                if date_from == date_to:
                    return _("Custom · %s") % date_from.strftime("%d/%m/%Y")
                return _("Custom · %s – %s") % (
                    date_from.strftime("%d/%m/%Y"),
                    date_to.strftime("%d/%m/%Y"),
                )
            if custom_day:
                return _("Custom · %s") % custom_day.strftime("%d/%m/%Y")
        if period == "days_2":
            return _("2 days ago")
        if period == "days_3":
            return _("3 days ago")
        return labels.get(period, labels.get("today", "Today"))

    def _user_tz(self):
        import pytz

        return pytz.timezone(request.env.user.tz or "Asia/Phnom_Penh")

    def _local_day_start_utc(self):
        """Start of Cambodia / user local day as UTC-naive datetime."""
        import pytz
        from datetime import datetime

        today = self._today()
        tz = self._user_tz()
        start = tz.localize(datetime(today.year, today.month, today.day, 0, 0, 0))
        return start.astimezone(pytz.UTC).replace(tzinfo=None)

    def _kiosk_now_local_input(self):
        """Current local time for <input type='datetime-local'>."""
        import pytz

        utc = pytz.UTC.localize(fields.Datetime.to_datetime(fields.Datetime.now()))
        local = utc.astimezone(self._user_tz())
        return local.strftime("%Y-%m-%dT%H:%M")

    def _kiosk_dt_local_input(self, value):
        """UTC datetime → datetime-local string in user TZ."""
        if not value:
            return self._kiosk_now_local_input()
        import pytz

        dt = fields.Datetime.to_datetime(value)
        if getattr(dt, "tzinfo", None) is None:
            dt = pytz.UTC.localize(dt)
        return dt.astimezone(self._user_tz()).strftime("%Y-%m-%dT%H:%M")

    def _parse_kiosk_order_date(self, order_date_raw):
        """Parse datetime-local (Cambodia) → UTC-naive for order_date."""
        raw = (order_date_raw or "").strip()
        if not raw:
            return fields.Datetime.now()
        from datetime import datetime

        import pytz

        try:
            local_naive = datetime.strptime(raw.replace("T", " ")[:16], "%Y-%m-%d %H:%M")
        except ValueError as exc:
            raise UserError(_("Invalid order date & time.")) from exc
        local = self._user_tz().localize(local_naive)
        return local.astimezone(pytz.UTC).replace(tzinfo=None)

    def _order_status_domain(self, status_key):
        active = ("done", "cancelled", "refunded", "returned")
        domains = {
            "urgent": [
                ("is_urgent", "=", True),
                ("state", "not in", active),
            ],
            "awaiting_vendor": [("state", "=", "ordered")],
            "waiting_arrive": [("state", "in", ("vendor_ordered", "shipping"))],
            "arrived": [("state", "=", "arrived")],
            "delivery_guide": [
                ("state", "in", ("ready", "delivering")),
                "|",
                ("shipping_method", "=", "guide"),
                ("shipping_method", "=", False),
            ],
            "take_to_counter": [
                ("state", "in", ("ready", "delivering")),
                ("shipping_method", "in", ("jt", "vet", "capitol", "other")),
            ],
            "to_deliver": [("state", "in", ("ready", "delivering"))],
            "delivered": [("state", "in", ("delivered", "done"))],
            "returned": [("state", "in", ("returned", "refunded"))],
            "overdue": [("is_overdue", "=", True)],
            "draft": [("state", "=", "draft")],
            "all": [],
        }
        return domains.get(status_key, [])

    def _order_domain(self, filter_key, period=None, custom_day=None):
        """Build domain: date period and/or status filter."""
        date_keys = {k for k, _ in self.ORDER_DATE_PERIODS} | {
            "days_2",
            "days_3",
        }
        status_keys = {k for k, _ in self.ORDER_STATUS_FILTERS} | {"to_deliver"}

        if filter_key in date_keys and not period:
            return self._period_domain(filter_key, custom_day)
        if filter_key in status_keys:
            domain = list(self._order_status_domain(filter_key))
            if period and period != "all":
                domain = self._period_domain(period, custom_day) + domain
            return domain
        if period:
            return self._period_domain(period, custom_day)
        return self._period_domain("today")

    def _counts(self):
        Preorder = request.env["qs.preorder"]
        VP = request.env["qs.vendor.payment"]
        Exp = request.env["qs.expense"]
        Case = request.env["qs.return.case"]
        Credit = request.env["qs.customer.credit"]
        today = self._today()
        shipping = request.env.ref(
            "queen_style.expense_cat_shipping", raise_if_not_found=False
        )
        delivery_cat = request.env.ref(
            "queen_style.expense_cat_delivery_man", raise_if_not_found=False
        )
        counts = {
            "today": Preorder.search_count(self._period_domain("today")),
            "yesterday": Preorder.search_count(self._period_domain("yesterday")),
            "week": Preorder.search_count(self._period_domain("week")),
            "month": Preorder.search_count(self._period_domain("month")),
            "last_month": Preorder.search_count(self._period_domain("last_month")),
            "custom": 0,
            "all": Preorder.search_count([]),
            "urgent": Preorder.search_count(self._order_status_domain("urgent")),
            "awaiting_vendor": Preorder.search_count(
                self._order_status_domain("awaiting_vendor")
            ),
            "waiting_arrive": Preorder.search_count(
                self._order_status_domain("waiting_arrive")
            ),
            "arrived": Preorder.search_count(self._order_status_domain("arrived")),
            "delivery_guide": Preorder.search_count(
                self._order_status_domain("delivery_guide")
            ),
            "take_to_counter": Preorder.search_count(
                self._order_status_domain("take_to_counter")
            ),
            "to_deliver": Preorder.search_count(
                self._order_status_domain("to_deliver")
            ),
            "delivered": Preorder.search_count(self._order_status_domain("delivered")),
            "overdue": Preorder.search_count(self._order_status_domain("overdue")),
            "draft": Preorder.search_count(self._order_status_domain("draft")),
            "returned": Preorder.search_count(self._order_status_domain("returned")),
            "vendor_today": VP.search_count(
                [("date", ">=", self._local_day_start_utc())]
            ),
            "vendor_draft": VP.search_count([("state", "=", "draft")]),
            "vendor_confirmed": VP.search_count([("state", "=", "confirmed")]),
            "vendor_all": VP.search_count([]),
            "expense_today": Exp.search_count([("date", "=", today)]),
            "expense_khai_nam": Exp.search_count(
                [("category_id", "=", shipping.id)] if shipping else [("id", "=", 0)]
            ),
            "expense_delivery": Exp.search_count(
                [("category_id", "=", delivery_cat.id)]
                if delivery_cat
                else [("id", "=", 0)]
            ),
            "expense_all": Exp.search_count([]),
            "return_today": Case.search_count(
                [("state", "=", "done"), ("date_only", "=", today)]
            ),
            "return_change_size": Case.search_count(
                [("state", "=", "done"), ("case_type", "=", "change_size")]
            ),
            "return_refund": Case.search_count(
                [("state", "=", "done"), ("case_type", "=", "refund")]
            ),
            "return_return_credit": Case.search_count(
                [("state", "=", "done"), ("case_type", "=", "return_credit")]
            ),
            "return_all": Case.search_count([("state", "=", "done")]),
            "credit_open": Credit.search_count(
                [
                    ("state", "in", ("open", "partial")),
                    ("amount_left", ">", 0),
                    ("expiry_date", ">=", today),
                ]
            ),
            "credit_expiring": Credit.search_count(
                [("is_expiring_soon", "=", True), ("amount_left", ">", 0)]
            ),
            "credit_used": Credit.search_count([("state", "=", "used")]),
            "credit_expired": Credit.search_count([("state", "=", "expired")]),
            "credit_all": Credit.search_count([]),
        }
        return counts

    def _return_domain(self, filter_key):
        today = self._today()
        base = [("state", "=", "done")]
        domains = {
            "today": base + [("date_only", "=", today)],
            "change_size": base + [("case_type", "=", "change_size")],
            "refund": base + [("case_type", "=", "refund")],
            "return_credit": base + [("case_type", "=", "return_credit")],
            "all": base,
        }
        return domains.get(filter_key, base)

    def _credit_domain(self, filter_key):
        today = self._today()
        domains = {
            "open": [
                ("state", "in", ("open", "partial")),
                ("amount_left", ">", 0),
                ("expiry_date", ">=", today),
            ],
            "expiring": [("is_expiring_soon", "=", True), ("amount_left", ">", 0)],
            "used": [("state", "=", "used")],
            "expired": [("state", "=", "expired")],
            "all": [],
        }
        return domains.get(filter_key, domains["open"])

    def _vendor_status_domain(self, status_key):
        domains = {
            "draft": [("state", "=", "draft")],
            "confirmed": [("state", "=", "confirmed")],
            "all": [],
        }
        return domains.get(status_key, [])

    def _vendor_domain(self, filter_key, period=None, date_from=None, date_to=None):
        """Compat + combined date/status domain for vendor payments."""
        date_keys = {k for k, _ in self.ORDER_DATE_PERIODS} | {"days_2", "days_3"}
        if filter_key in ("draft", "confirmed"):
            domain = list(self._vendor_status_domain(filter_key))
            if period and period != "all":
                domain = (
                    self._period_domain_for(
                        "date",
                        period,
                        date_from=date_from,
                        date_to=date_to,
                        kind="datetime",
                    )
                    + domain
                )
            return domain
        if filter_key in date_keys or filter_key == "today":
            return self._period_domain_for(
                "date",
                filter_key if filter_key != "all" else (period or "today"),
                date_from=date_from,
                date_to=date_to,
                kind="datetime",
            )
        if filter_key == "all":
            if period and period != "all":
                return self._period_domain_for(
                    "date",
                    period,
                    date_from=date_from,
                    date_to=date_to,
                    kind="datetime",
                )
            return []
        return self._period_domain_for("date", "today", kind="datetime")

    def _expense_type_domain(self, type_key):
        shipping = request.env.ref(
            "queen_style.expense_cat_shipping", raise_if_not_found=False
        )
        delivery_cat = request.env.ref(
            "queen_style.expense_cat_delivery_man", raise_if_not_found=False
        )
        domains = {
            "khai_nam": (
                [("category_id", "=", shipping.id)] if shipping else [("id", "=", 0)]
            ),
            "delivery": (
                [("category_id", "=", delivery_cat.id)]
                if delivery_cat
                else [("id", "=", 0)]
            ),
            "all": [],
        }
        return domains.get(type_key, [])

    def _expense_domain(self, filter_key, period=None, date_from=None, date_to=None):
        date_keys = {k for k, _ in self.ORDER_DATE_PERIODS} | {"days_2", "days_3"}
        if filter_key in ("khai_nam", "delivery"):
            domain = list(self._expense_type_domain(filter_key))
            if period and period != "all":
                domain = (
                    self._period_domain_for(
                        "date",
                        period,
                        date_from=date_from,
                        date_to=date_to,
                        kind="date",
                    )
                    + domain
                )
            return domain
        if filter_key in date_keys:
            return self._period_domain_for(
                "date",
                filter_key,
                date_from=date_from,
                date_to=date_to,
                kind="date",
            )
        if filter_key == "all":
            if period and period != "all":
                return self._period_domain_for(
                    "date",
                    period,
                    date_from=date_from,
                    date_to=date_to,
                    kind="date",
                )
            return []
        return self._period_domain_for("date", "today", kind="date")

    def _render(self, template, **values):
        self._ensure_staff()
        values.setdefault("user", request.env.user)
        values.setdefault("state_label", STATE_LABEL)
        counts = values.get("counts") or self._counts()
        values["counts"] = counts
        values.setdefault(
            "order_date_periods",
            [
                {"key": k, "label": lab, "count": counts.get(k, 0)}
                for k, lab in self.ORDER_DATE_PERIODS
            ],
        )
        values.setdefault(
            "order_date_filters",
            values["order_date_periods"],
        )
        values.setdefault(
            "order_status_filters",
            [
                {"key": k, "label": lab, "count": counts.get(k, 0)}
                for k, lab in self.ORDER_STATUS_FILTERS
            ],
        )
        values.setdefault(
            "order_filters",
            [
                {"key": k, "label": lab, "count": counts.get(k, 0)}
                for k, lab in self.ORDER_FILTERS
            ],
        )
        values.setdefault("date_period", "today")
        values.setdefault("custom_day", self._today())
        values.setdefault("date_from", self._today())
        values.setdefault("date_to", self._today())
        values.setdefault("status_key", None)
        values.setdefault("active_status", "all")
        values.setdefault(
            "vendor_status_filters",
            [
                {"key": k, "label": lab, "count": counts.get("vendor_%s" % k, 0)}
                for k, lab in self.VENDOR_STATUS_FILTERS
            ],
        )
        values.setdefault(
            "vendor_filters",
            values["vendor_status_filters"],
        )
        values.setdefault(
            "expense_type_filters",
            [
                {
                    "key": k,
                    "label": lab,
                    "count": counts.get(
                        "expense_%s" % (k if k != "all" else "all"), 0
                    ),
                }
                for k, lab in self.EXPENSE_TYPE_FILTERS
            ],
        )
        values.setdefault(
            "expense_filters",
            values["expense_type_filters"],
        )
        values.setdefault("date_period", "today")
        values.setdefault("date_chips", [])
        values.setdefault("date_from", self._today())
        values.setdefault("date_to", self._today())
        values.setdefault(
            "return_filters",
            [
                {"key": k, "label": lab, "count": counts.get("return_%s" % k, 0)}
                for k, lab in self.RETURN_FILTERS
            ],
        )
        values.setdefault(
            "credit_filters",
            [
                {"key": k, "label": lab, "count": counts.get("credit_%s" % k, 0)}
                for k, lab in self.CREDIT_FILTERS
            ],
        )
        values.setdefault("error", None)
        values.setdefault("notice", None)
        values.setdefault("vendor_pay_state", VENDOR_PAY_STATE)
        values.setdefault("csrf_token", request.csrf_token())
        values.setdefault(
            "pay_methods",
            request.env["qs.payment.method"].get_kiosk_methods(),
        )
        return request.render(template, values)

    # ------------------------------------------------------------------
    # Home — dashboard (KPIs + charts) + quick actions
    # ------------------------------------------------------------------
    @http.route(["/qs/kiosk", "/qs/kiosk/", "/qs/kiosk/dashboard"], type="http", auth="user", website=False, sitemap=False)
    def kiosk_home(self, **kwargs):
        dash = request.env["qs.preorder"].get_dashboard_data()
        return self._render(
            "queen_style.qs_kiosk_home",
            dash=dash,
            page_title="Queen Style Dashboard",
        )

    # ------------------------------------------------------------------
    # Order lists
    # ------------------------------------------------------------------
    def _arrived_desk_groups(self, orders):
        """Split Arrived list: PP/Province × paid/unpaid (+ need info)."""
        groups = {
            "pp_paid": [],
            "pp_unpaid": [],
            "province_paid": [],
            "province_unpaid": [],
            "pending": [],
        }
        for order in orders.sorted(key=lambda o: o.order_date or o.create_date):
            zone = order.get_kiosk_delivery_zone()
            # Ready-to-ship when Arrived dresses are paid (Not yet may still be due)
            ready = order.get_kiosk_is_arrived_paid()
            if zone == "pp":
                groups["pp_paid" if ready else "pp_unpaid"].append(order)
            elif zone == "province":
                groups["province_paid" if ready else "province_unpaid"].append(order)
            else:
                groups["pending"].append(order)
        return groups

    @http.route(
        ["/qs/kiosk/orders", "/qs/kiosk/orders/<string:filter_key>"],
        type="http",
        auth="user",
        website=False,
        sitemap=False,
    )
    def kiosk_orders(
        self,
        filter_key="today",
        period=None,
        day=None,
        date_from=None,
        date_to=None,
        **kwargs
    ):
        titles = dict(self.ORDER_FILTERS)
        titles["to_deliver"] = "Out for delivery"  # legacy URL
        titles["days_2"] = "2 days ago"
        titles["days_3"] = "3 days ago"
        # Old combined list → Delivery guide
        if filter_key == "to_deliver":
            return request.redirect("/qs/kiosk/orders/delivery_guide")

        date_keys = {k for k, _ in self.ORDER_DATE_PERIODS} | {"days_2", "days_3"}
        status_keys = {k for k, _ in self.ORDER_STATUS_FILTERS}

        period_raw = (period or kwargs.get("period") or "").strip()
        day_raw = day if day is not None else kwargs.get("day")
        from_raw = date_from if date_from is not None else kwargs.get("date_from")
        to_raw = date_to if date_to is not None else kwargs.get("date_to")
        range_from, range_to = self._custom_range(from_raw, to_raw, day_raw)

        if filter_key in status_keys:
            status_key = filter_key
            date_period = period_raw or "all"
        elif filter_key in date_keys:
            status_key = None
            date_period = period_raw or filter_key
            filter_key = date_period if date_period != "custom" else "custom"
        else:
            status_key = None
            date_period = period_raw or "today"
            filter_key = date_period

        if date_period not in date_keys:
            date_period = "today"

        period_kwargs = {}
        if date_period == "custom":
            period_kwargs = {"date_from": range_from, "date_to": range_to}

        if status_key:
            domain = list(self._order_status_domain(status_key))
            if date_period != "all":
                domain = self._period_domain(date_period, **period_kwargs) + domain
        else:
            domain = self._period_domain(date_period, **period_kwargs)

        orders = request.env["qs.preorder"].search(
            domain, order="order_date desc, id desc", limit=120
        )
        arrived_groups = (
            self._arrived_desk_groups(orders) if status_key == "arrived" else {}
        )

        period_label = self._period_label(date_period, **period_kwargs)
        if status_key and status_key != "all":
            status_label = titles.get(status_key, status_key)
            page_title = (
                "%s · %s" % (status_label, period_label)
                if date_period != "all"
                else status_label
            )
        else:
            page_title = period_label

        counts = self._counts()
        # Chip "All" = date-only list for current period
        active_status = status_key if status_key else "all"
        status_filters = []
        for k, lab in self.ORDER_STATUS_FILTERS:
            if k == "all":
                if date_period and date_period != "all":
                    href = "/qs/kiosk/orders/%s" % date_period
                    if date_period == "custom":
                        href += "?period=custom&date_from=%s&date_to=%s" % (
                            range_from,
                            range_to,
                        )
                else:
                    href = "/qs/kiosk/orders/all"
            else:
                href = "/qs/kiosk/orders/%s" % k
                if date_period and date_period != "all":
                    href += "?period=%s" % date_period
                    if date_period == "custom":
                        href += "&date_from=%s&date_to=%s" % (range_from, range_to)
            status_filters.append(
                {
                    "key": k,
                    "label": lab,
                    "count": counts.get(k, 0) if k != "all" else counts.get(
                        date_period if date_period != "custom" else "all", 0
                    ),
                    "href": href,
                }
            )

        return self._render(
            "queen_style.qs_kiosk_orders",
            orders=orders,
            filter_key=active_status if active_status != "all" else (
                status_key or date_period
            ),
            status_key=status_key,
            active_status=active_status,
            date_period=date_period,
            custom_day=range_from,
            date_from=range_from,
            date_to=range_to,
            page_title=page_title,
            ship_methods=self.SHIP_METHODS,
            arrived_groups=arrived_groups,
            order_status_filters=status_filters,
            counts=counts,
            notice=kwargs.get("notice"),
            error=kwargs.get("error"),
        )

    @http.route(
        ["/qs/kiosk/order/<int:order_id>/dispatch"],
        type="http",
        auth="user",
        website=False,
        sitemap=False,
        methods=["POST"],
        csrf=True,
    )
    def kiosk_order_dispatch(
        self, order_id, shipping_method="guide", tracking="", **kwargs
    ):
        """Arrived → out for delivery (Guide / J&T / VET / Capitol)."""
        order = request.env["qs.preorder"].browse(order_id).exists()
        if not order:
            return request.redirect("/qs/kiosk/orders/arrived")
        try:
            method = (shipping_method or "guide").strip()
            labels = dict(self.SHIP_METHODS)
            if method not in labels:
                method = "guide"
            order.action_dispatch(method=method, tracking=tracking)
            notice = _("Marked for %s — %s.") % (labels[method], order.name)
            return request.redirect(
                "/qs/kiosk/orders/arrived?notice=%s" % quote(notice)
            )
        except (UserError, AccessError) as exc:
            return request.redirect(
                "/qs/kiosk/orders/arrived?error=%s" % quote(str(exc))
            )

    @http.route(
        ["/qs/kiosk/order/<int:order_id>/zone"],
        type="http",
        auth="user",
        website=False,
        sitemap=False,
        methods=["POST"],
        csrf=True,
    )
    def kiosk_order_zone(self, order_id, delivery_zone="pending", **kwargs):
        """Set Phnom Penh / Province / Not yet on Arrived desk."""
        order = request.env["qs.preorder"].browse(order_id).exists()
        if not order:
            return request.redirect("/qs/kiosk/orders/arrived")
        zone = (
            delivery_zone
            if delivery_zone in ("pp", "province", "pending")
            else "pending"
        )
        order.write({"delivery_zone": zone})
        return request.redirect("/qs/kiosk/orders/arrived")

    @http.route(
        ["/qs/kiosk/order/<int:order_id>/courier"],
        type="http",
        auth="user",
        website=False,
        sitemap=False,
        methods=["POST"],
        csrf=True,
    )
    def kiosk_order_courier(
        self, order_id, shipping_method="", tracking="", **kwargs
    ):
        """Save Province courier (J&T / VET / …) without shipping yet."""
        order = request.env["qs.preorder"].browse(order_id).exists()
        if not order:
            return request.redirect("/qs/kiosk/orders/arrived")
        try:
            order.action_save_courier(
                method=shipping_method, tracking=tracking if tracking is not None else ""
            )
            label = order.get_kiosk_courier_short() or (shipping_method or "").upper()
            notice = _("Saved courier %s — %s.") % (label, order.name)
            return request.redirect(
                "/qs/kiosk/orders/arrived?notice=%s" % quote(notice)
            )
        except (UserError, AccessError) as exc:
            return request.redirect(
                "/qs/kiosk/orders/arrived?error=%s" % quote(str(exc))
            )

    @http.route(
        ["/qs/kiosk/order/<int:order_id>/revert_payment"],
        type="http",
        auth="user",
        website=False,
        sitemap=False,
        methods=["POST"],
        csrf=True,
    )
    def kiosk_order_revert_payment(
        self, order_id, payment_id="", all_balance="", redirect="", **kwargs
    ):
        """Undo balance payment(s) — deposit stays. Then Mark Paid again."""
        self._ensure_staff()
        order = request.env["qs.preorder"].browse(order_id).exists()
        if not order:
            return request.redirect("/qs/kiosk/orders/today")
        dest = (redirect or "").strip()
        if not dest.startswith("/qs/kiosk/"):
            dest = "/qs/kiosk/order/%s" % order.id
        try:
            order.action_revert_balance_payment(
                payment_id=payment_id or None,
                all_balance=str(all_balance or "") in ("1", "true", "yes", "on"),
            )
            notice = _(
                "Balance payment reverted on %s. Deposit kept — Mark Paid again."
            ) % (order.name,)
            sep = "&" if "?" in dest else "?"
            return request.redirect("%s%snotice=%s" % (dest, sep, quote(notice)))
        except (UserError, AccessError, ValueError) as exc:
            sep = "&" if "?" in dest else "?"
            return request.redirect("%s%serror=%s" % (dest, sep, quote(str(exc))))

    @http.route(
        ["/qs/kiosk/order/<int:order_id>/mark_paid"],
        type="http",
        auth="user",
        website=False,
        sitemap=False,
        methods=["POST"],
        csrf=True,
    )
    def kiosk_order_mark_paid(
        self, order_id, method="Cash", amount="", redirect="", new_method="", **kwargs
    ):
        """Mark balance paid — prefer Arrived dresses only (partial OK)."""
        order = request.env["qs.preorder"].browse(order_id).exists()
        if not order:
            return request.redirect("/qs/kiosk/orders/arrived")
        dest = (redirect or "").strip()
        if not dest.startswith("/qs/kiosk/"):
            dest = "/qs/kiosk/orders/arrived"
        try:
            if order.get_kiosk_is_paid():
                notice = _("%s already paid.") % order.name
            else:
                pay_method = (method or "Cash").strip()
                if pay_method == "__new__":
                    pay_method = (new_method or "").strip()
                if not pay_method:
                    pay_method = "Cash"
                suggest = order.get_kiosk_suggest_pay_amount()
                try:
                    paid_amt = (
                        round(float(amount), 2)
                        if amount not in (None, "")
                        else suggest
                    )
                except (TypeError, ValueError):
                    paid_amt = suggest
                raw_lines = kwargs.get("line_ids")
                if raw_lines is None:
                    line_ids = []
                elif isinstance(raw_lines, (list, tuple)):
                    line_ids = list(raw_lines)
                else:
                    line_ids = [raw_lines]
                order.action_mark_balance_paid(
                    method=pay_method, amount=paid_amt, line_ids=line_ids
                )
                notice = _("Paid %.2f$ · %s — %s.") % (
                    paid_amt,
                    pay_method,
                    order.name,
                )
            sep = "&" if "?" in dest else "?"
            return request.redirect("%s%snotice=%s" % (dest, sep, quote(notice)))
        except (UserError, AccessError, ValueError) as exc:
            sep = "&" if "?" in dest else "?"
            return request.redirect("%s%serror=%s" % (dest, sep, quote(str(exc))))

    @http.route(
        ["/qs/kiosk/order/<int:order_id>/remark"],
        type="http",
        auth="user",
        website=False,
        sitemap=False,
        methods=["POST"],
        csrf=True,
    )
    def kiosk_order_remark(self, order_id, ship_remark="", **kwargs):
        """Save shipping remark (province prepare list)."""
        order = request.env["qs.preorder"].browse(order_id).exists()
        if not order:
            return request.redirect("/qs/kiosk/orders/arrived")
        order.write({"ship_remark": (ship_remark or "").strip() or False})
        return request.redirect("/qs/kiosk/orders/arrived")

    # ------------------------------------------------------------------
    # Vendor payments
    # ------------------------------------------------------------------
    @http.route(
        ["/qs/kiosk/vendor/payment/<int:payment_id>"],
        type="http",
        auth="user",
        website=False,
        sitemap=False,
    )
    def kiosk_vendor_payment(self, payment_id, notice=None, error=None, **kwargs):
        pay = request.env["qs.vendor.payment"].browse(payment_id).exists()
        if not pay:
            return request.redirect("/qs/kiosk/vendor/today")
        edit_mode = pay.state == "draft" and (
            bool(error)
            or str(kwargs.get("edit") or "") in ("1", "true", "yes")
        )
        return self._render(
            "queen_style.qs_kiosk_vendor_payment",
            pay=pay,
            page_title=pay.name,
            notice=notice,
            error=error,
            vendor_pay_state=VENDOR_PAY_STATE,
            edit_mode=edit_mode,
            pay_date_value=self._kiosk_dt_local_input(pay.date),
        )

    @http.route(
        ["/qs/kiosk/vendor/payment/<int:payment_id>/edit"],
        type="http",
        auth="user",
        website=False,
        sitemap=False,
        methods=["POST"],
        csrf=True,
    )
    def kiosk_vendor_payment_edit(
        self,
        payment_id,
        pay_date=None,
        discount_type=None,
        discount_percent=None,
        amount_discount=None,
        amount_shipping=None,
        amount_fee=None,
        exchange_rate=None,
        note=None,
        load_pending=None,
        confirm=None,
        **kwargs
    ):
        """Edit draft vendor payment (costs + money) from kiosk."""
        pay = request.env["qs.vendor.payment"].browse(payment_id).exists()
        if not pay:
            return request.redirect("/qs/kiosk/vendor/today")
        try:
            if pay.state != "draft":
                raise UserError(_("Only a draft payment can be edited."))

            if load_pending:
                pay.action_load_pending_orders()
                return request.redirect(
                    "/qs/kiosk/vendor/payment/%s?edit=1&notice=%s"
                    % (payment_id, quote(_("Pending orders loaded.")))
                )

            form = request.httprequest.form
            dtype = (
                discount_type if discount_type in ("amount", "percent") else pay.discount_type
            )
            vals = {
                "date": self._parse_kiosk_order_date(pay_date),
                "discount_type": dtype,
                "discount_percent": float(discount_percent or 0)
                if dtype == "percent"
                else 0.0,
                "amount_discount": float(amount_discount or 0)
                if dtype == "amount"
                else 0.0,
                "amount_shipping": max(float(amount_shipping or 0), 0.0),
                "amount_fee": max(float(amount_fee or 0), 0.0),
                "exchange_rate": max(float(exchange_rate or 0), 1.0),
                "note": (note or "").strip() or False,
            }
            pay.write(vals)

            # Update / remove allocation lines
            included = {int(x) for x in form.getlist("include") if str(x).isdigit()}
            line_ids = form.getlist("payment_line_id")
            costs = form.getlist("cost_vnd")
            cost_by_pl = {}
            for idx, plid in enumerate(line_ids):
                try:
                    cost_by_pl[int(plid)] = float(costs[idx] if idx < len(costs) else 0)
                except (TypeError, ValueError):
                    continue

            to_remove = pay.line_ids.filtered(lambda pl: pl.id not in included)
            if to_remove:
                to_remove.unlink()
            for pl in pay.line_ids:
                cost = cost_by_pl.get(pl.id, pl.cost_vnd or 0.0)
                if cost <= 0:
                    raise UserError(
                        _("Enter Cost (VND) for %s · %s.")
                        % (pl.order_id.name, pl.size)
                    )
                if abs((pl.cost_vnd or 0.0) - cost) > 0.5:
                    pl.write({"cost_vnd": cost})

            if not pay.line_ids:
                raise UserError(_("Keep at least one order line on the payment."))

            if confirm:
                pay.action_confirm()
                notice = _("Payment saved and confirmed.")
            else:
                notice = _("Draft payment updated.")
            return request.redirect(
                "/qs/kiosk/vendor/payment/%s?notice=%s" % (payment_id, quote(notice))
            )
        except (UserError, AccessError, ValueError) as exc:
            return self.kiosk_vendor_payment(payment_id, error=str(exc), edit="1")

    @http.route(
        ["/qs/kiosk/vendor/payment/<int:payment_id>/confirm"],
        type="http",
        auth="user",
        website=False,
        sitemap=False,
        methods=["POST"],
        csrf=True,
    )
    def kiosk_vendor_payment_confirm(self, payment_id, **kwargs):
        pay = request.env["qs.vendor.payment"].browse(payment_id).exists()
        if not pay:
            return request.redirect("/qs/kiosk/vendor/today")
        try:
            pay.action_confirm()
            return request.redirect(
                "/qs/kiosk/vendor/payment/%s?notice=%s"
                % (payment_id, quote(_("Payment confirmed — orders → Vendor Ordered.")))
            )
        except (UserError, AccessError) as exc:
            return self.kiosk_vendor_payment(payment_id, error=str(exc))

    @http.route(
        ["/qs/kiosk/vendor/payment/<int:payment_id>/reset"],
        type="http",
        auth="user",
        website=False,
        sitemap=False,
        methods=["POST"],
        csrf=True,
    )
    def kiosk_vendor_payment_reset(self, payment_id, **kwargs):
        pay = request.env["qs.vendor.payment"].browse(payment_id).exists()
        if not pay:
            return request.redirect("/qs/kiosk/vendor/today")
        try:
            if not request.env.user.has_group("queen_style.group_qs_manager"):
                raise UserError(_("Only a Manager can reset a confirmed payment."))
            pay.action_reset_draft()
            return request.redirect(
                "/qs/kiosk/vendor/payment/%s?notice=%s"
                % (payment_id, quote(_("Payment reset to draft.")))
            )
        except (UserError, AccessError) as exc:
            return self.kiosk_vendor_payment(payment_id, error=str(exc))

    @http.route(
        ["/qs/kiosk/vendor/payment/<int:payment_id>/telegram"],
        type="http",
        auth="user",
        website=False,
        sitemap=False,
        methods=["POST"],
        csrf=True,
    )
    def kiosk_vendor_payment_telegram(self, payment_id, **kwargs):
        pay = request.env["qs.vendor.payment"].browse(payment_id).exists()
        if not pay:
            return request.redirect("/qs/kiosk/vendor/today")
        try:
            pay.action_send_telegram()
            return request.redirect(
                "/qs/kiosk/vendor/payment/%s?notice=%s"
                % (payment_id, quote(_("Sent to Vendor Telegram group.")))
            )
        except (UserError, AccessError) as exc:
            return self.kiosk_vendor_payment(payment_id, error=str(exc))

    def _kiosk_vnd_rate(self):
        vnd = request.env.ref("base.VND", raise_if_not_found=False)
        if not vnd:
            return 40000.0
        return (
            request.env["qs.exchange.rate.default"].get_default_rate(vnd.id) or 40000.0
        )

    def _kiosk_vendor_new_context(self, vendor_id=None, error=None, **form):
        Vendor = request.env["qs.vendor"]
        vendors = Vendor.search([("active", "=", True)], order="name")
        vendor = Vendor.browse(int(vendor_id)).exists() if vendor_id else Vendor.browse()
        pending = (
            request.env["qs.vendor.payment"].new({"vendor_id": vendor.id})
            ._pending_order_lines_for_vendor()
            if vendor
            else request.env["qs.preorder.line"]
        )
        return dict(
            vendors=vendors,
            vendor=vendor,
            pending_lines=pending,
            page_title="New vendor payment",
            error=error,
            pay_date_value=form.get("pay_date_value") or self._kiosk_now_local_input(),
            discount_type=form.get("discount_type") or "amount",
            discount_percent=form.get("discount_percent") or "0",
            amount_discount=form.get("amount_discount") or "0",
            amount_shipping=form.get("amount_shipping") or "0",
            amount_fee=form.get("amount_fee") or "0",
            exchange_rate=form.get("exchange_rate") or ("%.0f" % self._kiosk_vnd_rate()),
            note=form.get("note") or "",
            cost_map=form.get("cost_map") or {},
        )

    @http.route(
        ["/qs/kiosk/vendor/new"],
        type="http",
        auth="user",
        website=False,
        sitemap=False,
        methods=["GET"],
    )
    def kiosk_vendor_new(self, vendor_id=None, error=None, **kwargs):
        return self._render(
            "queen_style.qs_kiosk_vendor_new",
            **self._kiosk_vendor_new_context(vendor_id=vendor_id, error=error),
        )

    @http.route(
        ["/qs/kiosk/vendor/new"],
        type="http",
        auth="user",
        website=False,
        sitemap=False,
        methods=["POST"],
        csrf=True,
    )
    def kiosk_vendor_new_submit(
        self,
        vendor_id=None,
        pay_date=None,
        discount_type=None,
        discount_percent=None,
        amount_discount=None,
        amount_shipping=None,
        amount_fee=None,
        exchange_rate=None,
        note=None,
        confirm=None,
        load_only=None,
        **kwargs
    ):
        """Create vendor payment from kiosk (same fields as backend)."""
        form = request.httprequest.form
        cost_map = {}
        line_ids = form.getlist("order_line_id")
        costs = form.getlist("cost_vnd")
        for idx, lid in enumerate(line_ids):
            try:
                cost_map[int(lid)] = costs[idx] if idx < len(costs) else "0"
            except (TypeError, ValueError):
                continue

        ctx = {
            "pay_date_value": (pay_date or "").strip() or self._kiosk_now_local_input(),
            "discount_type": discount_type if discount_type in ("amount", "percent") else "amount",
            "discount_percent": discount_percent or "0",
            "amount_discount": amount_discount or "0",
            "amount_shipping": amount_shipping or "0",
            "amount_fee": amount_fee or "0",
            "exchange_rate": exchange_rate or ("%.0f" % self._kiosk_vnd_rate()),
            "note": (note or "").strip(),
            "cost_map": cost_map,
        }

        # Changing brand → reload pending lines (keep money fields).
        if load_only:
            return self._render(
                "queen_style.qs_kiosk_vendor_new",
                **self._kiosk_vendor_new_context(vendor_id=vendor_id, **ctx),
            )

        try:
            vendor = request.env["qs.vendor"].browse(int(vendor_id or 0)).exists()
            if not vendor:
                raise UserError(_("Select a brand / vendor."))
            included = {int(x) for x in form.getlist("include") if str(x).isdigit()}
            if not included:
                raise UserError(_("Select at least one order line and enter Cost (VND)."))

            lines = request.env["qs.preorder.line"].browse(list(included)).exists()
            if not lines:
                raise UserError(_("No valid order lines selected."))
            if any(l.brand_id.id != vendor.id for l in lines):
                raise UserError(_("All lines must match the selected brand."))

            line_cmds = []
            for line in lines:
                raw = cost_map.get(line.id, "0")
                cost = float(raw or 0)
                if cost <= 0:
                    raise UserError(
                        _("Enter Cost (VND) for %s · %s.")
                        % (line.order_id.name, line.size)
                    )
                line_cmds.append(
                    (0, 0, {"order_line_id": line.id, "cost_vnd": cost})
                )

            vnd = request.env.ref("base.VND", raise_if_not_found=False)
            dtype = ctx["discount_type"]
            vals = {
                "vendor_id": vendor.id,
                "date": self._parse_kiosk_order_date(pay_date),
                "currency_id": vnd.id if vnd else False,
                "exchange_rate": max(float(ctx["exchange_rate"] or 0), 1.0),
                "discount_type": dtype,
                "discount_percent": float(ctx["discount_percent"] or 0)
                if dtype == "percent"
                else 0.0,
                "amount_discount": float(ctx["amount_discount"] or 0)
                if dtype == "amount"
                else 0.0,
                "amount_shipping": max(float(ctx["amount_shipping"] or 0), 0.0),
                "amount_fee": max(float(ctx["amount_fee"] or 0), 0.0),
                "note": ctx["note"] or False,
                "line_ids": line_cmds,
            }
            pay = request.env["qs.vendor.payment"].create(vals)
            if confirm:
                pay.action_confirm()
                notice = _("Payment confirmed — %s.") % pay.name
            else:
                notice = _("Draft payment saved — %s.") % pay.name
            return request.redirect(
                "/qs/kiosk/vendor/payment/%s?notice=%s" % (pay.id, quote(notice))
            )
        except (UserError, AccessError, ValueError) as exc:
            return self._render(
                "queen_style.qs_kiosk_vendor_new",
                **self._kiosk_vendor_new_context(
                    vendor_id=vendor_id, error=str(exc), **ctx
                ),
            )

    @http.route(
        ["/qs/kiosk/vendor", "/qs/kiosk/vendor/<string:filter_key>"],
        type="http",
        auth="user",
        website=False,
        sitemap=False,
    )
    def kiosk_vendor(
        self, filter_key="all", period=None, day=None, date_from=None, date_to=None, **kwargs
    ):
        date_keys = {k for k, _ in self.ORDER_DATE_PERIODS} | {"days_2", "days_3"}
        status_keys = {k for k, _ in self.VENDOR_STATUS_FILTERS}
        period_raw, range_from, range_to = self._resolve_period_args(
            period=period, day=day, date_from=date_from, date_to=date_to, **kwargs
        )

        if filter_key in date_keys:
            status_key = "all"
            date_period = period_raw or filter_key
        elif filter_key in status_keys:
            status_key = filter_key
            date_period = period_raw or ("today" if filter_key == "all" else "all")
        else:
            status_key = "all"
            date_period = period_raw or "today"

        if date_period not in date_keys:
            date_period = "today"

        period_kwargs = {}
        if date_period == "custom":
            period_kwargs = {"date_from": range_from, "date_to": range_to}

        domain = list(self._vendor_status_domain(status_key))
        if date_period != "all":
            domain = (
                self._period_domain_for(
                    "date", date_period, kind="datetime", **period_kwargs
                )
                + domain
            )

        payments = request.env["qs.vendor.payment"].search(
            domain, order="date desc, id desc", limit=120
        )
        period_label = self._period_label(date_period, **period_kwargs)
        status_label = dict(self.VENDOR_STATUS_FILTERS).get(status_key, "All")
        if status_key != "all" and date_period != "all":
            page_title = "%s · %s" % (status_label, period_label)
        elif status_key != "all":
            page_title = status_label
        else:
            page_title = period_label

        period_counts = self._period_counts("qs.vendor.payment", "date", kind="datetime")
        date_chips = self._date_chip_list(
            "/qs/kiosk/vendor",
            date_period,
            status_key=status_key,
            range_from=range_from,
            range_to=range_to,
            period_counts=period_counts,
        )
        counts = self._counts()
        status_filters = []
        for k, lab in self.VENDOR_STATUS_FILTERS:
            if k == "all":
                href = (
                    "/qs/kiosk/vendor/%s" % date_period
                    if date_period != "all"
                    else "/qs/kiosk/vendor/all"
                )
                if date_period == "custom":
                    href = "/qs/kiosk/vendor/custom?period=custom&date_from=%s&date_to=%s" % (
                        range_from,
                        range_to,
                    )
            else:
                href = "/qs/kiosk/vendor/%s" % k
                if date_period and date_period != "all":
                    href += "?period=%s" % date_period
                    if date_period == "custom":
                        href += "&date_from=%s&date_to=%s" % (range_from, range_to)
            status_filters.append(
                {
                    "key": k,
                    "label": lab,
                    "count": counts.get("vendor_%s" % k, 0),
                    "href": href,
                }
            )

        return self._render(
            "queen_style.qs_kiosk_vendor",
            payments=payments,
            filter_key=status_key,
            status_key=status_key,
            active_status=status_key,
            date_period=date_period,
            date_from=range_from,
            date_to=range_to,
            date_chips=date_chips,
            vendor_status_filters=status_filters,
            page_title=page_title,
            counts=counts,
        )

    # ------------------------------------------------------------------
    # Expenses
    # ------------------------------------------------------------------
    def _kiosk_expense_linkable_lines(self, keep_line_ids=None):
        """Dresses that can be linked to an expense (per dress, not whole order).

        Include:
        - every dress on a confirmed Vendor Payment (even if the order is still
          Ordered because another brand on the same order is unpaid)
        - plus any dress on Vendor Ordered / later workflow states
        - plus lines already linked on the expense being edited
        """
        Line = request.env["qs.preorder.line"]
        paid_ids = (
            request.env["qs.vendor.payment.line"]
            .search([("payment_id.state", "=", "confirmed")])
            .mapped("order_line_id")
            .ids
        )
        by_state = Line.search(
            [
                (
                    "order_id.state",
                    "in",
                    (
                        "vendor_ordered",
                        "shipping",
                        "arrived",
                        "ready",
                        "delivering",
                        "delivered",
                        "done",
                    ),
                ),
            ],
            order="order_id desc, id",
            limit=200,
        )
        keep = [i for i in (keep_line_ids or []) if i]
        ids = list(dict.fromkeys(list(paid_ids) + by_state.ids + keep))
        if not ids:
            return Line.browse()
        return Line.browse(ids).sorted(
            key=lambda l: (l.order_id.name or "", l.id), reverse=True
        )[:80]

    def _kiosk_expense_form_currencies(self):
        usd = request.env.ref("base.USD", raise_if_not_found=False)
        vnd = request.env.ref("base.VND", raise_if_not_found=False)
        khr = request.env.ref("base.KHR", raise_if_not_found=False)
        return [c for c in (usd, vnd, khr) if c]

    @http.route(
        ["/qs/kiosk/expense/new"],
        type="http",
        auth="user",
        website=False,
        sitemap=False,
        methods=["GET", "POST"],
        csrf=True,
    )
    def kiosk_expense_new(
        self,
        name=None,
        date=None,
        category_id=None,
        amount=None,
        currency_code=None,
        exchange_rate=None,
        note=None,
        **kwargs
    ):
        Category = request.env["qs.expense.category"]
        categories = Category.search([], order="name")
        dress_lines = self._kiosk_expense_linkable_lines()
        currencies = self._kiosk_expense_form_currencies()
        usd = next((c for c in currencies if c.name == "USD"), False)
        shipping_cat = request.env.ref(
            "queen_style.expense_cat_shipping", raise_if_not_found=False
        )
        default_rate = self._kiosk_vnd_rate()
        form = {
            "name": (name or "").strip(),
            "date_value": (date or "").strip()
            or fields.Date.context_today(request.env.user).isoformat(),
            "category_id": int(category_id)
            if category_id and str(category_id).isdigit()
            else False,
            "amount": amount or "",
            "currency_code": (currency_code or "USD").upper(),
            "exchange_rate": exchange_rate or ("%.0f" % default_rate),
            "note": (note or "").strip(),
            "selected_lines": set(),
            "shipping_cat_id": shipping_cat.id if shipping_cat else 0,
        }
        if request.httprequest.method == "POST":
            try:
                form["selected_lines"] = {
                    int(x)
                    for x in request.httprequest.form.getlist("order_line_id")
                    if str(x).isdigit()
                }
                if not form["name"]:
                    raise UserError(_("Expense name is required."))
                cat = Category.browse(form["category_id"]).exists()
                if not cat:
                    raise UserError(_("Select a category."))
                amt = float(form["amount"] or 0)
                if amt <= 0:
                    raise UserError(_("Enter an amount greater than zero."))
                code = form["currency_code"]
                currency = next((c for c in currencies if c.name == code), usd)
                is_shipping = bool(
                    shipping_cat and cat.id == shipping_cat.id
                )
                rate = (
                    1.0
                    if (currency and currency.name == "USD") or is_shipping
                    else max(float(form["exchange_rate"] or 0), 1.0)
                )
                line_ids = list(form["selected_lines"])
                vals = {
                    "name": form["name"],
                    "date": form["date_value"],
                    "category_id": cat.id,
                    "currency_id": currency.id if currency else False,
                    "exchange_rate": rate,
                    "amount": amt,
                    "note": form["note"] or False,
                }
                if line_ids:
                    vals["order_line_ids"] = [(6, 0, line_ids)]
                exp = request.env["qs.expense"].create(vals)
                return request.redirect(
                    "/qs/kiosk/expense/%s?notice=%s"
                    % (exp.id, quote(_("Expense saved — %s.") % exp.name))
                )
            except (UserError, AccessError, ValueError) as exc:
                return self._render(
                    "queen_style.qs_kiosk_expense_new",
                    categories=categories,
                    dress_lines=dress_lines,
                    currencies=currencies,
                    page_title="New expense",
                    error=str(exc),
                    **form,
                )
        return self._render(
            "queen_style.qs_kiosk_expense_new",
            categories=categories,
            dress_lines=dress_lines,
            currencies=currencies,
            page_title="New expense",
            **form,
        )

    @http.route(
        ["/qs/kiosk/expense/<int:expense_id>"],
        type="http",
        auth="user",
        website=False,
        sitemap=False,
    )
    def kiosk_expense(self, expense_id, notice=None, error=None, **kwargs):
        exp = request.env["qs.expense"].browse(expense_id).exists()
        if not exp:
            return request.redirect("/qs/kiosk/expenses/today")
        edit_mode = bool(error) or str(kwargs.get("edit") or "") in (
            "1",
            "true",
            "yes",
        )
        categories = request.env["qs.expense.category"].search([], order="name")
        currencies = self._kiosk_expense_form_currencies()
        dress_lines = self._kiosk_expense_linkable_lines(
            keep_line_ids=exp.order_line_ids.ids
        )
        shipping_cat = request.env.ref(
            "queen_style.expense_cat_shipping", raise_if_not_found=False
        )
        return self._render(
            "queen_style.qs_kiosk_expense",
            exp=exp,
            page_title=exp.name,
            notice=notice,
            error=error,
            edit_mode=edit_mode,
            categories=categories,
            currencies=currencies,
            dress_lines=dress_lines,
            shipping_cat_id=shipping_cat.id if shipping_cat else 0,
            selected_lines=set(exp.order_line_ids.ids),
            form_name=exp.name or "",
            form_date=(exp.date.isoformat() if exp.date else ""),
            form_category_id=exp.category_id.id,
            form_amount="%.2f" % (exp.amount or 0),
            form_currency=(exp.currency_id.name if exp.currency_id else "USD"),
            form_rate="%.0f" % (exp.exchange_rate or self._kiosk_vnd_rate()),
            form_note=exp.note or "",
        )

    @http.route(
        ["/qs/kiosk/expense/<int:expense_id>/edit"],
        type="http",
        auth="user",
        website=False,
        sitemap=False,
        methods=["POST"],
        csrf=True,
    )
    def kiosk_expense_edit(
        self,
        expense_id,
        name=None,
        date=None,
        category_id=None,
        amount=None,
        currency_code=None,
        exchange_rate=None,
        note=None,
        **kwargs
    ):
        """Edit expense — amount / dresses update order P&amp;L and Arrived status."""
        exp = request.env["qs.expense"].browse(expense_id).exists()
        if not exp:
            return request.redirect("/qs/kiosk/expenses/today")
        try:
            Category = request.env["qs.expense.category"]
            currencies = self._kiosk_expense_form_currencies()
            usd = next((c for c in currencies if c.name == "USD"), False)
            cat = Category.browse(
                int(category_id) if category_id and str(category_id).isdigit() else 0
            ).exists()
            if not (name or "").strip():
                raise UserError(_("Expense name is required."))
            if not cat:
                raise UserError(_("Select a category."))
            amt = float(amount or 0)
            if amt <= 0:
                raise UserError(_("Enter an amount greater than zero."))
            code = (currency_code or "USD").upper()
            currency = next((c for c in currencies if c.name == code), usd)
            shipping_cat = request.env.ref(
                "queen_style.expense_cat_shipping", raise_if_not_found=False
            )
            is_shipping = bool(shipping_cat and cat.id == shipping_cat.id)
            rate = (
                1.0
                if (currency and currency.name == "USD") or is_shipping
                else max(float(exchange_rate or 0), 1.0)
            )
            line_ids = [
                int(x)
                for x in request.httprequest.form.getlist("order_line_id")
                if str(x).isdigit()
            ]
            vals = {
                "name": (name or "").strip(),
                "date": (date or "").strip()
                or fields.Date.context_today(request.env.user),
                "category_id": cat.id,
                "currency_id": currency.id if currency else False,
                "exchange_rate": rate,
                "amount": amt,
                "note": (note or "").strip() or False,
                "order_line_ids": [(6, 0, line_ids)],
            }
            exp.write(vals)
            return request.redirect(
                "/qs/kiosk/expense/%s?notice=%s"
                % (expense_id, quote(_("Expense saved — orders updated.")))
            )
        except (UserError, AccessError, ValueError) as exc:
            return self.kiosk_expense(expense_id, error=str(exc), edit="1")

    @http.route(
        ["/qs/kiosk/expenses", "/qs/kiosk/expenses/<string:filter_key>"],
        type="http",
        auth="user",
        website=False,
        sitemap=False,
    )
    def kiosk_expenses(
        self, filter_key="all", period=None, day=None, date_from=None, date_to=None, **kwargs
    ):
        date_keys = {k for k, _ in self.ORDER_DATE_PERIODS} | {"days_2", "days_3"}
        type_keys = {k for k, _ in self.EXPENSE_TYPE_FILTERS}
        period_raw, range_from, range_to = self._resolve_period_args(
            period=period, day=day, date_from=date_from, date_to=date_to, **kwargs
        )

        if filter_key in date_keys:
            type_key = "all"
            date_period = period_raw or filter_key
        elif filter_key in type_keys:
            type_key = filter_key
            date_period = period_raw or ("today" if filter_key == "all" else "all")
        else:
            type_key = "all"
            date_period = period_raw or "today"

        if date_period not in date_keys:
            date_period = "today"

        period_kwargs = {}
        if date_period == "custom":
            period_kwargs = {"date_from": range_from, "date_to": range_to}

        domain = list(self._expense_type_domain(type_key))
        if date_period != "all":
            domain = (
                self._period_domain_for(
                    "date", date_period, kind="date", **period_kwargs
                )
                + domain
            )

        expenses = request.env["qs.expense"].search(
            domain, order="date desc, id desc", limit=120
        )
        period_label = self._period_label(date_period, **period_kwargs)
        type_label = dict(self.EXPENSE_TYPE_FILTERS).get(type_key, "All")
        if type_key != "all" and date_period != "all":
            page_title = "%s · %s" % (type_label, period_label)
        elif type_key != "all":
            page_title = type_label
        else:
            page_title = period_label

        period_counts = self._period_counts("qs.expense", "date", kind="date")
        date_chips = self._date_chip_list(
            "/qs/kiosk/expenses",
            date_period,
            status_key=type_key,
            range_from=range_from,
            range_to=range_to,
            period_counts=period_counts,
        )
        counts = self._counts()
        type_filters = []
        for k, lab in self.EXPENSE_TYPE_FILTERS:
            if k == "all":
                href = (
                    "/qs/kiosk/expenses/%s" % date_period
                    if date_period != "all"
                    else "/qs/kiosk/expenses/all"
                )
                if date_period == "custom":
                    href = (
                        "/qs/kiosk/expenses/custom?period=custom&date_from=%s&date_to=%s"
                        % (range_from, range_to)
                    )
            else:
                href = "/qs/kiosk/expenses/%s" % k
                if date_period and date_period != "all":
                    href += "?period=%s" % date_period
                    if date_period == "custom":
                        href += "&date_from=%s&date_to=%s" % (range_from, range_to)
            count_key = "expense_%s" % k if k != "all" else "expense_all"
            type_filters.append(
                {
                    "key": k,
                    "label": lab,
                    "count": counts.get(count_key, 0),
                    "href": href,
                }
            )

        return self._render(
            "queen_style.qs_kiosk_expenses",
            expenses=expenses,
            filter_key=type_key,
            type_key=type_key,
            active_type=type_key,
            date_period=date_period,
            date_from=range_from,
            date_to=range_to,
            date_chips=date_chips,
            expense_type_filters=type_filters,
            page_title=page_title,
            counts=counts,
        )

    # ------------------------------------------------------------------
    # Search
    # ------------------------------------------------------------------
    @http.route(["/qs/kiosk/search"], type="http", auth="user", website=False, sitemap=False)
    def kiosk_search(
        self, q=None, period=None, day=None, date_from=None, date_to=None, **kwargs
    ):
        query = (q or "").strip()
        period_raw, range_from, range_to = self._resolve_period_args(
            period=period, day=day, date_from=date_from, date_to=date_to, **kwargs
        )
        date_keys = {k for k, _ in self.ORDER_DATE_PERIODS}
        date_period = period_raw or ("all" if query else "week")
        if date_period not in date_keys:
            date_period = "week"

        period_kwargs = {}
        if date_period == "custom":
            period_kwargs = {"date_from": range_from, "date_to": range_to}

        domain = []
        if query:
            domain = [
                "|",
                "|",
                ("name", "ilike", query),
                ("phone", "ilike", query),
                ("partner_id.name", "ilike", query),
            ]
        if date_period != "all":
            domain = domain + self._period_domain(date_period, **period_kwargs)

        orders = request.env["qs.preorder"]
        if query or date_period != "all":
            orders = request.env["qs.preorder"].search(
                domain, order="order_date desc", limit=60
            )

        period_label = self._period_label(date_period, **period_kwargs)
        page_title = period_label if not query else _("“%s” · %s") % (query, period_label)

        period_counts = self._period_counts("qs.preorder", "order_date_only", kind="date")
        q_extra = ("q=%s" % quote(query)) if query else ""
        date_chips = self._date_chip_list(
            "/qs/kiosk/search",
            date_period,
            status_key=None,
            range_from=range_from,
            range_to=range_to,
            period_counts=period_counts,
            query_extra=q_extra,
        )
        # Search date chips should stay on /qs/kiosk/search?period=…
        fixed_chips = []
        for chip in date_chips:
            href = "/qs/kiosk/search?period=%s" % chip["key"]
            if chip["key"] == "custom":
                href += "&date_from=%s&date_to=%s" % (range_from, range_to)
            if query:
                href += "&q=%s" % quote(query)
            fixed_chips.append({**chip, "href": href})

        return self._render(
            "queen_style.qs_kiosk_search",
            orders=orders,
            query=query,
            date_period=date_period,
            date_from=range_from,
            date_to=range_to,
            date_chips=fixed_chips,
            page_title=page_title,
        )

    # ------------------------------------------------------------------
    # Order detail + workflow actions
    # ------------------------------------------------------------------
    def _can_edit_kiosk_items(self, order):
        """Change dress only before vendor payment locks lines."""
        if order.state not in ("draft", "ordered"):
            return False
        return not any(order.line_ids.mapped("vendor_paid"))

    def _kiosk_status_flags(self, order):
        closed = order.state in ("cancelled", "refunded", "returned")
        can_edit_items = self._can_edit_kiosk_items(order)
        items_locked = ""
        if not can_edit_items:
            if order.state not in ("draft", "ordered"):
                items_locked = "Items locked after vendor order / later status."
            elif any(order.line_ids.mapped("vendor_paid")):
                items_locked = "Items locked — already on a vendor payment."
        return {
            "can_edit": order.state not in ("cancelled", "refunded"),
            "can_edit_items": can_edit_items,
            "items_locked": items_locked,
            "can_cancel": order.state
            not in ("cancelled", "refunded", "returned", "done", "delivered"),
            "can_refund": order.state
            not in ("draft", "cancelled", "refunded", "returned"),
            "can_return": order.state in ("delivering", "delivered", "done"),
            "can_return_case": order.state
            in (
                "arrived",
                "ready",
                "delivering",
                "delivered",
                "done",
            )
            and bool(order.line_ids),
            "can_resubmit": order.state in ("draft", "ordered") and not closed,
        }

    @http.route(
        ["/qs/kiosk/order/<int:order_id>"],
        type="http",
        auth="user",
        website=False,
        sitemap=False,
    )
    def kiosk_order(self, order_id, notice=None, error=None, **kwargs):
        order = request.env["qs.preorder"].browse(order_id).exists()
        if not order:
            return request.redirect("/qs/kiosk/orders/today")
        next_action = NEXT_ACTION.get(order.state)
        message_text = request.env["qs.message.template"].render_for_order(
            order, "order_confirmation"
        )
        vendors = request.env["qs.vendor"].search([("active", "=", True)], order="name")
        # Open edit panel when ?edit=1 or after a failed save.
        edit_mode = bool(error) or str(kwargs.get("edit") or "") in ("1", "true", "yes")
        show_print_bluetooth = (
            request.env["ir.config_parameter"]
            .sudo()
            .get_param("queen_style.printer_show_bluetooth", "False")
            in ("1", "True", "true")
        )
        return self._render(
            "queen_style.qs_kiosk_order",
            order=order,
            next_action=next_action,
            page_title=order.name,
            notice=notice,
            error=error,
            message_text=message_text,
            order_date_value=self._kiosk_dt_local_input(order.order_date),
            vendors=vendors,
            sizes=SIZE_OPTIONS,
            flags=self._kiosk_status_flags(order),
            edit_mode=edit_mode,
            show_print_bluetooth=show_print_bluetooth,
        )

    @http.route(
        ["/qs/kiosk/order/<int:order_id>/message"],
        type="http",
        auth="user",
        website=False,
        sitemap=False,
        methods=["GET"],
    )
    def kiosk_order_message(self, order_id, type="order_confirmation", **kwargs):
        """JSON body for the Copy Message panel (template switch)."""
        self._ensure_staff()
        order = request.env["qs.preorder"].browse(order_id).exists()
        if not order:
            return request.make_json_response({"text": ""}, status=404)
        allowed = {
            "order_confirmation",
            "arrival_notice",
            "delivery_notice",
            "thank_you",
        }
        template_type = type if type in allowed else "order_confirmation"
        text = request.env["qs.message.template"].render_for_order(order, template_type)
        return request.make_json_response({"text": text or ""})

    @http.route(
        ["/qs/kiosk/order/<int:order_id>/advance"],
        type="http",
        auth="user",
        website=False,
        sitemap=False,
        methods=["POST"],
        csrf=True,
    )
    def kiosk_order_advance(self, order_id, **kwargs):
        order = request.env["qs.preorder"].browse(order_id).exists()
        if not order:
            return request.redirect("/qs/kiosk")
        next_action = NEXT_ACTION.get(order.state)
        if not next_action:
            return request.redirect("/qs/kiosk/order/%s" % order_id)
        method_name, label = next_action
        try:
            getattr(order, method_name)()
            notice = _("%s — done.") % label
            return request.redirect(
                "/qs/kiosk/order/%s?notice=%s" % (order_id, quote(notice))
            )
        except (UserError, AccessError) as exc:
            return self.kiosk_order(order_id, error=str(exc))

    @http.route(
        ["/qs/kiosk/order/<int:order_id>/urgent"],
        type="http",
        auth="user",
        website=False,
        sitemap=False,
        methods=["POST"],
        csrf=True,
    )
    def kiosk_order_urgent(self, order_id, **kwargs):
        order = request.env["qs.preorder"].browse(order_id).exists()
        if order:
            order.write({"is_urgent": not order.is_urgent})
        return request.redirect("/qs/kiosk/order/%s" % order_id)

    # ------------------------------------------------------------------
    # New order (simplified)
    # ------------------------------------------------------------------
    @http.route(["/qs/kiosk/new"], type="http", auth="user", website=False, sitemap=False)
    def kiosk_new(self, error=None, **kwargs):
        vendors = request.env["qs.vendor"].search([("active", "=", True)], order="name")
        return self._render(
            "queen_style.qs_kiosk_new",
            vendors=vendors,
            sizes=SIZE_OPTIONS,
            page_title="New Order",
            error=error,
            order_date_default=self._kiosk_now_local_input(),
        )

    def _resolve_kiosk_brand(self, brand_raw, new_brand_raw, item_no):
        """Pick existing brand id, or create from typed name (__new__)."""
        Vendor = request.env["qs.vendor"]
        raw = (brand_raw or "").strip()
        new_name = (new_brand_raw or "").strip()
        if raw == "__new__" or (not raw and new_name):
            if not new_name:
                raise UserError(
                    _("Item %s: type a name for the new brand / vendor.") % item_no
                )
            existing = Vendor.search(
                [("name", "=ilike", new_name), ("active", "=", True)], limit=1
            )
            if existing:
                return existing
            return Vendor.create({"name": new_name})
        brand = Vendor.browse(int(raw or 0)).exists()
        if not brand:
            raise UserError(_("Please pick a brand / vendor for item %s.") % item_no)
        return brand

    def _parse_kiosk_lines(self):
        """Build order-line vals from the multi-item kiosk form.
        Fields are posted as parallel lists: brand_id[], new_brand[], size[], qty[], price[].
        """
        form = request.httprequest.form
        brand_ids = form.getlist("brand_id")
        new_brands = form.getlist("new_brand")
        sizes = form.getlist("size")
        qtys = form.getlist("qty")
        prices = form.getlist("price")
        if not brand_ids:
            raise UserError(_("Add at least one item."))
        size_keys = dict(SIZE_OPTIONS)
        line_cmds = []
        for i, brand_raw in enumerate(brand_ids):
            new_name = new_brands[i] if i < len(new_brands) else ""
            brand = self._resolve_kiosk_brand(brand_raw, new_name, i + 1)
            qty_i = int((qtys[i] if i < len(qtys) else "1") or 1)
            price_f = float((prices[i] if i < len(prices) else "0") or 0)
            if qty_i <= 0 or price_f <= 0:
                raise UserError(
                    _("Item %s: qty and manual price must be greater than zero.") % (i + 1)
                )
            size_val = sizes[i] if i < len(sizes) else "free"
            line_cmds.append(
                (
                    0,
                    0,
                    {
                        "brand_id": brand.id,
                        "size": size_val if size_val in size_keys else "free",
                        "qty": qty_i,
                        "manual_price": price_f,
                    },
                )
            )
        return line_cmds

    @http.route(
        ["/qs/kiosk/new/submit"],
        type="http",
        auth="user",
        website=False,
        sitemap=False,
        methods=["POST"],
        csrf=True,
    )
    def kiosk_new_submit(
        self,
        customer_name=None,
        phone=None,
        is_urgent=None,
        address=None,
        delivery_zone=None,
        order_source=None,
        order_date=None,
        delivery_type=None,
        delivery_fee=None,
        deposit_percent=None,
        deposit_amount=None,
        **kwargs
    ):
        try:
            customer_name = (customer_name or "").strip()
            phone = (phone or "").strip()
            if not customer_name or not phone:
                raise UserError(_("Customer name and phone are required."))
            line_cmds = self._parse_kiosk_lines()
            source = order_source if order_source in ("facebook", "telegram", "instagram", "other") else False
            zone = (
                delivery_zone
                if delivery_zone in ("pp", "province", "pending")
                else "pending"
            )
            dtype = delivery_type if delivery_type in ("free", "paid") else "free"
            fee = float(delivery_fee or 0) if dtype == "paid" else 0.0
            if dtype == "paid" and fee < 0:
                raise UserError(_("Delivery fee cannot be negative."))
            order_dt = self._parse_kiosk_order_date(order_date)
            Partner = request.env["res.partner"]
            partner = Partner.search([("phone", "=", phone)], limit=1)
            if not partner:
                partner = Partner.create({"name": customer_name, "phone": phone})
            else:
                if partner.name != customer_name:
                    partner.write({"name": customer_name})
            order = request.env["qs.preorder"].create(
                {
                    "partner_id": partner.id,
                    "phone": phone,
                    "address": address or False,
                    "delivery_zone": zone,
                    "order_source": source,
                    "order_date": order_dt,
                    "is_urgent": bool(is_urgent),
                    "delivery_type": dtype,
                    "delivery_fee": fee,
                    "deposit_percent": float(deposit_percent or 0) or 0.0,
                    "deposit_amount": float(deposit_amount or 0) or 0.0,
                    "line_ids": line_cmds,
                }
            )
            # Kiosk create = real order (not left as draft).
            order.action_order()
            return request.redirect(
                "/qs/kiosk/order/%s?notice=%s"
                % (order.id, quote(_("Order saved — deposit applied.")))
            )
        except (UserError, AccessError, ValueError) as exc:
            return self.kiosk_new(error=str(exc))

    def _apply_kiosk_item_edits(self, order):
        """Replace order lines from posted item fields (change dress)."""
        if not self._can_edit_kiosk_items(order):
            return
        line_cmds = self._parse_kiosk_lines()
        order.write({"line_ids": [(5, 0, 0)] + line_cmds})

    @http.route(
        ["/qs/kiosk/order/<int:order_id>/edit"],
        type="http",
        auth="user",
        website=False,
        sitemap=False,
        methods=["POST"],
        csrf=True,
    )
    def kiosk_order_edit(
        self,
        order_id,
        customer_name=None,
        phone=None,
        address=None,
        delivery_zone=None,
        deposit_percent=None,
        deposit_amount=None,
        order_source=None,
        order_date=None,
        delivery_type=None,
        delivery_fee=None,
        resubmit=None,
        **kwargs
    ):
        """Adjust customer / items / deposit; optional re-submit (confirm + Telegram)."""
        order = request.env["qs.preorder"].browse(order_id).exists()
        if not order:
            return request.redirect("/qs/kiosk")
        if order.state in ("cancelled", "refunded"):
            return self.kiosk_order(
                order_id, error=_("This order cannot be edited anymore.")
            )
        try:
            customer_name = (customer_name or "").strip()
            phone = (phone or "").strip()
            if not customer_name or not phone:
                raise UserError(_("Customer name and phone are required."))
            partner_vals = {}
            if order.partner_id.name != customer_name:
                partner_vals["name"] = customer_name
            if (order.partner_id.phone or "") != phone:
                partner_vals["phone"] = phone
            if partner_vals:
                order.partner_id.write(partner_vals)

            vals = {
                "phone": phone,
                "address": (address or "").strip() or False,
                "order_date": self._parse_kiosk_order_date(order_date),
            }
            if delivery_zone in ("pp", "province", "pending"):
                vals["delivery_zone"] = delivery_zone
            source = order_source if order_source in ("facebook", "telegram", "instagram", "other") else False
            vals["order_source"] = source
            dtype = delivery_type if delivery_type in ("free", "paid") else order.delivery_type
            vals["delivery_type"] = dtype
            vals["delivery_fee"] = float(delivery_fee or 0) if dtype == "paid" else 0.0

            # Deposit $ is source of truth on edit (JS keeps % in sync).
            amt = max(float(deposit_amount or 0), 0.0)
            vals["deposit_amount"] = amt

            self._apply_kiosk_item_edits(order)
            # Recompute total after line changes before deposit %
            order.invalidate_recordset()
            if order.total:
                vals["deposit_percent"] = round(amt / order.total * 100.0, 2)
            else:
                vals["deposit_percent"] = max(float(deposit_percent or 0), 0.0)

            order.write(vals)

            notice = _("Order updated.")
            if resubmit:
                if order.state == "draft":
                    order.action_order()
                    notice = _("Order saved and submitted.")
                elif order.state == "ordered":
                    request.env["queen_style.telegram_service"].send_new_order(
                        order, force=True
                    )
                    notice = _("Order updated and sent to Telegram again.")
            return request.redirect(
                "/qs/kiosk/order/%s?notice=%s" % (order_id, quote(notice))
            )
        except (UserError, AccessError, ValueError) as exc:
            return self.kiosk_order(order_id, error=str(exc))

    @http.route(
        ["/qs/kiosk/order/<int:order_id>/status"],
        type="http",
        auth="user",
        website=False,
        sitemap=False,
        methods=["POST"],
        csrf=True,
    )
    def kiosk_order_status(self, order_id, status_action=None, **kwargs):
        """Cancel from staff kiosk (refund/return use /return_case)."""
        order = request.env["qs.preorder"].browse(order_id).exists()
        if not order:
            return request.redirect("/qs/kiosk")
        action = (status_action or "").strip()
        try:
            if not request.env.user.has_group("queen_style.group_qs_manager"):
                raise UserError(
                    _("Only a Manager can cancel, refund, or return an order.")
                )
            order = order.with_context(qs_allow_backward=True)
            if action == "cancel":
                order.action_cancel()
                notice = _("Order cancelled.")
            elif action == "refund":
                raise UserError(
                    _("Use Return / Change size below — Refund with amount + stock.")
                )
            elif action == "return":
                raise UserError(
                    _("Use Return / Change size below — Keep credit or change size.")
                )
            else:
                raise UserError(_("Unknown action."))
            return request.redirect(
                "/qs/kiosk/order/%s?notice=%s" % (order_id, quote(notice))
            )
        except (UserError, AccessError) as exc:
            return self.kiosk_order(order_id, error=str(exc))

    @http.route(
        [
            "/qs/kiosk/returns",
            "/qs/kiosk/returns/",
            "/qs/kiosk/returns/<string:filter_key>",
        ],
        type="http",
        auth="user",
        website=False,
        sitemap=False,
    )
    def kiosk_returns(self, filter_key="today", notice=None, error=None, **kwargs):
        """Mobile list of return / refund / change-size cases."""
        if filter_key not in dict(self.RETURN_FILTERS):
            filter_key = "today"
        titles = dict(self.RETURN_FILTERS)
        cases = request.env["qs.return.case"].search(
            self._return_domain(filter_key),
            order="date desc, id desc",
            limit=120,
        )
        return self._render(
            "queen_style.qs_kiosk_returns",
            cases=cases,
            filter_key=filter_key,
            page_title=titles.get(filter_key, "Returns"),
            notice=notice or kwargs.get("notice"),
            error=error or kwargs.get("error"),
        )

    @http.route(
        ["/qs/kiosk/return/<int:case_id>"],
        type="http",
        auth="user",
        website=False,
        sitemap=False,
    )
    def kiosk_return_detail(self, case_id, notice=None, error=None, **kwargs):
        case = request.env["qs.return.case"].browse(case_id).exists()
        if not case:
            return request.redirect("/qs/kiosk/returns/today")
        return self._render(
            "queen_style.qs_kiosk_return_detail",
            case=case,
            page_title=case.name,
            notice=notice,
            error=error,
        )

    @http.route(
        ["/qs/kiosk/order/<int:order_id>/return_case"],
        type="http",
        auth="user",
        website=False,
        sitemap=False,
        methods=["POST"],
        csrf=True,
    )
    def kiosk_return_case(self, order_id, **kwargs):
        """Change size / refund / keep-credit return from staff kiosk."""
        order = request.env["qs.preorder"].browse(order_id).exists()
        if not order:
            return request.redirect("/qs/kiosk")
        try:
            if not request.env.user.has_group("queen_style.group_qs_manager"):
                raise UserError(
                    _("Only a Manager can process return / change size / refund.")
                )
            case_type = (kwargs.get("case_type") or "").strip()
            # Map mode-specific fields into one payload
            if case_type == "change_size":
                kwargs["refund_method"] = (
                    kwargs.get("pay_method_change") or kwargs.get("refund_method") or "Cash"
                )
            elif case_type == "refund":
                kwargs["refund_method"] = (
                    kwargs.get("pay_method_refund") or kwargs.get("refund_method") or "Cash"
                )
                kwargs["shipping_loss_amount"] = kwargs.get(
                    "shipping_loss_refund"
                ) or kwargs.get("shipping_loss_amount")
            elif case_type == "return_credit":
                kwargs["shipping_loss_amount"] = kwargs.get(
                    "shipping_loss_credit"
                ) or kwargs.get("shipping_loss_amount")
                kwargs["credit_amount"] = kwargs.get("credit_amount")
                kwargs["credit_hold_days"] = kwargs.get("credit_hold_days") or "30"

            case = request.env["qs.return.case"].process_from_kiosk(order, kwargs)
            labels = {
                "change_size": _("Change size saved · sent back to Khai Nam path."),
                "refund": _("Refund recorded."),
                "return_credit": _("Returned · exchange credit held."),
            }
            if case.case_type == "return_credit" and case.credit_id:
                labels["return_credit"] = _(
                    "Credit %s · %.0f$ hold until %s"
                ) % (
                    case.credit_id.name,
                    case.credit_id.amount,
                    case.credit_id.expiry_date,
                )
            notice = labels.get(case.case_type, _("Return case %s saved.") % case.name)
            if case.case_type == "return_credit" and case.credit_id:
                return request.redirect(
                    "/qs/kiosk/credit/%s?notice=%s"
                    % (case.credit_id.id, quote(notice))
                )
            return request.redirect(
                "/qs/kiosk/order/%s?notice=%s" % (order_id, quote(notice))
            )
        except (UserError, AccessError, ValueError) as exc:
            return self.kiosk_order(order_id, error=str(exc))

    # ------------------------------------------------------------------
    # Exchange credits (hold money for another dress)
    # ------------------------------------------------------------------
    @http.route(
        [
            "/qs/kiosk/credits",
            "/qs/kiosk/credits/<string:filter_key>",
        ],
        type="http",
        auth="user",
        website=False,
        sitemap=False,
    )
    def kiosk_credits(self, filter_key="open", notice=None, error=None, **kwargs):
        if filter_key not in dict(self.CREDIT_FILTERS):
            filter_key = "open"
        titles = dict(self.CREDIT_FILTERS)
        credits = request.env["qs.customer.credit"].search(
            self._credit_domain(filter_key),
            order="expiry_date asc, id desc",
            limit=120,
        )
        return self._render(
            "queen_style.qs_kiosk_credits",
            credits=credits,
            filter_key=filter_key,
            page_title=titles.get(filter_key, "Credits"),
            notice=notice or kwargs.get("notice"),
            error=error or kwargs.get("error"),
        )

    @http.route(
        ["/qs/kiosk/credit/<int:credit_id>"],
        type="http",
        auth="user",
        website=False,
        sitemap=False,
    )
    def kiosk_credit_detail(self, credit_id, notice=None, error=None, **kwargs):
        credit = request.env["qs.customer.credit"].browse(credit_id).exists()
        if not credit:
            return request.redirect("/qs/kiosk/credits/open")
        open_orders = request.env["qs.preorder"].search(
            [
                ("partner_id", "=", credit.partner_id.id),
                ("state", "not in", ("cancelled", "returned", "refunded")),
                ("amount_due", ">", 0),
            ],
            order="id desc",
            limit=20,
        )
        return self._render(
            "queen_style.qs_kiosk_credit_detail",
            credit=credit,
            open_orders=open_orders,
            page_title=credit.name,
            notice=notice,
            error=error,
        )

    @http.route(
        ["/qs/kiosk/order/<int:order_id>/apply_credit"],
        type="http",
        auth="user",
        website=False,
        sitemap=False,
        methods=["POST"],
        csrf=True,
    )
    def kiosk_order_apply_credit(self, order_id, credit_id="", amount="", **kwargs):
        """Apply an exchange credit hold onto this order as balance payment."""
        order = request.env["qs.preorder"].browse(order_id).exists()
        if not order:
            return request.redirect("/qs/kiosk")
        try:
            try:
                cid = int(credit_id)
            except (TypeError, ValueError) as exc:
                raise UserError(_("Pick a credit to apply.")) from exc
            credit = request.env["qs.customer.credit"].browse(cid).exists()
            if not credit:
                raise UserError(_("Credit not found."))
            pay = credit.action_apply_to_order(order, amount=amount or None)
            notice = _(
                "Applied %s · %.2f$ from %s (left %.2f$)."
            ) % (
                pay.get_method_label(),
                pay.amount_usd or pay.amount,
                credit.name,
                credit.amount_left,
            )
            return request.redirect(
                "/qs/kiosk/order/%s?notice=%s" % (order_id, quote(notice))
            )
        except (UserError, AccessError, ValueError) as exc:
            return self.kiosk_order(order_id, error=str(exc))

    # ------------------------------------------------------------------
    # Thermal printer (WiFi IP:port / Bluetooth ESC/POS)
    # ------------------------------------------------------------------
    @http.route(
        ["/qs/kiosk/printer/config"],
        type="json",
        auth="user",
        methods=["POST"],
        csrf=False,
    )
    def kiosk_printer_config(self, **kwargs):
        self._ensure_staff()
        return request.env["qs.printer.config"].sudo().get_public_config()

    @http.route(
        ["/qs/kiosk/order/<int:order_id>/print/wifi"],
        type="json",
        auth="user",
        methods=["POST"],
        csrf=False,
    )
    def kiosk_print_wifi(self, order_id, **kwargs):
        self._ensure_staff()
        order = request.env["qs.preorder"].browse(order_id).exists()
        if not order:
            return {"ok": False, "error": _("Order not found.")}
        cfg = request.env["queen_style.escpos_service"]._cfg()
        if not cfg["enabled"]:
            return {
                "ok": False,
                "error": _("Printer disabled. Enable in Configuration → Receipt Printer."),
            }
        if cfg["mode"] == "bluetooth":
            return {"ok": False, "error": _("WiFi mode is not enabled in printer settings.")}
        ok, msg = request.env["queen_style.escpos_service"].print_order_wifi(order)
        return {"ok": ok, "message": msg if ok else None, "error": None if ok else msg}

    @http.route(
        ["/qs/kiosk/order/<int:order_id>/print/delivery"],
        type="json",
        auth="user",
        methods=["POST"],
        csrf=False,
    )
    def kiosk_print_delivery(self, order_id, **kwargs):
        """Print delivery note to thermal (no prices / no QR)."""
        self._ensure_staff()
        order = request.env["qs.preorder"].browse(order_id).exists()
        if not order:
            return {"ok": False, "error": _("Order not found.")}
        cfg = request.env["queen_style.escpos_service"]._cfg()
        if not cfg["enabled"]:
            return {
                "ok": False,
                "error": _("Printer disabled. Enable in Configuration → Receipt Printer."),
            }
        if cfg["mode"] == "bluetooth":
            return {"ok": False, "error": _("WiFi mode is not enabled in printer settings.")}
        ok, msg = request.env["queen_style.escpos_service"].print_delivery_note_wifi(
            order
        )
        return {"ok": ok, "message": msg if ok else None, "error": None if ok else msg}

    @http.route(
        ["/qs/kiosk/order/<int:order_id>/print/escpos"],
        type="json",
        auth="user",
        methods=["POST"],
        csrf=False,
    )
    def kiosk_print_escpos(self, order_id, **kwargs):
        """Return base64 ESC/POS bytes for Web Bluetooth write."""
        self._ensure_staff()
        order = request.env["qs.preorder"].browse(order_id).exists()
        if not order:
            return {"ok": False, "error": _("Order not found.")}
        cfg = request.env["queen_style.escpos_service"]._cfg()
        if not cfg["enabled"]:
            return {
                "ok": False,
                "error": _("Printer disabled. Enable in Configuration → Receipt Printer."),
            }
        if cfg["mode"] == "wifi":
            return {
                "ok": False,
                "error": _("Bluetooth mode is not enabled in printer settings."),
            }
        data = request.env["queen_style.escpos_service"].build_receipt_bytes(order)
        return {
            "ok": True,
            "data_base64": base64.b64encode(data).decode("ascii"),
            "bt_name_hint": request.env["ir.config_parameter"]
            .sudo()
            .get_param("queen_style.printer_bt_name_hint", default="")
            or "",
        }
