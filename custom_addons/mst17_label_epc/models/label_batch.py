from base64 import b64decode

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from . import label_tools as tools
from .label_line import GRADE

SHEETS = ('Bartender-A', 'Bartender', 'Bartender-B')


class LabelBatch(models.Model):
    _name = 'x_label_batch'
    _description = 'Label Batch'
    _rec_name = 'x_name'
    _order = 'id desc'

    x_name = fields.Char('Number', readonly=True, copy=False)
    x_jenis = fields.Selection([('masuk', 'Receipt / QC'), ('input', 'Roll input'), ('sample', 'Sample cut'),
                                ('ulang', 'Reprint')], 'Type', default='masuk', required=True)
    x_picking_id = fields.Many2one('stock.picking', 'Transfer', index='btree_not_null')
    x_pk_open = fields.Boolean('Transfer Open', compute='_compute_x_pk_open')
    x_state = fields.Selection([('draft', 'Draft'), ('diperiksa', 'Checked'), ('siap', 'Ready to Print'), ('selesai', 'Done')],
                               'Status', default='draft', required=True, copy=False)
    x_sumber_epc = fields.Selection([
        ('auto', 'Automatic (Denim: EPC of the file, others: new EPC)'), ('file', 'EPC of the file'), ('baru', 'New EPC')],
        'EPC Source', default='auto', required=True)
    x_file = fields.Binary('Excel File', copy=False)
    x_file_name = fields.Char('File Name')
    x_sheet = fields.Char('Sheet', readonly=True)
    x_jumlah_ok = fields.Integer('Ready', readonly=True)
    x_jumlah_error = fields.Integer('Errors', readonly=True)
    x_catatan = fields.Text('Notes')
    x_line_ids = fields.One2many('x_label_line', 'x_batch_id', 'Labels')
    x_roll_ids = fields.One2many('x_label_line', 'x_batch_id', 'Rolls')
    # Quick Input
    x_qc_product_id = fields.Many2one('product.product', 'Product')
    x_qc_lock = fields.Boolean('Product Fixed')
    x_qc_is_bgrade = fields.Boolean('B Grade', compute='_compute_x_qc_is_bgrade')
    x_qc_item_a_id = fields.Many2one('product.product', 'Item A (B Grade)')
    x_qc_lot = fields.Char('Lot No.')
    x_qc_pcs = fields.Char('First Pcs')
    x_qc_grade = fields.Selection(GRADE, 'Grade')
    x_qc_qtys = fields.Text('Quantities (one per line)')

    @api.depends('x_picking_id.state')
    def _compute_x_pk_open(self):
        for batch in self:
            batch.x_pk_open = bool(batch.x_picking_id) and batch.x_picking_id.state not in ('done', 'cancel')

    @api.depends('x_qc_product_id.default_code')
    def _compute_x_qc_is_bgrade(self):
        for batch in self:
            batch.x_qc_is_bgrade = (batch.x_qc_product_id.default_code or '').startswith(tools.B_GRADE)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            vals['x_name'] = vals.get('x_name') or self.env['ir.sequence'].sudo().next_by_code('x.label.batch')
        return super().create(vals_list)

    def _x_open(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'res_model': self._name, 'res_id': self.id, 'view_mode': 'form', 'target': 'current'}

    def _x_check_open(self):
        if not self.x_pk_open:
            raise UserError(_('%s is already validated: the roll list is locked. Use a Simplified MO or Reprint Label.',
                              self.x_picking_id.name or self.x_name))

    # Upload of the vendor file

    def _x_read_file(self):
        """(column positions, rows) of the BarTender sheet."""
        if not self.x_file:
            raise UserError(_('Choose the Excel file first.'))
        reader = self.env['base_import.import'].create({
            'res_model': 'x_label_line', 'file': b64decode(self.x_file), 'file_name': self.x_file_name or 'label.xls'})
        options = {}
        reader._read_file(options)
        sheets = options.get('sheets') or []
        self.x_sheet = next((name for name in SHEETS if name in sheets), sheets[:1] and sheets[0])
        rows = reader._read_file({'sheet': self.x_sheet})[1]
        for index, row in enumerate(rows):
            names = [str(cell).strip() for cell in row]
            if 'Serial Number' in names:
                return {name: names.index(name) for name in names if name}, rows[index + 1:]
        raise UserError(_('No column "Serial Number" on sheet %s.', self.x_sheet))

    def action_check_file(self):
        self.ensure_one()
        header, rows = self._x_read_file()
        picking, po_text = self.x_picking_id, self.x_picking_id.origin or ''

        def cell(row, *names):
            for name in names:
                value = str(row[header[name]]).strip() if header.get(name, len(row)) < len(row) else ''
                value = value[:-2] if value.endswith('.0') and value[:-2].isdigit() else value
                if value:
                    return value
            return ''
        rolls = []
        for row in rows:
            name = cell(row, 'Serial Number')
            if '.' in name:
                product_id, dash, rest = name.partition('-')
                name = rest if dash and product_id.isdigit() else name
                data = tools.parse_lot(name)
                rolls.append((name, data, data['item'] or cell(row, 'Item Number A', 'Item Number'),
                              cell(row, 'RFID Encode', 'Encode RFID').upper(), row))
        products, Product, Lot = {}, self.env['product.product'], self.env['stock.lot'].sudo()
        for product in Product.search([('default_code', 'in', list({roll[2] for roll in rolls} | {roll[1]['item_a'] for roll in rolls}))]):
            products.setdefault(product.default_code, product)
        known_lots = {(lot.name, lot.product_id) for lot in Lot.search([('name', 'in', [roll[0] for roll in rolls])])}
        known_epcs = set(Lot.search([('x_epc', 'in', [roll[3] for roll in rolls if roll[3]])]).mapped('x_epc'))
        lines, seen, seen_epc = [], set(), {}
        for name, data, code, epc, row in rolls:
            product, errors, warning = products.get(code, Product), [], ''
            kind, item_a = tools.label_type(data), products.get(data['item_a'], Product)
            other_po = bool(picking and data['po'] and data['po'] not in po_text)
            use_file = self.x_sumber_epc == 'file' or (self.x_sumber_epc == 'auto' and data['kind'] == 'denim')
            k3l = cell(row, 'K3L')
            if not other_po:
                if data['kind'] == 'other':
                    errors.append(_('Unknown form of Serial Number'))
                if not product:
                    errors.append(_('Product %s not found', code))
                elif picking and product not in picking.move_ids.product_id:
                    errors.append(_('Product %(code)s is not on %(name)s', code=code, name=picking.name))
                if not (data['qty'].isdigit() and len(data['qty']) == 5):
                    errors.append(_('The qty must be 5 digits, x100 (it is "%s")', data['qty']))
                if name in seen:
                    errors.append(_('Serial number twice in the file'))
                if (name, product) in known_lots:
                    errors.append(_('This lot already exists in Odoo'))
                if use_file and not epc:
                    errors.append(_('No EPC in the file'))
                elif use_file:
                    if epc in seen_epc:
                        errors.append(_('EPC twice in the file (same as %s)', seen_epc[epc]))
                    if epc in known_epcs:
                        errors.append(_('EPC already used by another lot in Odoo'))
                    expected = tools.old_epc(name, data)
                    if tools.epc_key(expected) != tools.epc_key(epc):
                        warning = _('The EPC does not match the serial number (expected %s). It is used anyway; ask the sender', expected)
                    seen_epc[epc] = name
                if not k3l and picking and product:
                    k3l = picking._x_receipt_k3l(product, item_a)
                    if not k3l:
                        errors.append(_('No K3L: fill it on the line of %(code)s in %(name)s', code=code, name=picking.name))
                seen.add(name)
            qty = tools.label_qty(data)
            lines.append({
                'x_batch_id': self.id, 'x_name': name, 'x_product_id': product.id, 'x_template': kind, 'x_pakai_epc_file': use_file,
                # One file can hold several POs: the other rolls are done from their own receipt.
                'x_status': 'skip' if other_po else 'error' if errors else 'warn' if warning else 'ok',
                'x_pesan': _('PO %(po)s is not the PO of this receipt (%(origin)s)', po=data['po'], origin=po_text or '-')
                if other_po else '; '.join(errors + [warning] * bool(warning)),
                'x_odoo_pid': str(product.id or cell(row, 'Odoo Product ID')), 'x_po': data['po'], 'x_item': code,
                'x_item_a': data['item_a'] or cell(row, 'RFID Decode'), 'x_item_name': product.name or cell(row, 'Item Name'),
                'x_no_lot': data['lot'], 'x_no_pcs': data['pcs'], 'x_qty': qty, 'x_qty2': qty, 'x_k3l': k3l,
                'x_grade': cell(row, 'Grade'), 'x_set': data['set'], 'x_beam': data['beam'], 'x_potong': data['cut'],
                'x_epc_file': epc, 'x_serial_qr': '%s-%s' % (product.id or cell(row, 'Odoo Product ID'), name)})
        self.x_line_ids.unlink()
        self.env['x_label_line'].create(lines)
        states = [vals['x_status'] for vals in lines]
        self.write({'x_state': 'diperiksa', 'x_jumlah_error': states.count('error'),
                    'x_jumlah_ok': states.count('ok') + states.count('warn')})

    def action_create_lots(self):
        """Lots, EPCs and receipt lines of the checked file, or the EPCs of the QC results."""
        self.ensure_one()
        Lot, picking = self.env['stock.lot'], self.x_picking_id
        receipt = picking.picking_type_code == 'incoming' and self.x_pk_open and picking
        on_receipt, added = picking.move_line_ids.lot_id, 0
        for line in self.x_line_ids.filtered(lambda line: line.x_status in ('ok', 'warn')):
            lot = line.x_lot_id or Lot.search([('name', '=', line.x_name), ('product_id', '=', line.x_product_id.id)], limit=1) \
                or Lot.create({'name': line.x_name, 'product_id': line.x_product_id.id, 'company_id': self.env.company.id})
            if line.x_k3l and not lot.x_k3l:
                lot.x_k3l = line.x_k3l
            if line.x_pakai_epc_file and line.x_epc_file:
                epc, note = line.x_epc_file, ''
            elif lot.x_epc:
                epc, note = lot.x_epc, _('The lot keeps its EPC (same label)')
            else:
                epc, note = lot._x_make_epc()
            if not epc:
                line.write({'x_status': 'error', 'x_pesan': note, 'x_lot_id': lot.id})
                continue
            if lot.x_epc != epc:
                lot._x_set_epc(epc, self)
            line.write({'x_lot_id': lot.id, 'x_epc': epc, 'x_pesan': note or line.x_pesan,
                        'x_serial_qr': '%s-%s' % (lot.product_id.id, lot.name)})
            move = receipt and receipt._x_move_of(line.x_product_id)
            if move:
                if line.x_k3l and not move.k3l:
                    move.k3l = line.x_k3l
                if lot not in on_receipt and line.x_qty > 0:
                    receipt._x_put_roll(move, lot, line.x_qty)
                    added += 1
        if receipt:
            receipt._x_set_grades()
        states = self.x_line_ids.mapped('x_status')
        self.write({'x_state': 'siap', 'x_jumlah_ok': states.count('ok') + states.count('warn'),
                    'x_jumlah_error': states.count('error')})
        if added:
            self.x_catatan = '\n'.join(filter(None, (self.x_catatan, _('%(count)s rolls added to %(name)s', count=added, name=picking.name))))

    # Roll input

    def action_quick_add(self):
        """One product and lot, many rolls: a line for every quantity, the pcs number counts on."""
        self.ensure_one()
        self._x_check_open()
        lot, first = (self.x_qc_lot or '').strip(), (self.x_qc_pcs or '').strip()
        if not self.x_qc_product_id or not lot or not first.isdigit():
            raise UserError(_('Quick Input: fill the Product, the Lot No. and the First Pcs (a number).'))
        quantities, wrong = [], []
        for text in (self.x_qc_qtys or '').replace('\t', '\n').replace(';', '\n').split('\n'):
            text = text.strip()
            number = text.replace('.', '') if ',' in text and '.' in text else text
            number = number.replace(',', '.')
            if number.replace('.', '', 1).isdigit():
                quantities.append(float(number))
            elif text:
                wrong.append(text)
        if wrong or not quantities:
            raise UserError(_('Quick Input: not a quantity: %s', ', '.join(wrong[:10])) if wrong
                            else _('Quick Input: no quantities.'))
        self.env['x_label_line'].create([{
            'x_batch_id': self.id, 'x_product_id': self.x_qc_product_id.id, 'x_no_lot': lot, 'x_no_pcs': str(int(first) + index),
            'x_item_a_id': self.x_qc_is_bgrade and self.x_qc_item_a_id.id, 'x_qty': qty, 'x_grade_kode': self.x_qc_grade,
        } for index, qty in enumerate(quantities)])
        self.write({'x_qc_qtys': False, 'x_qc_pcs': str(int(first) + len(quantities)), 'x_state': 'draft'})

    def _x_find_item_a(self, po, product):
        """Item A of the last B Grade roll of this product, of this PO first."""
        for prefix in (po, '%'):
            last = self.env['stock.lot'].search(
                [('name', '=like', '%s.%s.%%' % (prefix, product.default_code)), ('product_id', '=', product.id)], order='id desc', limit=1)
            segs = (last.name or '').split('.')
            item_a = len(segs) == 6 and product.search([('default_code', '=', segs[2])], limit=1)
            if item_a:
                return item_a
        return product.browse()

    def _x_taken(self, prefix, product, own_lots):
        """Message when this roll was received before or is on the list of somebody else."""
        lot = self.env['stock.lot'].search(
            [('name', '=like', prefix + '.%'), ('product_id', '=', product.id), ('id', 'not in', own_lots.ids),
             ('x_label_batch_id', '!=', self.id)], limit=1)
        if lot:
            receipt = self.env['stock.move.line'].search(
                [('lot_id', '=', lot.id), ('picking_id.picking_type_code', '=', 'incoming')], limit=1).picking_id
            return _('Already received: %(lot)s %(receipt)s', lot=lot.name, receipt=receipt.name or '').strip()
        other = self.env['x_label_line'].search(
            [('x_name', '=like', prefix + '.%'), ('x_batch_id', '!=', self.id), ('x_batch_id.x_jenis', '=', 'input'),
             ('x_status', '=', 'ok'), ('x_batch_id.x_state', 'in', ('draft', 'diperiksa'))], limit=1).x_batch_id
        return other and _('Being entered in %(batch)s by %(user)s', batch=other.x_name, user=other.create_uid.name)

    def action_check_rolls(self):
        """Fill what was left empty from the line above, build the lot names and check them."""
        self.ensure_one()
        self._x_check_open()
        picking, po = self.x_picking_id, (self.x_picking_id.origin or '').strip().upper()
        if not (tools.po6(po) and po[0] == 'P'):
            raise UserError(_('Source Document %s is not a PO number (like P03912).', picking.origin or '-'))
        Product = self.env['product.product']
        last, last_item_a, last_lot, last_pcs = Product, Product, '', 0
        own_lots, seen, entered = self.x_roll_ids.x_lot_id, set(), {}
        for line in self.x_roll_ids.sorted('id'):
            product, errors = line.x_product_id or last, []
            code, bgrade = product.default_code or '', (product.default_code or '').startswith(tools.B_GRADE)
            lot_no, pcs = (line.x_no_lot or '').strip().upper() or last_lot, (line.x_no_pcs or '').strip()
            if not pcs and last_pcs and (product, lot_no) == (last, last_lot):
                pcs = str(last_pcs + 1)
            item_a = Product
            if bgrade:
                item_a = line.x_item_a_id or (last_item_a if product == last else Product) or self._x_find_item_a(po, product)
                if not item_a:
                    errors.append(_('B Grade: choose Item A'))
            if not product:
                errors.append(_('No product'))
            elif not picking._x_move_of(product):
                errors.append(_('Product %(code)s is not on %(name)s', code=code, name=picking.name))
            elif 'DENIM' in (product.name or '').upper():
                errors.append(_('Denim uses the upload of the ASI file'))
            if lot_no.isdigit():
                lot_no = lot_no.zfill(2)
            if len(lot_no) != 2:
                errors.append(_('The Lot No. must have 2 characters'))
            width = 3 if bgrade else 4
            if not pcs.isdigit() or not int(pcs) or len(pcs.zfill(width)) > width:
                errors.append(_('The Pcs No. must be a number of at most %s digits', width))
            k3l = product and picking._x_receipt_k3l(product, item_a) or ''
            if product and not k3l:
                errors.append(_('No K3L: fill it on the line of %(code)s in %(name)s', code=code, name=picking.name))
            qty = tools.qty5(line.x_qty)
            if line.x_qty <= 0 or len(qty) > 5:
                errors.append(_('The qty must be more than 0 and at most 999.99'))
            prefix = '.'.join([po, code] + [item_a.default_code or ''] * bgrade + [lot_no, pcs.zfill(width)])
            if not errors:
                taken = _('Twice in this list') if prefix in seen else self._x_taken(prefix, product, own_lots)
                errors += [taken] if taken else []
                seen.add(prefix)
            line.write({
                'x_name': '%s.%s' % (prefix, qty), 'x_po': po, 'x_k3l': k3l, 'x_item': code, 'x_no_lot': lot_no,
                'x_no_pcs': pcs.zfill(width) if pcs.isdigit() else pcs, 'x_product_id': product.id, 'x_item_a_id': item_a.id,
                'x_item_a': item_a.default_code or '', 'x_template': 'bgrade' if bgrade else 'nondenim', 'x_qty2': line.x_qty,
                'x_odoo_pid': str(product.id or ''), 'x_item_name': product.name or '', 'x_status': 'error' if errors else 'ok',
                'x_pesan': '; '.join(errors)})
            if not errors:
                entered[product] = entered.get(product, 0) + line.x_qty
            last, last_item_a, last_lot, last_pcs = product, item_a, lot_no, int(pcs) if pcs.isdigit() else 0
        states = self.x_roll_ids.mapped('x_status')
        self.write({'x_state': 'diperiksa', 'x_jumlah_ok': states.count('ok'), 'x_jumlah_error': states.count('error'),
                    'x_catatan': '\n'.join(self._x_summary(move, entered) for move in picking.move_ids)})

    def _x_summary(self, move, entered):
        order_line = move.sudo().purchase_line_id  # warehouse users may have no access to purchase
        ordered = order_line.product_qty if order_line else move.product_uom_qty
        received, now = order_line.qty_received, entered.get(move.product_id, 0)
        return _('%(code)s | ordered %(ordered)s | received %(received)s | on this list %(now)s | left %(left)s',
                 code=move.product_id.default_code, **{key: '{:,.2f}'.format(value) for key, value in (
                     ('ordered', ordered), ('received', received), ('now', now), ('left', ordered - received - now))})

    def action_save_receipt(self):
        """Bring the receipt in line with the roll list: new rolls, changed names and quantities, deleted rolls."""
        self.ensure_one()
        self.action_check_rolls()
        if self.x_jumlah_error:
            return
        picking, Lot = self.x_picking_id, self.env['stock.lot']
        kept, new, changed = Lot, 0, 0
        for line in self.x_roll_ids.sorted('id'):
            lot, renamed = line.x_lot_id, False
            if lot and lot.name != line.x_name:
                lot._x_rename(line.x_name)
                renamed = True
                changed += 1
            elif not lot:
                domain = [('name', '=', line.x_name), ('product_id', '=', line.x_product_id.id)]
                lot = Lot.search(domain, limit=1) or Lot.create(
                    {'name': line.x_name, 'product_id': line.x_product_id.id, 'company_id': self.env.company.id})
                renamed = True
                new += 1
            kept |= lot
            if lot.x_k3l != line.x_k3l:
                lot.x_k3l = line.x_k3l
            if renamed or not lot.x_epc:
                epc, note = lot._x_make_epc()
                if not epc:
                    raise UserError('%s: %s' % (line.x_name, note))
                lot._x_set_epc(epc, self)
            operation = picking.move_line_ids.filtered(lambda ml: ml.lot_id == lot)[:1]
            if operation:
                vals = {'quantity': line.x_qty} if abs(operation.quantity - line.x_qty) > 0.001 else {}
                if renamed and 'x_scan_ok' in operation._fields:
                    vals['x_scan_ok'] = False
                if vals:
                    operation.write(vals)
            else:
                picking._x_put_roll(picking._x_move_of(line.x_product_id), lot, line.x_qty)
            line.write({'x_lot_id': lot.id, 'x_epc': lot.x_epc, 'x_serial_qr': '%s-%s' % (lot.product_id.id, lot.name),
                        'x_cetak': 'ulang' if renamed and line.x_cetak == 'sudah' else line.x_cetak or 'belum'})
        deleted = self._x_drop_rolls(kept)
        picking._x_set_grades()
        self.write({'x_state': 'siap', 'x_catatan': '%s\n%s' % (self.x_catatan or '', _(
            'Saved to %(name)s: %(new)s new rolls, %(changed)s changed, %(deleted)s deleted.',
            name=picking.name, new=new, changed=changed, deleted=deleted))})

    def _x_drop_rolls(self, kept):
        """Rolls taken off the list also leave the receipt, unless another document uses them."""
        dropped = 0
        for lot in self.env['stock.lot'].search([('x_label_batch_id', '=', self.id), ('id', 'not in', kept.ids)]):
            operations = self.env['stock.move.line'].sudo().search([('lot_id', '=', lot.id)])
            if any(ml.picking_id != self.x_picking_id or ml.state == 'done' for ml in operations):
                continue
            operations.unlink()
            if not self.env['stock.quant'].sudo().search_count([('lot_id', '=', lot.id)], limit=1):
                lot.sudo().unlink()
            dropped += 1
        return dropped

    # Sample cut

    def action_process_sample(self):
        """What is left of a cut roll: new name (qty) and label, or a new lot through a draft Simplified MO."""
        self.ensure_one()
        source = self.x_picking_id.location_id
        for line in self.x_line_ids.filtered(lambda line: line.x_status in ('ok', 'pilih', 'warn') and line.x_lot_id):
            lot = line.x_lot_id
            if line.x_aksi == 'konversi':
                if not line.x_nama_baru or line.x_nama_baru == lot.name:
                    raise UserError(_('%s: no new lot name possible, choose another action.', lot.name))
                new_lot = lot.create({'name': line.x_nama_baru, 'product_id': lot.product_id.id, 'company_id': self.env.company.id,
                                      'x_lot_asal_id': lot.id, 'x_k3l': lot.x_k3l})
                qty = sum(self.env['stock.quant'].sudo().search(
                    [('lot_id', '=', lot.id), ('location_id', '=', source.id)]).mapped('quantity'))
                order = self.env['qc.conversion'].sudo().create({
                    'name': 'RUBAH QTY %s' % self.x_picking_id.name, 'origin': self.x_picking_id.name, 'conversion_type': 'qty_adjust',
                    **{key: [fields.Command.create({'line_type': side, 'product_id': lot.product_id.id, 'lot_id': roll.id, 'qty': qty,
                                                    'location_id': source.id})]
                       for key, side, roll in (('consume_line_ids', 'consume', lot), ('produce_line_ids', 'produce', new_lot))}})
                line.write({'x_status': 'skip', 'x_pesan': _(
                    'Draft %(order)s made. Validate it, then use Reprint Label on lot %(lot)s.', order=order.reference, lot=new_lot.name)})
                continue
            if line.x_aksi == 'ganti' and line.x_nama_baru:
                old = lot.name
                lot._x_rename(line.x_nama_baru)
                lot.sudo().message_post(author_id=self.env.ref('base.partner_root').id, body=_(
                    'Renamed from %(old)s after sample cut %(name)s (%(qty)s left) by %(user)s.',
                    old=old, name=self.x_picking_id.name, qty=line.x_qty_sisa, user=self.env.user.name))
            epc, note = lot._x_make_epc()
            if not epc:
                line.write({'x_status': 'error', 'x_pesan': note})
                continue
            lot._x_set_epc(epc, self)
            line.write(dict(lot._x_label_vals(), x_epc=epc, x_status='ok', x_qty=line.x_qty_sisa, x_qty2=line.x_qty_sisa,
                            x_pesan='; '.join(filter(None, (line.x_pesan, note)))))
        states = self.x_line_ids.mapped('x_status')
        self.write({'x_state': 'siap', 'x_jumlah_ok': states.count('ok'), 'x_jumlah_error': states.count('error')})

    # Print

    def action_view_labels(self):
        """Export this list with a BarTender template."""
        self.ensure_one()
        domain = [('x_batch_id', '=', self.id), ('x_epc', '!=', False)]
        if self.x_jenis == 'input':
            domain.append(('x_cetak', '!=', 'sudah'))
        return {'type': 'ir.actions.act_window', 'name': _('Labels %s', self.x_name), 'res_model': 'x_label_line',
                'view_mode': 'tree', 'domain': domain}

    def action_mark_printed(self):
        self.x_line_ids.filtered(lambda line: line.x_epc and line.x_status in ('ok', 'warn')).x_cetak = 'sudah'
        self.x_state = 'selesai'
