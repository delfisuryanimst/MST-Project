from odoo import fields, models


class ProductProduct(models.Model):
    _inherit = "product.product"

    blanket_po_qty = fields.Float(
        string="Blanket PO", compute="_compute_blanket_po_qty", digits="Product Unit of Measure",
        groups="purchase.group_purchase_user",
        help="Qty agreed with the vendor in a confirmed Purchase Blanket Order that has no confirmed purchase "
             "order yet, so no receipt (WH/IN) either. Once a PO from the blanket is confirmed, that qty moves to "
             "Incoming: Blanket PO -> Incoming -> On Hand.")

    def _compute_blanket_po_qty(self):
        totals = dict.fromkeys(self.ids, 0.0)
        if self.ids:
            lines = self.env["purchase.requisition.line"].sudo().search([
                ("product_id", "in", self.ids),
                ("requisition_id.state", "in", ("ongoing", "in_progress", "open"))])
            for line in lines:
                # qty_ordered only counts confirmed POs: an RFQ has no receipt yet, so it stays here.
                left = line.product_qty - line.qty_ordered
                if left > 0:
                    totals[line.product_id.id] += line.product_uom_id._compute_quantity(left, line.product_id.uom_id)
        for product in self:
            product.blanket_po_qty = totals.get(product.id, 0.0)
