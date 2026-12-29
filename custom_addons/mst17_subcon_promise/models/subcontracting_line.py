from odoo import api, fields, models


class SubcontractingLine(models.Model):
    _inherit = "subcontracting.line"

    # readonly=False: the UI field is readonly, so Odoo replaces a date typed on a new line by the arrival date.
    x_vendor_promise_date_subcon_2 = fields.Date(
        string="Vendor Promise Date", compute="_compute_x_vendor_promise_date", store=True, readonly=False)

    @api.depends("subcon_id.state", "expected_arrival_date")
    def _compute_x_vendor_promise_date(self):
        """Follows the arrival date while Draft, then keeps its value."""
        for line in self:
            if line.subcon_id.state == "draft":
                line.x_vendor_promise_date_subcon_2 = line.expected_arrival_date
            else:
                line.x_vendor_promise_date_subcon_2 = line.x_vendor_promise_date_subcon_2
