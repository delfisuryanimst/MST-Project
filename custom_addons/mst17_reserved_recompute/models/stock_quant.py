from collections import defaultdict
from datetime import timedelta

from odoo import fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools import float_compare

BASE = [('location_id.usage', 'in', ('internal', 'transit'))]


def _key(r):
    return r.product_id.id, r.location_id.id, r.lot_id.id, r.package_id.id, r.owner_id.id


class StockQuant(models.Model):
    _inherit = 'stock.quant'

    def _x_check_settings(self):
        if not self.env.user.has_group('base.group_system'):
            raise AccessError('Only Settings users can recompute Reserved.')

    def _x_recompute_reserved(self, apply):
        """Reserved of each quant = sum of its open move lines (moves that bypass reservation left out).
        Every difference goes to x_reserved_log (preview or applied batch); apply also writes the new value."""
        self._x_check_settings()
        mls = self.env['stock.move.line'].sudo().search([('state', 'not in', ('done', 'cancel'))] + BASE)
        bypass = mls.move_id.filtered(lambda m: m._should_bypass_reservation())
        real, docs = defaultdict(float), defaultdict(set)
        for l in mls:
            if l.move_id and l.move_id not in bypass:
                k = _key(l)
                real[k] += l.quantity_product_uom
                docs[k].add(l.picking_id.name or l.move_id.reference or l.move_id.origin or '-')
        Quant = self.sudo()
        quants = Quant.search(BASE + [('reserved_quantity', '!=', 0)]) | Quant.search(
            BASE + [('product_id', 'in', mls.product_id.ids), ('location_id', 'in', mls.location_id.ids)])
        now = fields.Datetime.now() + timedelta(hours=7)
        batch = '%s WIB %s' % (now.strftime('%Y-%m-%d %H:%M:%S'), self.env.user.login)
        rows, todo = [], []
        for q in quants:
            k = _key(q)
            new = real.get(k, 0.0)
            if not float_compare(q.reserved_quantity, new, precision_rounding=q.product_uom_id.rounding):
                continue
            kind = 'minus' if q.reserved_quantity < 0 else 'isi' if not q.reserved_quantity else 'nol' if not new else 'lain'
            todo.append((q, new))
            rows.append({
                'x_name': q.lot_id.name or q.product_id.display_name, 'x_batch': batch,
                'x_status': 'applied' if apply else 'preview', 'x_quant_id': q.id, 'x_product_id': q.product_id.id,
                'x_location_id': q.location_id.id, 'x_lot_id': q.lot_id.id, 'x_on_hand': q.quantity,
                'x_reserved_now': q.reserved_quantity, 'x_reserved_new': new, 'x_selisih': new - q.reserved_quantity,
                'x_jenis': kind, 'x_dokumen': ', '.join(sorted(docs.get(k, ())))[:250]})
        log = self.env['x_reserved_log'].sudo()
        log.search([('x_status', '=', 'preview')]).unlink()
        log.create(rows)
        if apply:
            for q, new in todo:
                q.write({'reserved_quantity': new})
        return rows, len(quants), batch

    def action_x_preview_recompute_reserved(self):
        rows, _total, _batch = self._x_recompute_reserved(apply=False)
        kinds = defaultdict(int)
        for r in rows:
            kinds[r['x_jenis']] += 1
        return {'type': 'ir.actions.act_window', 'res_model': 'x_reserved_log', 'views': [[False, 'list']],
                'target': 'current', 'domain': [('x_status', '=', 'preview')],
                'name': 'Preview: %s rolls (minus: %s, 0 to filled: %s, filled to 0: %s, other: %s) will change' % (
                    len(rows), kinds['minus'], kinds['isi'], kinds['nol'], kinds['lain'])}

    def action_x_recompute_reserved(self):
        rows, total, batch = self._x_recompute_reserved(apply=True)
        return self._x_notify('Recompute Reserved Quantity', '%s of %s quants fixed. Batch %s saved in Reserved '
                                                             'Recompute Log for Revert.' % (len(rows), total, batch))

    def action_x_revert_recompute(self):
        """Put back the last applied batch, only where Reserved is still the value Recompute wrote."""
        self._x_check_settings()
        log = self.env['x_reserved_log'].sudo()
        last = log.search([('x_status', '=', 'applied')], limit=1)
        if not last:
            raise UserError('There is no Recompute to revert.')
        rows = log.search([('x_status', '=', 'applied'), ('x_batch', '=', last.x_batch)])
        done = 0
        for row in rows:
            q = row.x_quant_id.sudo()
            if q and not float_compare(q.reserved_quantity, row.x_reserved_new, precision_rounding=q.product_uom_id.rounding):
                q.write({'reserved_quantity': row.x_reserved_now})
                done += 1
        rows.write({'x_status': 'reverted'})
        return self._x_notify('Revert Last Recompute', 'Batch %s: %s rolls restored, %s skipped (changed since '
                                                       'Recompute or deleted).' % (last.x_batch, done, len(rows) - done))

    def _x_notify(self, title, message):
        return {'type': 'ir.actions.client', 'tag': 'display_notification',
                'params': {'title': title, 'message': message, 'sticky': True,
                           'next': {'type': 'ir.actions.client', 'tag': 'soft_reload'}}}
