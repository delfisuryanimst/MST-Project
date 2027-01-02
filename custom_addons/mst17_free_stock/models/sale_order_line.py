from collections import defaultdict

from odoo import api, fields, models

# Columns of the Booking Forecast list, in the same order and with the same titles.
BOOKING_FORECAST = [
    ("qty_available", "On Hand"),
    ("incoming_qty", "Incoming"),
    ("x_total_subcon_remaining", "Incoming-2 (subcon)"),
    ("outgoing_qty", "Outgoing"),
    ("x_qty_on_qc", "Stock on QC"),
    ("reservation_count", "Booked"),
    ("x_ready_to_sell", "Ready to Sell"),
    ("x_virtual_available_2", "Forecasted-2"),
]


class SaleOrderLine(models.Model):
    _inherit = "sale.order.line"

    booking_forecast = fields.Json("Booking Forecast", compute="_compute_booking_forecast")

    @api.depends("product_id", "product_uom", "state", "warehouse_id", "display_qty_widget")
    def _compute_booking_forecast(self):
        """ [{name, label, qty}] in the unit of the line. Free Stock is the one of the warehouse of the quotation,
        the other numbers are all warehouses together, like the Booking Forecast list. """
        self.booking_forecast = False
        quotation_lines = self.filtered(lambda l: l.state in ("draft", "sent") and l.display_qty_widget)
        for warehouse, lines in quotation_lines.grouped("warehouse_id").items():
            free_stock = self._get_free_stock(warehouse, lines.product_id) if warehouse else {}
            for line in lines:
                product = line.product_id
                numbers = [(name, label, product[name], "HALF-UP") for name, label in BOOKING_FORECAST]
                if warehouse:
                    numbers.append(("free_stock", "Free Stock", free_stock[product.id], "DOWN"))
                line.booking_forecast = [
                    {"name": name, "label": label,
                     "qty": product.uom_id._compute_quantity(qty, line.product_uom, rounding_method=rounding)}
                    for name, label, qty, rounding in numbers
                ]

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
