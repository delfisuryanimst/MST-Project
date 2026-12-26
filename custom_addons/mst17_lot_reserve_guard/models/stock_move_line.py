from collections import defaultdict

from odoo import api, models
from odoo.exceptions import UserError

GUARD_FIELDS = {'lot_id', 'location_id', 'quantity'}


class StockMoveLine(models.Model):
    _inherit = 'stock.move.line'

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        lines._x_check_lot_reservation()
        return lines

    def write(self, vals):
        res = super().write(vals)
        if GUARD_FIELDS & set(vals):
            self._x_check_lot_reservation()
        return res

    def _x_check_lot_reservation(self):
        """Odoo 17 lets two transfers reserve the same roll (import, manual lot). Block it: the lot must be on hand
        in that exact location and its reserved qty may not exceed on hand there.
        Context x_skip_lot_guard: a QC qty correction records the real length, so it may touch a reserved roll."""
        if self.env.context.get('x_skip_lot_guard'):
            return
        lines = self.filtered(lambda l: l.lot_id and l.state not in ('done', 'cancel') and l.quantity_product_uom > 0
                              and l.location_id.usage == 'internal' and l.product_id.type == 'product')
        if not lines:
            return
        quants = self.env['stock.quant'].sudo().search([
            ('product_id', 'in', lines.product_id.ids), ('lot_id', 'in', lines.lot_id.ids),
            ('location_id', 'in', lines.location_id.ids)])
        stock = defaultdict(lambda: [0.0, 0.0])
        for q in quants:
            v = stock[q.product_id.id, q.lot_id.id, q.location_id.id]
            v[0] += q.quantity
            v[1] += q.reserved_quantity
        for l in lines:
            have, reserved = stock[l.product_id.id, l.lot_id.id, l.location_id.id]
            if have <= 0:
                raise UserError('Lot %s is not in %s. Pick it from the location where it is stored.'
                                % (l.lot_id.name, l.location_id.complete_name))
            if reserved - have > 0.001:
                # only when blocking: name the other transfer
                others = self.sudo().search([
                    ('product_id', '=', l.product_id.id), ('lot_id', '=', l.lot_id.id),
                    ('location_id', '=', l.location_id.id), ('state', 'not in', ('done', 'cancel')), ('id', '!=', l.id)],
                    limit=5)
                raise UserError('Lot %s in %s is already reserved by %s. Unreserve or cancel that transfer first.'
                                % (l.lot_id.name, l.location_id.complete_name,
                                   ', '.join(sorted(set(others.mapped('reference')) - {False})) or 'another transfer'))
