from odoo import api, fields, models


class QsExchangeRateDefault(models.Model):
    """Stores the last manually-typed exchange rate per currency so new money
    records can default to it (Section 3.2, 3.3 and Section 6.12).

    Rate format: "foreign currency units per 1 USD".
    """

    _name = "qs.exchange.rate.default"
    _description = "Queen Style Exchange Rate Default"
    _order = "date desc, id desc"

    currency_id = fields.Many2one("res.currency", required=True)
    rate = fields.Float(
        string="Rate (units per 1 USD)", required=True, digits=(16, 0)
    )
    date = fields.Datetime(default=fields.Datetime.now, required=True)

    _sql_constraints = [
        ("rate_positive", "CHECK(rate > 0)", "The exchange rate must be greater than zero."),
    ]

    @api.model
    def get_default_rate(self, currency_id):
        """Return the most recently saved rate for a currency, or 1 for USD."""
        currency = self.env["res.currency"].browse(currency_id)
        if currency and currency.name == "USD":
            return 1.0
        last = self.search([("currency_id", "=", currency_id)], limit=1)
        return last.rate if last else 1.0

    @api.model
    def set_default_rate(self, currency_id, rate):
        """Store the latest rate used for a currency, warning if it drifts >10%
        from the previous default (Section 9, rule 8). Returns a warning
        message (or False) for the caller to display.
        """
        currency = self.env["res.currency"].browse(currency_id)
        warning = False
        if currency and currency.name != "USD":
            previous = self.get_default_rate(currency_id)
            if previous and abs(rate - previous) / previous > 0.10:
                warning = (
                    "The exchange rate %.2f differs by more than 10%% from the "
                    "last used rate (%.2f) for %s."
                ) % (rate, previous, currency.name)
            self.create({"currency_id": currency_id, "rate": rate})
        return warning
