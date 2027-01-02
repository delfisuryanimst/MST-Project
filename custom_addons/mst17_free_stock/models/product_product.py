from odoo import models


class ProductProduct(models.Model):
    _inherit = "product.product"

    def action_x_booking_forecast(self):
        """ The Booking Forecast list with only these products. """
        action = self.env["ir.actions.act_window"]._for_xml_id("mst17_product_stock.action_booking_forecast")
        return {**action, "domain": [("id", "in", self.ids)]}
