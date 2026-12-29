from collections import Counter

from odoo import models
from odoo.exceptions import UserError

DELIVERY_TYPES = ('Delivery Orders', 'Resupply Subcontractor', 'MST to Multitex (Draft Shipping)')


class StockPicking(models.Model):
    _inherit = 'stock.picking'

    def _x_reserved_rolls(self):
        return self.move_line_ids.filtered(lambda l: l.lot_id and l.quantity > 0)

    def action_x_move_reserved(self):
        """Open the window with every reserved roll of the delivery selected."""
        if len(self) != 1:
            raise UserError('Open one delivery first.')
        if self.picking_type_id.with_context(lang='en_US').name not in DELIVERY_TYPES or self.state in ('draft', 'done', 'cancel'):
            raise UserError('Move Reserved Rolls is only for a delivery that is not shipped yet.')
        rolls = self._x_reserved_rolls()
        if not rolls:
            raise UserError('%s has no reserved rolls.' % self.name)
        MoveReserved = self.env['x_move_reserved']
        MoveReserved.search([('create_uid', '=', self.env.uid), ('x_done', '=', False)]).unlink()
        per_bin = Counter(line.location_id.complete_name for line in rolls)
        window = MoveReserved.create({
            'x_picking_id': self.id, 'x_partner_id': self.partner_id.id, 'x_root_id': self.location_id.id,
            'x_lot_ids': [(6, 0, rolls.lot_id.ids)], 'x_all_lot_ids': [(6, 0, rolls.lot_id.ids)],
            'x_info': '\n'.join('%s: %d roll(s)' % item for item in per_bin.items())})
        return {'type': 'ir.actions.act_window', 'name': 'Move Reserved Rolls', 'res_model': 'x_move_reserved', 'res_id': window.id,
                'view_mode': 'form', 'views': [(False, 'form')], 'target': 'new'}
