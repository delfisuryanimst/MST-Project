from odoo import _, fields, models

from . import label_tools as tools


class StockLot(models.Model):
    _inherit = 'stock.lot'

    x_epc = fields.Char('EPC', index=True, copy=False, help='RFID tag of the last printed label.')
    x_epc_lama = fields.Text('Old EPCs', readonly=True, copy=False)
    x_k3l = fields.Char('K3L', copy=False)
    x_label_count = fields.Integer('Labels Printed', readonly=True, copy=False)
    x_label_batch_id = fields.Many2one('x_label_batch', 'Last Label Batch', readonly=True, copy=False, index='btree_not_null')
    x_lot_asal_id = fields.Many2one('stock.lot', 'Origin Lot', readonly=True, copy=False)
    x_lot_lama = fields.Text('Old Lot Names', readonly=True, copy=False)

    def _x_make_epc(self):
        """(EPC for a new label of this lot, note); no EPC when the name cannot be coded or another lot has it."""
        self.ensure_one()
        data = tools.parse_lot(self.name)
        sequence = self.env['ir.sequence'].sudo()

        def used(epc):
            return self.sudo().search_count([('x_epc', '=', epc), ('id', '!=', self.id)], limit=1)
        for counter in range(self.x_label_count, self.x_label_count + 30):
            epc = tools.new_epc(data, counter, lambda: sequence.next_by_code('x.epc.seq'))
            if not epc:
                raw = tools.old_epc(self.name, data)
                if len(raw) > 32:
                    return None, _('No EPC possible: the lot name is too long (%s characters)', len(raw))
                epc = raw.ljust(32, '0')
                if used(epc):
                    return None, _('This EPC (old format) is already used by another lot')
                return epc, _('Denim: ASI format') if data['kind'] == 'denim' and len(raw) == 32 else _('Old format')
            if not used(epc):
                return epc, ''
        return None, _('Every EPC tried is already used by another lot')

    def _x_set_epc(self, epc, batch):
        self.ensure_one()
        vals = {'x_epc': epc, 'x_label_count': self.x_label_count + 1, 'x_label_batch_id': batch.id}
        if self.x_epc and self.x_epc != epc:
            vals['x_epc_lama'] = '\n'.join(filter(None, (self.x_epc_lama, self.x_epc)))
        self.sudo().write(vals)

    def _x_rename(self, name):
        self.ensure_one()
        self.write({'name': name, 'x_lot_lama': '\n'.join(filter(None, (self.x_lot_lama, self.name)))})

    def _x_find_k3l(self):
        """K3L of the arrival: this lot, its receipt line, then the lots it was made from, then its last label."""
        self.ensure_one()
        lot = self
        for __ in range(6):
            if not lot:
                break
            line = self.env['stock.move.line'].sudo().search(
                [('lot_id', '=', lot.id), ('picking_id.picking_type_code', '=', 'incoming')], order='id', limit=1)
            k3l = lot.x_k3l or (line.move_id.k3l or '').strip()
            if k3l:
                return k3l
            lot = lot.x_lot_asal_id
        return self.env['x_label_line'].search([('x_lot_id', '=', self.id), ('x_k3l', '!=', False)],
                                               order='id desc', limit=1).x_k3l or ''

    def _x_label_vals(self):
        """The BarTender columns of this lot."""
        self.ensure_one()
        data, product, k3l = tools.parse_lot(self.name), self.product_id, self._x_find_k3l()
        if k3l and not self.x_k3l:
            self.sudo().x_k3l = k3l
        return {
            'x_name': self.name, 'x_lot_id': self.id, 'x_product_id': product.id, 'x_template': tools.label_type(data),
            'x_k3l': k3l, 'x_odoo_pid': str(product.id), 'x_po': data['po'], 'x_item': product.default_code or data['item'],
            'x_item_a': data['item_a'], 'x_item_name': product.name, 'x_no_lot': data['lot'], 'x_no_pcs': data['pcs'],
            'x_qty': tools.label_qty(data), 'x_qty2': tools.label_qty(data), 'x_set': data['set'], 'x_beam': data['beam'],
            'x_potong': data['cut'], 'x_serial_qr': '%s-%s' % (product.id, self.name)}

    def _x_yards(self, qty):
        """Stock qty of this lot as printed on a label: yards, also when the product is kept in meters."""
        unit, yard = self.product_id.uom_id, self.env.ref('uom.product_uom_yard', raise_if_not_found=False)
        return unit._compute_quantity(qty, yard, rounding_method='HALF-UP') if yard and yard.category_id == unit.category_id else qty

    def action_x_reprint_label(self):
        """New EPC and label for these lots; the old EPC goes to the history."""
        batch = self.env['x_label_batch'].create({'x_jenis': 'ulang', 'x_state': 'siap', 'x_sumber_epc': 'baru'})
        stock = {lot.id: qty for lot, qty in self.env['stock.quant'].sudo()._read_group(
            [('lot_id', 'in', self.ids), ('location_id.usage', '=', 'internal')], ['lot_id'], ['quantity:sum'])}
        lines = []
        for lot in self:
            vals = dict(lot._x_label_vals(), x_batch_id=batch.id)
            if stock.get(lot.id, 0) > 0:
                vals['x_qty'] = vals['x_qty2'] = lot._x_yards(stock[lot.id])
            old = lot.x_epc
            epc, note = lot._x_make_epc()
            if epc:
                lot._x_set_epc(epc, batch)
                first = _('Old EPC %s moved to the history', old) if old else _('First EPC')
                vals.update(x_status='ok', x_epc=epc, x_pesan='; '.join(filter(None, (first, note))))
            else:
                vals.update(x_status='error', x_pesan=note)
            lines.append(vals)
        batch.x_jumlah_ok = len([1 for vals in lines if vals['x_status'] == 'ok'])
        self.env['x_label_line'].create(lines)
        return batch._x_open()
