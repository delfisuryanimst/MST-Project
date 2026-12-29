from odoo import _, api, fields, models
from odoo.exceptions import UserError


class SaleBlanketOrder(models.Model):
    _inherit = "sale.blanket.order"
    _order = "id desc"  # newest first, like Purchase > Blanket Orders

    reservation_ids = fields.One2many("stock.reservation", "blanket_order_id", string="Stock Reservations")
    booking_count = fields.Integer(string="Number of Bookings", compute="_compute_booking_count")
    can_book_stock = fields.Boolean(compute="_compute_booking_count")

    @api.depends("state", "line_ids.remaining_uom_qty", "reservation_ids.booking_status")
    def _compute_booking_count(self):
        for order in self:
            order.booking_count = len(order.reservation_ids)
            order.can_book_stock = bool(order.id and order.state == "open" and order._lines_to_book())

    def _blanket_bookings(self):
        return self.reservation_ids.filtered(lambda r: not r.parent_id)

    def _lines_to_book(self):
        # A blanket booking that gave everything to orders (Done) still covers its line.
        booked = self._blanket_bookings().filtered(lambda r: r.booking_status != "released").blanket_line_id
        return self.line_ids.filtered(
            lambda l: not l.display_type and l.product_id.type == "product" and l.remaining_uom_qty > 0) - booked

    def action_book_stock(self):
        """Hold the qty not ordered yet; quotations made from the blanket take their part from it."""
        self.ensure_one()
        if self.state != "open":
            raise UserError(_("Only an open blanket order can book stock."))
        lines = self._lines_to_book()
        if not lines:
            raise UserError(_("All stockable products of this blanket order are already booked."))
        # Sales may not create reservations themselves: the right to edit the blanket order is enough.
        self.check_access_rights("write")
        self.check_access_rule("write")
        return self.env["stock.reservation"].sudo().create([{
            "blanket_line_id": line.id,
            "product_id": line.product_id.id,
            "product_uom_qty": line.remaining_uom_qty,
            "product_uom": line.product_uom.id,
            "date_validity": self.validity_date,
        } for line in lines])._hold_stock()

    def action_view_bookings(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Stock Reservations"),
            "res_model": "stock.reservation",
            "view_mode": "tree,form",
            "domain": [("blanket_order_id", "=", self.id)],
            "context": {"create": False},
        }

    def _release_bookings(self):
        self.sudo()._blanket_bookings().filtered(lambda r: r.booking_status == "booked")._release_all()

    def action_cancel(self):
        res = super().action_cancel()
        self._release_bookings()
        return res

    def expire_orders(self):
        super().expire_orders()
        self.search([("state", "=", "expired"), ("reservation_ids.booking_status", "=", "booked")])._release_bookings()
