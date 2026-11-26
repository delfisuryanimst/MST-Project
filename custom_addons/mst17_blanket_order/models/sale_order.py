from odoo import api, models
from odoo.tools import float_compare, float_is_zero


class SaleOrder(models.Model):
    _inherit = "sale.order"

    def _book_qty(self, line):
        """Book Stock on the order only books what the blanket booking does not cover."""
        booked = sum(r.product_uom._compute_quantity(r.remaining_qty, line.product_uom)
                     for r in line._booked_reservations())
        return line.product_uom_qty - booked

    def _lines_to_book(self):
        lines = super()._lines_to_book()
        # A line covered only partly by its blanket booking can book the rest once.
        partly = self.order_line.filtered(
            lambda l: l._booked_reservations().parent_id
            and not l._booked_reservations().filtered(lambda r: not r.parent_id)
            and float_compare(self._book_qty(l), 0, precision_rounding=l.product_uom.rounding) > 0)
        return lines | partly


class SaleOrderLine(models.Model):
    _inherit = "sale.order.line"

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        lines.filtered("blanket_order_line")._sync_blanket_booking()
        return lines

    def write(self, vals):
        res = super().write(vals)
        if "blanket_order_line" in vals:
            self._sync_blanket_booking()  # also releases the order booking when the blanket link is removed
        elif {"product_uom_qty", "product_uom", "product_id"} & set(vals):
            self.filtered("blanket_order_line")._sync_blanket_booking()
        return res

    def _booked_reservations(self):
        return self.env["stock.reservation"].sudo().search(
            [("sale_order_line_id", "in", self.ids), ("booking_status", "=", "booked")])

    def _sync_blanket_booking(self):
        """A quotation line from a booked blanket line takes its qty from the blanket booking (order booking
        = child). Qty changes move qty between them, so the same stock is never held twice."""
        Reservation = self.env["stock.reservation"].sudo()
        for line in self.filtered(lambda l: l.order_id.state in ("draft", "sent") and not l.display_type):
            child = line._booked_reservations().filtered("parent_id")
            parent = child.parent_id
            if child and (parent.blanket_line_id != line.blanket_order_line or child.product_id != line.product_id):
                child._release_all()
                child, parent = Reservation, Reservation
            if not parent and line.blanket_order_line:
                parent = Reservation.search([
                    ("blanket_line_id", "=", line.blanket_order_line.id), ("parent_id", "=", False),
                    ("booking_status", "=", "booked")], limit=1)
            if not parent or line.product_id != parent.product_id:
                continue
            # Qty already held by the quotation's own Book Stock is not taken from the blanket again.
            own = sum(r.product_uom._compute_quantity(r.remaining_qty, parent.product_uom)
                      for r in line._booked_reservations().filtered(lambda r: not r.parent_id))
            want = max(0.0, line.product_uom._compute_quantity(line.product_uom_qty, parent.product_uom) - own)
            have = child.remaining_qty
            free = parent.remaining_qty if parent.booking_status == "booked" else 0.0
            diff = min(want, have + free) - have
            rounding = parent.product_uom.rounding
            if float_is_zero(diff, precision_rounding=rounding):
                continue
            if diff < 0:
                if float_is_zero(have + diff, precision_rounding=rounding):
                    child._release_all()
                    continue
                child.product_uom_qty += diff
                child._resize_hold()
                child._give_back(-diff)
                continue
            # Free the parent's hold first, so the order booking gets the stock before the parent takes it back.
            if parent.move_id.state not in ("done", "cancel"):
                parent.move_id._do_unreserve()
            parent._give(diff)
            if child:
                child.product_uom_qty += diff
                child._resize_hold()
            else:
                Reservation.create({
                    "sale_order_line_id": line.id,
                    "blanket_line_id": parent.blanket_line_id.id,
                    "parent_id": parent.id,
                    "product_id": parent.product_id.id,
                    "product_uom_qty": diff,
                    "product_uom": parent.product_uom.id,
                    "location_id": parent.location_id.id,
                    "date_validity": parent.date_validity,
                })._hold_stock()
            parent._rehold()
