from odoo import api, fields, models
from odoo.exceptions import UserError

from .stock_picking import CLOSED, esc, html_message, product_list


class StockMove(models.Model):
    _inherit = 'stock.move'

    x_qty_kirim = fields.Float(
        'Dispatch', copy=False,
        help='Filled by PPIC: quantity to dispatch now. It moves to a new picking (Dispatch); the rest stays on this picking.')
    x_sudah_disiapkan = fields.Boolean('Prepared by Warehouse', compute='_compute_x_sudah_disiapkan')

    @api.depends('move_line_ids.quantity')
    def _compute_x_sudah_disiapkan(self):
        for rec in self:
            rec.x_sudah_disiapkan = any(l.quantity > 0 for l in rec.move_line_ids)

    def _action_cancel(self):
        res = super()._action_cancel()
        self.picking_id.filtered(lambda p: p.state == 'cancel' and p.x_status_kirim == 'perintah').x_status_kirim = 'cancel'
        return res

    def _x_to_secondary(self, qty):
        """Qty of the line in the product's Secondary UoM, half rounded up. None when the units can not be converted."""
        sec = self.product_id.sh_secondary_uom
        if not sec or not self.product_uom or self.product_uom.category_id != sec.category_id:
            return None
        converted = self.product_uom._compute_quantity(qty, sec, round=False)
        return int(converted * 100 + (0.5 if converted >= 0 else -0.5)) / 100.0

    def _x_fix_secondary(self):
        """Secondary Qty follows Demand / Quantity after split or move (live module sh_secondary_unit)."""
        if 'sh_sec_qty' not in self._fields:
            return
        for m in self:
            q = m._x_to_secondary(m.product_uom_qty) if m.product_id.sh_is_secondary_unit else None
            if q is not None:
                d = m._x_to_secondary(m.quantity)
                # SQL: an ORM write would resync Demand
                self.env.cr.execute('UPDATE stock_move SET sh_sec_qty = %s, sh_sec_done_qty = %s WHERE id = %s', (q, d, m.id))
        self.invalidate_recordset(['sh_sec_qty', 'sh_sec_done_qty'])

    def action_x_revert_confirm(self):
        return self.env['x_dispatch_confirm'].create({
            'x_move_ids': [(6, 0, self.ids)], 'x_picking_id': self[:1].picking_id.id,
            'x_pesan': '<p><b>Warehouse already prepared this line.</b> Revert it? Confirmed with warehouse?</p>',
        })._x_open('Revert')

    def action_x_revert(self):
        """↺ line / Revert All: lines go back to the source picking (Not dispatched)."""
        Picking = self.env['stock.picking']
        user = esc(self.env.user.name)
        done_msg = ''
        for pk in self.picking_id:
            moves = self.filtered(lambda m: m.picking_id == pk and m.state not in CLOSED)
            if not moves:
                continue
            if pk.x_status_kirim != 'perintah' or pk.state in CLOSED:
                raise UserError('Only an open dispatched picking can be reverted (%s).' % pk.name)
            if moves.move_line_ids:
                moves._do_unreserve()
            items = product_list(moves)
            # never split and all open lines reverted: reset in place
            if not pk.x_perintah_kirim_dari_id and moves == pk.move_ids.filtered(lambda m: m.state not in CLOSED):
                moves.x_qty_kirim = 0
                pk.write({'x_status_kirim': 'belum', 'printed': False})
                pk.message_post(body=html_message('Reverted by %s' % user, [
                    ('Status', 'this picking is back to Not dispatched (not split, same number)'),
                    ('Products (%s)' % len(moves), items),
                ]))
                done_msg = '%s is back to Not dispatched.' % pk.name
                continue
            src = pk.x_perintah_kirim_dari_id
            target = src if src and src.state not in CLOSED and src.x_status_kirim != 'perintah' else Picking
            if not target and pk.origin:
                target = Picking.search([('origin', '=', pk.origin), ('picking_type_id', '=', pk.picking_type_id.id),
                                         ('partner_id', '=', pk.partner_id.id), ('state', 'not in', CLOSED),
                                         ('id', '!=', pk.id), ('x_status_kirim', '!=', 'perintah')], order='id', limit=1)
            if not target:
                target = pk.copy({'move_ids': [], 'move_line_ids': [], 'origin': pk.origin, 'group_id': pk.group_id.id,
                                  'priority': '0', 'x_status_kirim': 'belum'})
            moves.write({'picking_id': target.id, 'x_qty_kirim': 0})
            target.move_ids.filtered(lambda m: m.state not in CLOSED)._merge_moves(merge_into=False)
            if target.state == 'draft':
                target.action_confirm()
            empty = not pk.move_ids.filtered(lambda m: m.state not in CLOSED)
            if empty:
                pk.action_cancel()
                pk.write({'x_status_kirim': 'cancel', 'priority': '0'})
            pk.message_post(body=html_message('Reverted by %s' % user, [
                ('Returned to', '%s (not dispatched)' % target.name),
                ('Products (%s)' % len(moves), items),
                ('Status', 'all lines returned, this picking is cancelled') if empty else None,
            ]))
            target.message_post(body=html_message('Received back by %s' % user, [
                ('From', pk.name), ('Products (%s)' % len(moves), items),
            ]))
            done_msg = 'All lines returned to %s.' % target.name
        if done_msg and self.env.context.get('x_semua'):
            return {'type': 'ir.actions.client', 'tag': 'display_notification',
                    'params': {'type': 'success', 'message': done_msg,
                               'next': {'type': 'ir.actions.client', 'tag': 'soft_reload'}}}
        return False
