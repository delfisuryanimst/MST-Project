from odoo import api, fields, models


class SubcontractingLine(models.Model):
    _inherit = "subcontracting.line"

    # Not in a view, only in export templates. Unlike remaining_qty: 0 once the vendor status is Closed, never negative.
    x_remaining_qty = fields.Float(string="Remaining Qty", compute="_compute_x_remaining_qty")

    @api.depends("quantity", "quantity_produced", "vendor_state.name")
    def _compute_x_remaining_qty(self):
        for line in self:
            closed = (line.vendor_state.name or "").lower() == "closed"
            line.x_remaining_qty = 0.0 if closed else max(0.0, line.quantity - line.quantity_produced)
