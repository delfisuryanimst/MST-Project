from odoo import _, api, fields, models
from odoo.exceptions import UserError


class StockMove(models.Model):
    _inherit = "stock.move"

    request_qty = fields.Float("Qty Kirim", digits="Product Unit of Measure", copy=False)

    @api.model_create_multi
    def create(self, vals_list):
        moves = super().create(vals_list)
        # A delivery line without a sales order line makes Odoo add a new SO line on validate.
        loose = moves.filtered(lambda m: not m.sale_line_id and m.picking_id.is_sale_delivery)
        if loose:
            raise UserError(_("%(do)s berasal dari %(so)s. Tambahkan %(product)s di baris SO, bukan di DO.",
                              do=loose[0].picking_id.name, so=loose[0].picking_id.sale_id.name,
                              product=loose[0].product_id.display_name))
        return moves

    def write(self, vals):
        if "request_qty" in vals:
            self.env["stock.picking"]._check_request_right()
        return super().write(vals)

    def _search_picking_for_assignation_domain(self):
        # New or restored sales quantities never land in a delivery that already has its Perintah Kirim.
        domain = super()._search_picking_for_assignation_domain()
        if self.sale_line_id:
            domain += [("delivery_state", "!=", "ordered")]
        return domain

    def _assign_picking(self):
        res = super()._assign_picking()
        # A new delivery from a sales order waits for its Perintah Kirim.
        self.picking_id.filtered(lambda p: p.is_sale_delivery and not p.delivery_state).delivery_state = "waiting"
        return res

    def _action_cancel(self):
        res = super()._action_cancel()
        # Covers deliveries emptied by the sales order (qty set to 0), not only the Cancel button.
        self.picking_id._mark_cancelled()
        return res

    def action_return_line(self):
        """Take this line out of the Perintah Kirim: it goes back to the DO awal (Belum diperintah)."""
        self.ensure_one()
        self.picking_id._return_moves(self)
        return True
