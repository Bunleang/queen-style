from odoo import api, fields, models


class QsCopyMessageWizard(models.TransientModel):
    """Popup with the generated confirmation text and a Copy button
    (Section 5.3)."""

    _name = "qs.copy.message.wizard"
    _description = "Queen Style Copy Message Wizard"

    order_id = fields.Many2one("qs.preorder", required=True)
    template_type = fields.Selection(
        [
            ("order_confirmation", "Order Confirmation"),
            ("arrival_notice", "Arrival Notice"),
            ("delivery_notice", "Delivery Notice"),
            ("thank_you", "Thank You"),
        ],
        default="order_confirmation",
        required=True,
    )
    message_text = fields.Text(compute="_compute_message_text", readonly=False)

    @api.depends("order_id", "template_type")
    def _compute_message_text(self):
        for wiz in self:
            if wiz.order_id:
                wiz.message_text = self.env["qs.message.template"].render_for_order(
                    wiz.order_id, wiz.template_type
                )
            else:
                wiz.message_text = ""

    def action_copy(self):
        """Clipboard copy itself is done client-side by
        static/src/js/copy_clipboard.js (navigator.clipboard), which
        intercepts the click on this button before this server action runs.
        This method just closes the wizard.
        """
        return {"type": "ir.actions.act_window_close"}
