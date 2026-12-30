from odoo import models


class StockMove(models.Model):
    _inherit = "stock.move"

    def _journey_missing_qty(self):
        """Quantity still to reserve, in the product unit."""
        self.ensure_one()
        if self.state == "assigned":
            return 0.0
        reserved = self.product_uom._compute_quantity(self.quantity, self.product_id.uom_id)
        return max(self.product_qty - reserved, 0.0)
