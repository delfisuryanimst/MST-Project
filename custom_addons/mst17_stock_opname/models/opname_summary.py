from odoo import fields
from odoo.exceptions import UserError
from odoo.osv import expression

from . import opname_core as core

NOTE = ' · '
# Notes this calculation adds itself; they are written again on every run (also the texts of the UI version).
AUTO_NOTES = ('After cut-off: ', 'Setelah cut-off: ', 'Lot replaced after cut-off: ', 'Lot diganti setelah cut-off: ')
OLD_LABEL = {'sesuai': 'Old label, qty matches', 'beda_satuan': 'Label in different UoM (yd/m), qty matches', 'beda': 'Old label, qty differs'}


class OpnameSummary:
    """Compares the scans of one session with the Odoo stock at cut-off.

    Rack mode: every roll is counted in one rack; Odoo rolls of a finished rack that were not counted become "Not Found".
    Area mode: one lot = one roll however often it is read; Odoo rolls of a closed area that were not read become "Not Read".
    A rack count wins over an area read.
    """

    def __init__(self, session):
        self.env = session.env(su=True)
        self.session = session.with_env(self.env)
        self.name = session.x_name
        self.areas = [a.strip() for a in (session.x_area or '').split(',') if a.strip()]
        if not self.areas:
            raise UserError('Area for session %s is not filled in yet.' % self.name)
        self.cut_off = session.x_tanggal or fields.Datetime.now()
        self.Line = self.env['x_stock_opname_line']
        self.counts = {}

    def _count(self, key, number=1):
        if number:
            self.counts[key] = self.counts.get(key, 0) + number

    def _active_lines(self, *domain, order='id'):
        return self.Line.search([('x_name', '=', self.name), ('x_aktif', '=', True), *domain], order=order)

    def run(self):
        self.Line.search([('x_name', '=', self.name), ('x_uuid', '=like', 'rekap:%')]).unlink()
        self.snap = self._snapshot()
        lines = self._active_lines(order='x_waktu, id')
        self._match_old_labels(lines.filtered(lambda l: not l.x_lot_id and l.x_epc))
        area_lines = lines.filtered(lambda l: l.x_mode == 'area')
        rack_lines = lines - area_lines
        self.lot = {line.id: self.snap.origin(line.x_lot_id.id) for line in lines}

        counted = self._compare_racks(rack_lines)
        read = self._compare_areas(area_lines)
        self._explain_tags(area_lines)
        self.Line.create(self._missing_in_racks(counted, read) + self._missing_in_areas(counted | read))
        labels = dict(self.Line._fields['x_status'].selection)
        result = {labels.get(key, key): number for key, number in self.counts.items()}
        result.update(self._add_move_notes())
        early = len(lines.filtered(lambda l: l.x_waktu and l.x_waktu < self.cut_off))
        if early:
            result['WARNING: scanned before cut-off'] = early
        result['Products'] = self._product_summary()
        result['Cut-off'] = (self.cut_off + core.WIB).strftime('%d/%m/%Y %H:%M WIB')
        return result

    def _snapshot(self):
        quants = self.env['stock.quant'].search_read(
            [('location_id.usage', '=', 'internal'), ('lot_id', '!=', False), ('quantity', '!=', 0)],
            ['lot_id', 'location_id', 'product_id', 'quantity'])
        moves = self.env['stock.move.line'].search_read(
            [('state', '=', 'done'), ('date', '>', self.cut_off), ('lot_id', '!=', False),
             '|', ('location_id.usage', '=', 'internal'), ('location_dest_id.usage', '=', 'internal')],
            ['lot_id', 'product_id', 'location_id', 'location_dest_id', 'quantity_product_uom', 'reference', 'date'], order='date desc, id desc')
        location_ids = {m[f][0] for m in moves for f in ('location_id', 'location_dest_id')}
        internal = set(self.env['stock.location'].search([('id', 'in', list(location_ids)), ('usage', '=', 'internal')]).ids)
        return core.Snapshot(quants, moves, internal)

    def _match_old_labels(self, lines):
        if not lines:
            return
        labels = core.OldLabels(self.snap.stock, self.snap.lot_name)
        for line in lines:
            same = labels.same_roll(line.x_epc)
            other = not same and labels.other_piece_format(line.x_epc)
            if not same and not other:
                continue
            lot = self.env['stock.lot'].browse((same or other)[0])
            if same:
                qty, label, note = same[1], '%s.%s' % (lot.name.rsplit('.', 1)[0], same[1]), 'Old label, current lot '
            else:
                qty, label = other[2], '.'.join(lot.name.split('.')[:3] + [other[1], other[2]])
                note = 'Old label (different No.pcs format), current lot '
            line.write({'x_lot_id': lot.id, 'x_lot_name': lot.name, 'x_product_id': lot.product_id.id, 'x_lot_label': label,
                        'x_qty_label': int(qty) / 100.0, 'x_catatan': note + lot.name})

    # Rack mode

    def _compare_racks(self, lines):
        """Write the status of every rack line; return the counted lots."""
        places = {}
        for line in lines:
            if line.x_lot_id:
                places.setdefault(self.lot[line.id], set()).add(line.x_location_id.id)
        for line in lines:
            lot, place = self.lot[line.id], line.x_location_id.id
            stock = self.snap.stock.get(lot, {})
            location, qty = False, 0.0
            if lot and len(places[lot]) > 1:
                status, qty = 'ganda', sum(stock.values())
            elif not stock:
                status = 'tidak_ada_stok'
            elif place in stock:
                location, qty = place, stock[place]
                if abs(line.x_qty_count - qty) < 0.005 or core.compare_qty(line.x_qty_count, qty) == 'beda_satuan':
                    status = 'cocok'
                elif abs(line.x_qty_count - line.x_qty_label) < 0.005 and not line.x_potongan:
                    status = 'label'
                else:
                    status = 'selisih'
            else:
                location = self.snap.main_location(lot)
                status, qty = 'salah_lokasi', stock[location]
            line.write({'x_status': status, 'x_location_odoo_id': location, 'x_qty_odoo': qty,
                        'x_cek_qty': core.compare_qty(line.x_qty_label, qty)})
            self._count(status)
        return set(places)

    def _missing_in_racks(self, counted, read):
        racks = self._locations('selesai', area=False)
        rows = []
        for lot, stock in self.snap.stock.items():
            if lot in counted:
                continue
            for location in set(stock) & set(racks.ids):
                if lot in read:
                    self._count('Rack: already read in area')
                elif any('/%s' % area.lower() in self.snap.location_name[location].lower() for area in self.areas):
                    rows.append(self._missing_vals(lot, location, location, 'rak', 'tidak_ditemukan', 'rekap:%d-%d'))
        return rows

    # Area mode

    def _compare_areas(self, lines):
        """Write the status of every area line; return the lots that were read."""
        first, readers, read_in = {}, {}, {}
        for line in lines:
            key = self._area_key(line)
            first.setdefault(key, line)
            devices = readers.setdefault(key, [])
            if line.x_device and line.x_device not in devices:
                devices.append(line.x_device)
            if line.x_lot_id:
                read_in.setdefault(self.lot[line.id], set()).add(line.x_location_id.id)
        areas = lines.x_location_id
        for line in lines:
            key = self._area_key(line)
            if line != first[key]:
                line.write({'x_status': 'duplikat', 'x_location_odoo_id': False, 'x_qty_odoo': 0.0})
                self._count('duplikat')
                continue
            lot = self.lot[line.id]
            location, qty, check, note = False, 0.0, False, 'Read by: ' + ', '.join(readers[key])
            if not self.snap.stock.get(lot):
                status = 'tidak_ada_stok'
            else:
                location = self.snap.main_location(lot)
                qty = self.snap.stock[lot][location]
                own_area = False
                for area in areas:
                    if self._is_inside(location, area):
                        own_area = area.id
                if own_area == line.x_location_id.id:
                    status = 'terbaca'
                elif own_area and own_area in read_in[lot]:
                    status = 'duplikat'
                    note += ' (read through from the next area; also read in its own area)'
                else:
                    status = 'area_lain'
            if line.x_lot_label:
                check = core.compare_qty(line.x_qty_label, qty)
                note = OLD_LABEL.get(check, 'Old label') + NOTE + note
                if check:
                    self._count(OLD_LABEL[check])
            line.write({'x_status': status, 'x_location_odoo_id': location, 'x_qty_odoo': qty, 'x_cek_qty': check, 'x_catatan': note})
            self._count(status)
        return set(read_in)

    def _area_key(self, line):
        return self.lot[line.id] or 'epc:%s' % (line.x_epc or line.x_lot_name or line.id)

    def _is_inside(self, location_id, area):
        return (self.snap.location_name[location_id] + '/').startswith(area.complete_name + '/')

    def _missing_in_areas(self, found):
        rows = []
        for area in self._locations('selesai', area=True):
            for lot, stock in self.snap.stock.items():
                if lot not in found:
                    rows += [self._missing_vals(lot, location, area.id, 'area', 'tidak_terbaca', 'rekap:a%d-%d')
                             for location in stock if self._is_inside(location, area)]
        return rows

    def _locations(self, state, area):
        records = self.env['x_stock_opname_lokasi'].search([('x_name', '=', self.name), ('x_state', '=', state)])
        return records.filtered(lambda r: (r.x_mode == 'area') == area).x_location_id

    def _missing_vals(self, lot, location, counted_at, mode, status, uuid):
        self._count(status)
        return {
            'x_name': self.name, 'x_uuid': uuid % (lot, location), 'x_mode': mode, 'x_status': status, 'x_aktif': True,
            'x_location_id': counted_at, 'x_location_odoo_id': location, 'x_lot_id': lot, 'x_lot_name': self.snap.lot_name.get(lot),
            'x_product_id': self.snap.lot_product.get(lot), 'x_qty_odoo': self.snap.stock[lot][location], 'x_waktu': fields.Datetime.now()}

    def _explain_tags(self, lines):
        """Why a tag without stock is in the area: delivered, returned, elsewhere, or unknown."""
        tags = lines.filtered(lambda l: l.x_status == 'tidak_ada_stok' and l.x_epc)
        (lines - tags).filtered(lambda l: l.x_status != 'tidak_ada_stok' and (l.x_kategori_tag or l.x_ket_tag)).write(
            {'x_kategori_tag': False, 'x_ket_tag': False})
        if not tags:
            return
        prefixes = {tag.id: core.lot_prefixes(tag.x_epc) for tag in tags}
        names = sorted({p for values in prefixes.values() for p in values})
        lots = self.env['stock.lot']
        for start in range(0, len(names), 80):
            lots |= lots.search(expression.OR([[('name', '=like', name + '%')] for name in names[start:start + 80]]))
        by_prefix, last_move = {}, {}
        for lot in lots:
            by_prefix.setdefault(lot.name.rsplit('.', 1)[0] + '.', []).append(lot)
        for move in self.env['stock.move.line'].search(
                [('lot_id', 'in', lots.ids), ('state', '=', 'done'), ('date', '<=', self.cut_off)], order='date desc, id desc'):
            last_move.setdefault(move.lot_id.id, move)
        categories = dict(self.Line._fields['x_kategori_tag'].selection)
        for tag in tags:
            found = next((by_prefix[p] for p in prefixes[tag.id] if p in by_prefix), [])
            category, remark = self._tag_category(tag, prefixes[tag.id], sorted(found, key=lambda t: -t.id), last_move)
            tag.write({'x_kategori_tag': category, 'x_ket_tag': remark})
            self._count('Tag: ' + categories[category])

    def _tag_category(self, tag, prefixes, lots, last_move):
        if not lots:
            return 'tidak_ada', 'Lot ' + ('.'.join(prefixes[0].split('.')[:2]) if prefixes else tag.x_epc or '')
        in_stock = [t for t in lots if t.id in self.snap.stock]
        moved = [t for t in lots if t.id in last_move]
        lot = in_stock[0] if in_stock else max(moved, key=lambda t: last_move[t.id].date) if moved else lots[0]
        product, move = lot.product_id.display_name or '', last_move.get(lot.id)
        if in_stock:
            return 'stok_lain', self.snap.location_name[self.snap.main_location(lot.id)] + NOTE + product
        usage = move and move.location_dest_id.usage
        if usage == 'customer':
            picking = move.picking_id
            remark = NOTE.join([picking.name or move.reference or '', picking.partner_id.commercial_partner_id.name or '',
                                (move.date + core.WIB).strftime('%d/%m/%Y'), product])
            return 'titipan' if 'TITIPAN' in (picking.note or '').upper() else 'terkirim', remark
        if usage == 'supplier':
            return 'retur', (move.reference or '') + NOTE + product
        if usage and usage not in ('internal', 'transit'):
            return 'virtual', move.location_dest_id.complete_name + NOTE + product
        return 'stok_0', product

    # Results of both modes

    def _add_move_notes(self):
        """Tell which rolls moved or got a new lot after cut-off. The status stays as it was at cut-off."""
        moved = replaced = 0
        for line in self._active_lines(('x_lot_id', '!=', False)):
            lot, notes = line.x_lot_id.id, []
            if lot in self.snap.last_move and line.x_status != 'duplikat':
                notes.append('After cut-off: ' + self.snap.last_move[lot])
                moved += 1
            origin = self.snap.origin(lot)
            if origin != lot:
                notes.append('Lot replaced after cut-off: %s, lot at cut-off %s' % (
                    self.snap.replaced[lot][1], self.snap.lot_name.get(origin) or ''))
                replaced += 1
            kept = [n for n in (line.x_catatan or '').split(NOTE) if n and not n.startswith(AUTO_NOTES)]
            note = NOTE.join(kept + notes)
            if note != (line.x_catatan or ''):
                line.x_catatan = note
        result = {'Moved after cut-off': moved, 'Lot replaced by SMO after cut-off': replaced}
        return {key: number for key, number in result.items() if number}

    def _product_summary(self):
        Produk = self.env['x_stock_opname_produk']
        Produk.search([('x_name', '=', self.name)]).unlink()
        final = {}  # one line per lot, a rack count wins over an area read
        for line in self._active_lines(('x_status', '!=', 'duplikat'), ('x_product_id', '!=', False)):
            key = self.snap.origin(line.x_lot_id.id) or 'line %d' % line.id
            if key not in final or (final[key].x_mode == 'area' and line.x_mode != 'area'):
                final[key] = line
        totals = {}
        for line in final.values():
            status = line.x_status
            odoo = 0.0 if status in ('area_lain', 'tidak_ada_stok') else line.x_qty_odoo
            if status in ('tidak_ditemukan', 'tidak_terbaca'):
                found = 0.0
            elif status in ('terbaca', 'area_lain', 'cocok'):
                # Rolls read by RFID are not measured; a matched label can be in yards while Odoo has meters.
                found = line.x_qty_odoo or line.x_qty_count
            else:
                found = line.x_qty_count
            total = totals.setdefault(line.x_product_id, [0, 0.0, 0, 0.0])
            total[0] += bool(odoo)
            total[1] += odoo
            total[2] += bool(found)
            total[3] += found
        elsewhere = self._stock_elsewhere({p.id for p in totals})
        Produk.create([{
            'x_name': self.name, 'x_product_id': product.id, 'x_kode': product.default_code or '', 'x_uom': product.uom_id.name,
            'x_roll_odoo': rolls, 'x_qty_odoo': round(odoo, 2), 'x_roll_ada': found_rolls, 'x_qty_ada': round(found, 2),
            'x_qty_selisih': round(found - odoo, 2), 'x_qty_lain': round(sum(elsewhere.get(product.id, {}).values()), 2),
            'x_lain': '; '.join('%s: %s' % (k, '{:,.2f}'.format(v)) for k, v in sorted(elsewhere.get(product.id, {}).items())),
        } for product, (rolls, odoo, found_rolls, found) in totals.items()])
        return len(totals)

    def _stock_elsewhere(self, product_ids):
        """{product: {warehouse area: qty}} outside the areas of this session."""
        result = {}
        for lot, stock in self.snap.stock.items():
            product = self.snap.lot_product.get(lot)
            if product not in product_ids:
                continue
            for location, qty in stock.items():
                name = self.snap.location_name[location]
                parts = name.split('/')
                area = parts[2] if name.startswith('WH/Stock/') and len(parts) > 2 else parts[0]
                if area not in self.areas:
                    areas = result.setdefault(product, {})
                    areas[area] = areas.get(area, 0.0) + qty
        return result
