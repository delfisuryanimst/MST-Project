from odoo import _, fields, models
from odoo.exceptions import UserError

from . import label_tools as tools

WAREHOUSE = 'WH'
QC_AREA = 'WH/Stock/QC'
SAMPLE_USE = 'Pemakaian Sample'
GRADES = {'a': 'qty_a0', 'as': 'qty_as', 'b': 'qty_b0', 'a2': 'qty_a2', 'a1': 'qty_a1', 'bs': 'qty_bs'}
# Grade column of the vendor file.
GRADE_TEXT = {'A': 'a', 'A*': 'as', 'AS': 'as', 'B': 'b', 'AO': 'a2', 'A2': 'a2', 'AO/A2': 'a2', 'A1': 'a1', 'GREY C': 'a1',
              'A GREY C': 'a1', 'A GREY C/A1': 'a1', 'BS': 'bs'}


class StockPicking(models.Model):
    _inherit = 'stock.picking'

    def _x_check_receipt(self, still_open=True):
        self.ensure_one()
        if self.picking_type_id.warehouse_id.code != WAREHOUSE or self.picking_type_code != 'incoming':
            raise UserError(_('Only for receipts (WH/IN) of warehouse MST. %(name)s is %(type)s.',
                              name=self.name, type=self.picking_type_id.display_name))
        if still_open and self.state in ('done', 'cancel'):
            raise UserError(_('%s is already validated or cancelled.', self.name))

    def _x_input_batch(self):
        """One receipt has one roll list, opened again until the receipt is validated."""
        self._x_check_receipt()
        Batch = self.env['x_label_batch']
        return Batch.search([('x_picking_id', '=', self.id), ('x_jenis', '=', 'input')], order='id', limit=1) or Batch.create(
            {'x_jenis': 'input', 'x_picking_id': self.id, 'x_sumber_epc': 'baru'})

    def action_x_roll_input(self):
        batch = self._x_input_batch()
        batch.x_qc_lock = False
        return batch._x_open()

    def action_x_upload_label(self):
        self._x_check_receipt()
        return self.env['x_label_batch'].create({'x_jenis': 'masuk', 'x_picking_id': self.id})._x_open()

    def action_x_print_label(self):
        """Labels after QC (rolls made by a Simplified MO) or after a sample cut (what is left of the roll)."""
        self.ensure_one()
        source, dest = self.location_id.complete_name or '', self.location_dest_id.complete_name or ''
        sample, kind = SAMPLE_USE in dest, self.picking_type_id
        if kind.warehouse_id.code != WAREHOUSE or kind.sequence_code != 'INT' or not (sample or source.startswith(QC_AREA)):
            raise UserError(_('Print Label is only for internal transfers of warehouse MST: QC results (from a QC location) or '
                              'sample cuts (to %(sample)s). %(name)s: %(source)s -> %(dest)s.',
                              sample=SAMPLE_USE, name=self.name, source=source, dest=dest))
        if sample and self.state != 'done':
            raise UserError(_('Print the labels after %s is validated.', self.name))
        batch = self.env['x_label_batch'].create({
            'x_jenis': 'sample' if sample else 'masuk', 'x_picking_id': self.id, 'x_state': 'diperiksa', 'x_sumber_epc': 'baru'})
        lines, seen = [], set()
        for line in self.move_line_ids.filtered('lot_id'):
            if line.lot_id.id not in seen:
                seen.add(line.lot_id.id)
                vals = self._x_sample_vals(line) if sample else self._x_qc_vals(line.lot_id)
                lines.append(dict(vals, x_batch_id=batch.id))
        self.env['x_label_line'].create(lines)
        batch.x_jumlah_ok = len([1 for vals in lines if vals['x_status'] in ('ok', 'pilih')])
        batch.x_jumlah_error = len([1 for vals in lines if vals['x_status'] == 'error'])
        return batch._x_open()

    def _x_qc_vals(self, lot):
        made = self.env['qc.conversion.line'].sudo().search(
            [('lot_id', '=', lot.id), ('line_type', '=', 'produce'), ('conversion_id.state', '!=', 'cancel')], limit=1)
        if not made:
            return dict(lot._x_label_vals(), x_status='skip', x_pesan=_('Not changed by QC, the old label stays'))
        source = made.conversion_id.consume_line_ids.lot_id[:1]
        if source and source != lot and not lot.x_lot_asal_id:
            lot.sudo().x_lot_asal_id = source
        return dict(lot._x_label_vals(), x_status='ok', x_pesan=_('New lot made by QC'))

    def _x_sample_vals(self, line):
        lot = line.lot_id
        Line = self.env['stock.move.line'].sudo()
        left = lot._x_yards(sum(self.env['stock.quant'].sudo().search(
            [('lot_id', '=', lot.id), ('location_id', '=', line.location_id.id)]).mapped('quantity')))
        vals = dict(lot._x_label_vals(), x_qty_sisa=left)
        if left <= 0:
            return dict(vals, x_status='skip', x_pesan=_('Nothing left of this roll'))
        held = Line.search([('lot_id', '=', lot.id), ('state', 'not in', ('done', 'cancel')), ('picking_id', '!=', self.id)], limit=3)
        if held:
            return dict(vals, x_status='error', x_pesan=_(
                'Reserved for %s. Release it first, then print.', ', '.join(held.mapped('reference'))))
        segs, qty = lot.name.split('.'), tools.qty5(left)
        name = '.'.join(segs[:-1] + [qty]) if len(segs) >= 2 and segs[-1].isdigit() and len(qty) == 5 else ''
        vals.update(x_nama_baru=name, x_qty=left, x_qty2=left)
        sent = Line.search([('lot_id', '=', lot.id), ('state', '=', 'done'), ('location_dest_id.usage', '=', 'customer')], limit=1)
        if sent:
            return dict(vals, x_status='pilih', x_aksi='ulang', x_pesan=_(
                'Was delivered to a customer (%s). The name stays: choose print again or a new lot.', sent.reference))
        if not name or name == lot.name:
            return dict(vals, x_status='ok', x_aksi='ulang', x_pesan=_('Same name, print again only'))
        if lot.search_count([('name', '=', name), ('product_id', '=', lot.product_id.id)], limit=1):
            return dict(vals, x_status='error', x_pesan=_('The new name %s is already used by another roll', name))
        return dict(vals, x_status='ok', x_aksi='ganti', x_pesan=_('New name and label'))

    # What the label batches write on a receipt.

    def _x_move_of(self, product):
        return self.move_ids.filtered(lambda move: move.product_id == product and move.state not in ('done', 'cancel'))[:1]

    def _x_receipt_k3l(self, product, item_a=None):
        """K3L of the arrival: the receipt line. Greige gets the arrival date (DDMMYY); a B Grade roll without K3L takes that of
        its item A, else of another normal product on this receipt."""
        def is_greige(item):
            return any(word in (item.name or '').upper() for word in ('GRG', 'GREIGE'))

        def is_bgrade(item):
            return (item.default_code or '').startswith(tools.B_GRADE)

        def k3l(moves):
            return next((move.k3l.strip() for move in moves if (move.k3l or '').strip()), '')
        moves = self.move_ids.filtered(lambda move: move.product_id == product)[:1]
        found = k3l(moves)
        if not found and is_greige(product):
            found = fields.Date.context_today(self.with_context(tz='Asia/Jakarta')).strftime('%d%m%y')
            moves.k3l = found
        elif not found and is_bgrade(product):
            found = item_a and k3l(self.move_ids.filtered(lambda move: move.product_id == item_a)) or k3l(
                self.move_ids.filtered(lambda move: not is_greige(move.product_id) and not is_bgrade(move.product_id)))
        return found

    def _x_put_roll(self, move, lot, qty):
        """One Detailed Operations line per lot, in place of the line without lot. The label qty is in yards."""
        move.move_line_ids.filtered(lambda line: not line.lot_id and not line.lot_name).unlink()
        yard = self.env.ref('uom.product_uom_yard', raise_if_not_found=False)
        unit = yard if yard and yard.category_id == move.product_uom.category_id else move.product_uom
        return self.env['stock.move.line'].create({
            'move_id': move.id, 'picking_id': self.id, 'product_id': move.product_id.id, 'lot_id': lot.id, 'quantity': qty,
            'product_uom_id': unit.id, 'location_id': move.location_id.id, 'location_dest_id': move.location_dest_id.id,
            'picked': True})

    def _x_set_grades(self):
        """Grade quantities counted again from all rolls on the receipt. Lines without any graded roll stay as typed."""
        graded = {}
        for label in self.env['x_label_line'].sudo().search(
                [('x_lot_id', 'in', self.move_line_ids.lot_id.ids), '|', ('x_grade_kode', '!=', False), ('x_grade', '!=', False)],
                order='id'):
            text = (label.x_grade or '').strip().upper().replace(' / ', '/')
            graded[label.x_lot_id.id] = GRADES.get(label.x_grade_kode or GRADE_TEXT.get(text))
        for move in self.move_ids.filtered(lambda move: move.state not in ('done', 'cancel')):
            totals = {}
            for line in move.move_line_ids:
                field = graded.get(line.lot_id.id)
                if field:
                    totals[field] = totals.get(field, 0) + line.product_uom_id._compute_quantity(
                        line.quantity, move.product_uom, rounding_method='HALF-UP')
            if totals:
                move.write({field: round(totals.get(field, 0), 2) for field in GRADES.values()})
