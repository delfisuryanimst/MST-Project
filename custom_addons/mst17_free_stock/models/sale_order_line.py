from collections import defaultdict

from odoo import api, fields, models


class SaleOrderLine(models.Model):
    _inherit = "sale.order.line"

    free_stock_qty = fields.Float("Free Stock", compute="_compute_free_stock_qty", digits="Product Unit of Measure")

    @api.depends("product_id", "product_uom", "state", "warehouse_id", "display_qty_widget")
    def _compute_free_stock_qty(self):
        self.free_stock_qty = 0
        quotation_lines = self.filtered(lambda l: l.state in ("draft", "sent") and l.display_qty_widget and l.warehouse_id)
        for warehouse, lines in quotation_lines.grouped("warehouse_id").items():
            free_stock = self._get_free_stock(warehouse, lines.product_id)
            for line in lines:
                line.free_stock_qty = line.product_id.uom_id._compute_quantity(
                    free_stock[line.product_id.id], line.product_uom, rounding_method="DOWN")

    @api.model
    def _get_free_stock(self, warehouse, products):
        """ Free Stock of the Forecasted report, per product id.
        sudo: these are only totals, and a salesperson may not read every stock move behind them. """
        warehouse = warehouse.sudo()
        location_ids = self.env["stock.location"].sudo().search([("id", "child_of", warehouse.view_location_id.id)]).ids
        report_lines = self.env["stock.forecasted_product_product"].sudo()._get_report_lines(
            False, products.ids, location_ids, warehouse.lot_stock_id, read=False)
        free_stock, with_delivery = defaultdict(float), set()
        for line in report_lines:
            if line["move_out"]:
                with_delivery.add(line["product"]["id"])
            elif not line["move_in"] and not line["in_transit"]:
                free_stock[line["product"]["id"]] += line["quantity"]
        # The report leaves out the stock of products without open deliveries: all of it is free.
        others = products.filtered(lambda p: p.id not in with_delivery)
        for product in others.sudo().with_context(location=warehouse.lot_stock_id.id):
            free_stock[product.id] = max(product.qty_available, 0)
        return free_stock
