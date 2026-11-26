from odoo import api, fields, models


class QsCurrencyMixin(models.AbstractModel):
    """Shared currency/exchange-rate logic (Section 3.3).

    Any model that can record money in USD/KHR/VND should inherit this mixin
    and provide `currency_id`, `amount` (the base amount to convert) and
    `amount_usd` fields that reuse `_compute_amount_usd` /
    `_onchange_qs_currency_id`.
    """

    _name = "qs.currency.mixin"
    _description = "Queen Style Currency Mixin"

    currency_id = fields.Many2one(
        "res.currency", string="Currency", required=True,
        default=lambda self: self.env.ref("base.USD"),
    )
    exchange_rate = fields.Float(
        string="Exchange Rate", default=1.0, digits=(16, 0),
        help="Foreign currency units per 1 USD (whole numbers for VND/KHR). Fixed to 1 for USD.",
    )

    @api.onchange("currency_id")
    def _onchange_qs_currency_id(self):
        for rec in self:
            if rec.currency_id and rec.currency_id.name == "USD":
                rec.exchange_rate = 1.0
            elif rec.currency_id:
                rec.exchange_rate = self.env["qs.exchange.rate.default"].get_default_rate(
                    rec.currency_id.id
                )

    def _compute_amount_usd_value(self, amount):
        """Convert `amount` in `self.currency_id` to USD using the manual rate."""
        self.ensure_one()
        if not self.currency_id or self.currency_id.name == "USD":
            return round(amount, 2)
        rate = self.exchange_rate or 1.0
        return round(amount / rate, 2)

    def _store_exchange_rate_default(self):
        """Persist the rate used as the new default for this currency and
        return a warning string (or False). Call this from create()/write().
        """
        warnings = []
        for rec in self:
            if rec.currency_id and rec.currency_id.name != "USD" and rec.exchange_rate:
                warning = self.env["qs.exchange.rate.default"].set_default_rate(
                    rec.currency_id.id, rec.exchange_rate
                )
                if warning:
                    warnings.append(warning)
        return warnings
