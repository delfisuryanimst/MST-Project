from odoo import fields, models


class ProductProduct(models.Model):
    _inherit = "product.product"

    reservation_count = fields.Float(
        string="Booked", compute="_compute_reservation_count", digits="Product Unit of Measure",
        help="Qty asked by bookings that are still open (Book Stock and Booking Form), also the part that "
             "waits for incoming goods. Like the Booked column of the live Stock report.")

    def _compute_reservation_count(self):
        location = self.env.ref("mst17_sales_booking.stock_location_booking", raise_if_not_found=False)
        totals = {}
        if location and self.ids:
            totals = {product.id: qty for product, qty in self.env["stock.move"].sudo()._read_group(
                [("product_id", "in", self.ids), ("location_dest_id", "=", location.id),
                 ("state", "not in", ("draft", "done", "cancel"))],
                ["product_id"], ["product_qty:sum"])}
        for product in self:
            product.reservation_count = totals.get(product.id, 0.0)
