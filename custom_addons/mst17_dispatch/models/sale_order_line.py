from odoo import api, models
from odoo.exceptions import ValidationError


class SaleOrderLine(models.Model):
    _inherit = 'sale.order.line'

    @api.constrains('product_uom_qty')
    def _check_x_qty_not_below_dispatch(self):
        """SO qty may not go below a dispatched or printed picking (else Odoo makes a fake Receipt from Customers)."""
        for line in self.filtered(lambda l: l.state == 'sale'):
            locked = line.move_ids.filtered(lambda m: m.state not in ('done', 'cancel') and m.picking_code == 'outgoing'
                                            and m.picking_id.printed and m.product_id == line.product_id)
            if not locked:
                continue
            limit = line.qty_delivered + sum(m.product_uom._compute_quantity(m.product_uom_qty, line.product_uom) for m in locked)
            if line.product_uom_qty < limit - 0.0001:
                raise ValidationError(
                    'Qty of %s %s cannot be lower than %s %s, because it is already on a dispatched or printed picking: %s.\n'
                    'Ask PPIC to revert that line on the picking first, then change the SO qty.'
                    % (line.order_id.name, line.product_id.display_name, round(limit, 2), line.product_uom.name,
                       ', '.join(locked.mapped('picking_id.name'))))
