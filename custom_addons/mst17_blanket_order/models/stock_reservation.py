from odoo import _, api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools import float_is_zero


class StockReservation(models.Model):
    """A Book Stock on a blanket order line (parent) gives its qty to the quotations made from it (children)."""
    _inherit = "stock.reservation"

    sale_order_line_id = fields.Many2one(required=False)
    blanket_line_id = fields.Many2one("sale.blanket.order.line", string="Blanket Order Line", readonly=True,
                                      index=True, ondelete="cascade")
    blanket_order_id = fields.Many2one(related="blanket_line_id.order_id", string="Blanket Order",
                                       store=True, index=True)
    parent_id = fields.Many2one("stock.reservation", string="Blanket Booking", readonly=True,
                                index=True, ondelete="restrict")
    child_ids = fields.One2many("stock.reservation", "parent_id", string="Order Bookings")
    allocated_qty = fields.Float(string="Given to Orders", readonly=True, copy=False,
                                 digits="Product Unit of Measure")
    initial_qty = fields.Float(string="Initial Qty", readonly=True, copy=False, digits="Product Unit of Measure",
                               help="Qty first booked; Booked Qty goes down when it is given to orders.")
    partner_id = fields.Many2one("res.partner", related=False, compute="_compute_owner", store=True)
    user_id = fields.Many2one("res.users", related=False, compute="_compute_owner", store=True)
    company_id = fields.Many2one("res.company", related=False, compute="_compute_owner", store=True)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            vals.setdefault("initial_qty", vals.get("product_uom_qty", 0.0))
        return super().create(vals_list)

    @api.constrains("sale_order_line_id", "blanket_line_id")
    def _check_document(self):
        if any(not rec.sale_order_line_id and not rec.blanket_line_id for rec in self):
            raise ValidationError(_("A booking needs a quotation line or a blanket order line."))

    @api.depends("sale_order_id.partner_id", "sale_order_id.user_id", "sale_order_id.company_id",
                 "blanket_order_id.partner_id", "blanket_order_id.user_id", "blanket_order_id.company_id")
    def _compute_owner(self):
        for rec in self:
            doc = rec.sale_order_id or rec.blanket_order_id
            rec.partner_id, rec.user_id, rec.company_id = doc.partner_id, doc.user_id, doc.company_id

    @api.depends("blanket_order_id.name")
    def _compute_description(self):
        super()._compute_description()
        for rec in self.filtered(lambda r: not r.description):
            rec.description = rec.blanket_order_id.name

    @api.depends("blanket_line_id")
    def _compute_location_id(self):
        super()._compute_location_id()
        for rec in self.filtered(lambda r: not r.sale_order_line_id and r.blanket_line_id):
            company = rec.blanket_line_id.order_id.company_id or self.env.company
            rec.location_id = self.env["stock.warehouse"].search(
                [("company_id", "=", company.id)], limit=1).lot_stock_id

    def _rehold(self):
        """Like _resize_hold, but a hold cancelled at zero is made again when qty comes back."""
        for rec in self:
            zero = float_is_zero(rec.remaining_qty, precision_rounding=rec.product_uom.rounding)
            if rec.move_id.state in ("done", "cancel") and not zero:
                rec._hold_stock()
            else:
                rec._resize_hold()

    def _release(self, qty):
        super()._release(qty)
        self._give_back(qty)

    def _release_all(self):
        back = [(rec, rec.remaining_qty) for rec in self]
        super()._release_all()
        for rec, qty in back:
            rec._give_back(qty)
        # A blanket booking (partly) used by orders ends as Done.
        self.filtered(lambda r: r.blanket_line_id and not r.parent_id and r.allocated_qty).booking_status = "done"

    def _give(self, qty):
        """Blanket booking hands qty to an order booking: its own qty goes down, Done when all is given.
        The caller resizes the hold after the order booking has taken the stock."""
        self.ensure_one()
        self.write({"product_uom_qty": self.product_uom_qty - qty, "allocated_qty": self.allocated_qty + qty})
        if float_is_zero(self.remaining_qty, precision_rounding=self.product_uom.rounding):
            self.booking_status = "done"

    def _can_take_back(self):
        self.ensure_one()
        if self.booking_status == "booked":
            return True
        # Done only because everything went to orders, and the blanket is still running.
        return (self.booking_status == "done" and self.blanket_order_id.state in ("open", "done")
                and self.date_validity >= fields.Date.context_today(self))

    def _take_back(self, qty):
        self.ensure_one()
        self.write({"product_uom_qty": self.product_uom_qty + qty, "allocated_qty": self.allocated_qty - qty,
                    "booking_status": "booked"})
        self._rehold()

    def _give_back(self, qty):
        """Qty freed on an order booking goes back to its blanket booking while the blanket still runs."""
        parent = self.parent_id.sudo()
        if not parent or float_is_zero(qty, precision_rounding=self.product_uom.rounding):
            return
        if not parent._can_take_back():
            return
        parent._take_back(self.product_uom._compute_quantity(qty, parent.product_uom))
