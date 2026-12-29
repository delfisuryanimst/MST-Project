from odoo import api, models
from odoo.exceptions import UserError

CLOSED = ('done', 'cancel')
TOLERANCE = 0.005
SECONDARY = ['sh_sec_qty', 'sh_sec_done_qty', 'sh_sec_uom']


class StockPicking(models.Model):
    _inherit = 'stock.picking'

    def _x_secondary_diff(self):
        """Open lines with a secondary unit: (number of lines, wrong {move: (qty, done qty)}, lines that can not be converted).
        Secondary Qty must equal Demand and Secondary Done Qty must equal Quantity, in the product's Secondary UoM."""
        if 'sh_sec_qty' not in self.env['stock.move']._fields:
            raise UserError('The secondary unit module is not installed.')
        moves = self.move_ids.filtered(lambda m: m.state not in CLOSED and m.product_id.sh_is_secondary_unit)
        wrong, no_conversion = {}, moves.browse()
        for move in moves:
            qty, done = move._x_to_secondary(move.product_uom_qty), move._x_to_secondary(move.quantity)
            if qty is None:
                no_conversion |= move
            elif abs(qty - move.sh_sec_qty) > TOLERANCE or abs(done - move.sh_sec_done_qty) > TOLERANCE \
                    or move.sh_sec_uom != move.product_id.sh_secondary_uom:
                wrong[move] = (qty, done)
        return len(moves), wrong, no_conversion

    @api.model
    def action_x_check_secondary(self):
        """Read only: list the dispatched transfers, and the open transfers they were split from, with a wrong secondary qty."""
        dispatched = self.search([('x_status_kirim', '=', 'perintah'), ('state', 'not in', CLOSED)])
        pickings = dispatched | dispatched.x_perintah_kirim_dari_id.filtered(lambda p: p.state not in CLOSED)
        total, wrong, no_conversion = pickings._x_secondary_diff()
        wrong_pickings = self.env['stock.move'].concat(*wrong).picking_id
        if not wrong and not no_conversion:
            return self._x_secondary_message('Check Secondary Qty', '%s line(s) on %s Dispatch transfer(s) checked. All correct.' % (total, len(pickings)))
        return {'type': 'ir.actions.act_window', 'res_model': 'stock.picking', 'view_mode': 'tree,form',
                'views': [(False, 'tree'), (False, 'form')], 'target': 'current',
                'name': 'Dispatch - wrong Secondary: %s transfer(s), UoM category differs: %s' % (len(wrong_pickings), len(no_conversion.picking_id)),
                'domain': [('id', 'in', (wrong_pickings | no_conversion.picking_id).ids)]}

    def action_x_fix_secondary(self):
        """Fix the open lines of the selected Dispatch transfers; other transfers are ignored."""
        # The lines are written with SQL, so check the user first.
        self.check_access_rights('write')
        self.check_access_rule('write')
        sources = self.search([('x_perintah_kirim_dari_id', 'in', self.ids)]).x_perintah_kirim_dari_id
        pickings = self.filtered(lambda p: p.x_status_kirim == 'perintah' or p in sources)
        _total, wrong, no_conversion = pickings._x_secondary_diff()
        if wrong:
            Move = self.env['stock.move']
            # SQL: an ORM write makes the secondary unit module recompute Demand / Quantity
            Move.flush_model(SECONDARY)
            for move, (qty, done) in wrong.items():
                self.env.cr.execute('UPDATE stock_move SET sh_sec_qty = %s, sh_sec_done_qty = %s, sh_sec_uom = %s WHERE id = %s',
                                    (qty, done, move.product_id.sh_secondary_uom.id, move.id))
            Move.invalidate_model(SECONDARY)
        ignored = len(self) - len(pickings)
        message = '%s line(s) fixed on %s Dispatch transfer(s), %s skipped (UoM category differs)' % (len(wrong), len(pickings), len(no_conversion))
        if no_conversion:
            message += ': ' + ', '.join(sorted(no_conversion.picking_id.mapped('name'))[:20])
        if ignored:
            message += '. %s non-Dispatch transfer(s) ignored' % ignored
        return self._x_secondary_message('Fix Secondary Qty', message, warning=bool(no_conversion or ignored), reload=True)

    def _x_secondary_message(self, title, message, warning=False, reload=False):
        params = {'title': title, 'message': message, 'type': 'warning' if warning else 'success', 'sticky': warning}
        if reload:
            params['next'] = {'type': 'ir.actions.client', 'tag': 'soft_reload'}
        return {'type': 'ir.actions.client', 'tag': 'display_notification', 'params': params}
