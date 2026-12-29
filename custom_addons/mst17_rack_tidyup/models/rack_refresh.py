from collections import defaultdict
from datetime import datetime, timedelta

from odoo import fields, models

WIB = timedelta(hours=7)
RFID = 'Unknown RFID tag '
ROLL_TOTALS = ('x_roll_odoo', 'x_roll_scan', 'x_roll_match', 'x_not_found', 'x_wrong', 'x_nostock')
GSHEET = {'verified': 'Matches GSheet', 'empty': 'Empty in GSheet', 'changed': 'Does not match GSheet',
          'not_verified': 'Not verified in GSheet', 'missing': 'Not scanned in GSheet'}


class RackBin(models.Model):
    _inherit = 'x_rapi_zone'

    def _x_refresh(self, only=()):
        """Compare the MST Mobile scans with the Odoo stock per bin. Stock is only read.
        only = bin ids to calculate, empty = all bins (also used by the scheduled action)."""
        Bin = self.sudo().browse()
        subset = [('id', 'in', list(only))] if only else []
        for _session, bins in Bin.search(subset).grouped('x_session').items():
            bins._x_compare()
        Bin._x_scan_plan(subset)
        Bin.env['x_rapi_session'].search([])._x_dashboard()

    # ---- scans against stock, bins of one session ----

    def _x_compare(self):
        env, session, bin_ids = self.env, self[0].x_session, self.x_location_id.ids
        now = fields.Datetime.now()
        rescan_days = int(env['ir.config_parameter'].get_param('x_rapi.rescan_days') or 14)
        status = {row['x_location_id'][0]: row for row in env['x_stock_opname_lokasi'].search_read(
            [('x_name', '=', session), ('x_mode', '=', 'rak'), ('x_location_id', 'in', bin_ids)],
            ['x_location_id', 'x_state', 'write_date', 'x_device'], order='id')}
        scan, scan_time, unknown = self._x_scans(session, bin_ids)
        stock = self._x_stock(bin_ids)
        scanned = set().union(*scan.values())
        where = {row['lot_id'][0]: row for row in env['stock.quant'].search_read(
            [('lot_id', 'in', list(scanned)), ('location_id.usage', '=', 'internal'), ('quantity', '>', 0)],
            ['lot_id', 'location_id', 'quantity', 'product_id'], order='quantity')} if scanned else {}
        since = min((row['write_date'] for row in status.values()), default=None)
        left, came, by_app, app_moved, shipped = self._x_movements(bin_ids, scanned, since)
        hints = self._x_hints(unknown, scan, stock)
        first_scan = {}
        for (loc, _lot), when in scan_time.items():
            first_scan[loc] = min(first_scan.get(loc, when), when)

        env['x_rapi_line'].search([('x_zone_id', 'in', self.ids), ('x_kind', 'not in', ['gs_missing', 'gs_extra'])]).unlink()
        lines = []
        for rack_bin in self:
            loc = rack_bin.x_location_id.id
            here, seen, labels, row = stock[loc], scan[loc], unknown[loc], status.get(loc)
            expected = set(here)
            vals = {'x_roll_odoo': len(here), 'x_qty_odoo': sum(qty for qty, _product in here.values()), 'x_refresh': now,
                    'x_roll_scan': len(seen) + len(labels), 'x_roll_match': len(seen & expected), 'x_not_found': 0, 'x_wrong': 0,
                    'x_nostock': 0, 'x_arrived': 0, 'x_moved': 0, 'x_scan_date': row and row['write_date'],
                    'x_device': row and row['x_device'], 'x_note': False}
            if not row or row['x_state'] != 'selesai':
                vals['x_state'] = 'scanning' if row else 'todo'
            else:
                done = row['write_date']
                start = min(first_scan.get(loc, done), done)  # the bin can be saved much later than the scan started

                def gone(lot):
                    """Moved out or delivered after it was scanned here."""
                    when = min(done, scan_time.get((loc, lot)) or done)
                    return any(moment and moment > when for moment in (
                        left.get((loc, lot)), app_moved.get(lot), lot not in where and shipped.get(lot)))

                moved = {lot for lot in seen - expected if gone(lot)}
                late = {lot for lot in expected - seen if (loc, lot) in came and came[loc, lot] > start}
                accepted = {lot for lot in late if by_app[loc, lot]}
                arrived = late - accepted
                not_found = expected - seen - late
                extra = seen - expected - moved
                wrong = {lot for lot in extra if lot in where}
                no_stock = extra - wrong
                stale = (now - done).days > rescan_days
                vals.update({'x_not_found': len(not_found), 'x_wrong': len(wrong), 'x_nostock': len(no_stock) + len(labels),
                             'x_arrived': len(arrived), 'x_moved': len(moved), 'x_roll_match': len(seen & expected) + len(accepted)})
                if accepted:
                    vals['x_note'] = '%d roll(s) arrived via Pindah Rak after the scan (accepted)' % len(accepted)
                if labels:
                    vals['x_note'] = '%d scanned label(s)/tag(s) without a lot in Odoo' % len(labels)
                    old = sum(hints.get((loc, label), '').startswith('probably') for label in labels)
                    if old:
                        vals['x_note'] += ('. %d of them probably an old/second label or tag of a roll in this bin: check the roll, '
                                           'remove the old one, then rescan (see Rolls to Fix)' % old)
                if arrived or stale:
                    vals['x_state'] = 'rescan'
                    vals['x_note'] = 'Scan older than %d days' % rescan_days if stale \
                        else '%d roll(s) arrived after the scan' % len(arrived)
                else:
                    vals['x_state'] = 'issue' if not_found or extra or labels else 'ok'

                for kind, lots in (('not_found', not_found), ('arrived', arrived)):
                    lines += [{'x_zone_id': rack_bin.id, 'x_kind': kind, 'x_lot_id': lot, 'x_qty': here[lot][0],
                               'x_product_id': here[lot][1], 'x_location_now_id': loc} for lot in lots]
                lines += [{'x_zone_id': rack_bin.id, 'x_kind': 'wrong', 'x_lot_id': lot, 'x_qty': where[lot]['quantity'],
                           'x_product_id': where[lot]['product_id'][0], 'x_location_now_id': where[lot]['location_id'][0]} for lot in wrong]
                lines += [{'x_zone_id': rack_bin.id, 'x_kind': 'nostock', 'x_lot_id': lot} for lot in no_stock]
                lines += [{'x_zone_id': rack_bin.id, 'x_kind': 'nostock', 'x_name': label + (
                    ' (%s)' % hints[loc, label] if (loc, label) in hints else '')} for label in labels]
                lines += [{'x_zone_id': rack_bin.id, 'x_kind': 'moved', 'x_lot_id': lot,
                           'x_location_now_id': lot in where and where[lot]['location_id'][0]} for lot in moved]
            vals.update({'x_n_ok': int(vals['x_state'] == 'ok'), 'x_n_open': int(vals['x_state'] != 'ok')})
            rack_bin.write(vals)
        names = self._x_lot_names({line['x_lot_id'] for line in lines if line.get('x_lot_id')})
        for line in lines:
            if line.get('x_lot_id'):
                line['x_name'] = names.get(line['x_lot_id'], '')
        env['x_rapi_line'].create(lines)

    def _x_lot_names(self, lot_ids):
        return {row['id']: row['name'] for row in self.env['stock.lot'].search_read([('id', 'in', list(lot_ids))], ['name'])} \
            if lot_ids else {}

    def _x_scans(self, session, bin_ids):
        """Lots scanned per bin, the time of each scan, and the labels / tags without a lot in Odoo."""
        scan, scan_time, unknown = defaultdict(set), {}, defaultdict(set)
        rows = [row for row in self.env['x_stock_opname_line'].search_read(
            [('x_name', '=', session), ('x_mode', '=', 'rak'), ('x_aktif', '=', True), ('x_location_id', 'in', bin_ids)],
            ['x_location_id', 'x_lot_id', 'x_lot_name', 'x_epc', 'x_uuid', 'x_waktu', 'create_date'])
            if not (row['x_uuid'] or '').startswith('rekap:')]  # rows made by the opname summary
        no_lot = {row['x_lot_name'] for row in rows if row['x_lot_name'] and not row['x_lot_id']}
        by_name = {row['name']: row['id'] for row in self.env['stock.lot'].search_read(
            [('name', 'in', list(no_lot))], ['name'])} if no_lot else {}
        for row in rows:
            loc, name = row['x_location_id'][0], row['x_lot_name']
            if row['x_lot_id']:
                scan[loc].add(row['x_lot_id'][0])
                scan_time[loc, row['x_lot_id'][0]] = row['x_waktu'] or row['create_date']
            elif name in by_name:
                scan[loc].add(by_name[name])
            else:
                unknown[loc].add(name or RFID + (row['x_epc'] or '?'))
        return scan, scan_time, unknown

    def _x_stock(self, bin_ids):
        """{bin: {lot: (qty, product)}}"""
        stock = defaultdict(dict)
        for row in self.env['stock.quant'].search_read(
                [('location_id', 'in', bin_ids), ('quantity', '>', 0), ('lot_id', '!=', False)],
                ['location_id', 'lot_id', 'quantity', 'product_id']):
            here, lot = stock[row['location_id'][0]], row['lot_id'][0]
            here[lot] = ((here[lot][0] if lot in here else 0) + row['quantity'], row['product_id'][0])
        return stock

    def _x_movements(self, bin_ids, scanned, since):
        """Last time a roll left / came into a bin, came with Pindah Rak (MST Mobile), was moved by it, or was delivered."""
        left, came, by_app, app_moved, shipped = {}, {}, {}, {}, {}
        if not since:
            return left, came, by_app, app_moved, shipped
        MoveLine = self.env['stock.move.line']
        done, picking_type = [('state', '=', 'done'), ('date', '>=', since)], self._x_picking_type()
        rows = MoveLine.search_read(
            done + [('lot_id', '!=', False), '|', ('location_id', 'in', bin_ids), ('location_dest_id', 'in', bin_ids)],
            ['lot_id', 'location_id', 'location_dest_id', 'date', 'picking_id'])
        app = set(self.env['stock.picking'].search([
            ('id', 'in', list({row['picking_id'][0] for row in rows if row['picking_id']})),
            ('picking_type_id', '=', picking_type.id), ('origin', '=like', 'MST Mobile %')]).ids)
        for row in rows:
            lot, date = row['lot_id'][0], row['date']
            source, dest = (row['location_id'][0], lot), (row['location_dest_id'][0], lot)
            left[source] = max(left.get(source, date), date)
            if dest not in came or date >= came[dest]:
                came[dest], by_app[dest] = date, bool(row['picking_id']) and row['picking_id'][0] in app
        if scanned:
            rolls = done + [('lot_id', 'in', list(scanned))]
            app_moved = {lot.id: date for lot, date in MoveLine._read_group(
                rolls + [('picking_id.picking_type_id', '=', picking_type.id), ('picking_id.origin', '=like', 'MST Mobile %')],
                ['lot_id'], ['date:max'])}
            shipped = {lot.id: date for lot, date in MoveLine._read_group(
                rolls + [('location_id.usage', '=', 'internal'), ('location_dest_id.usage', 'in', ['customer', 'supplier'])],
                ['lot_id'], ['date:max'])}
        return left, came, by_app, app_moved, shipped

    def _x_hints(self, unknown, scan, stock):
        """{(bin, label): text} with the roll in the bin that an unknown label / tag most likely belongs to."""
        in_bin = {loc: set(stock[loc]) | scan[loc] for loc in unknown}
        names, hints = self._x_lot_names(set().union(*in_bin.values())), {}
        for loc, labels in unknown.items():
            rolls = sorted(names[lot] for lot in in_bin[loc] if lot in names)
            for label in labels:
                if label.startswith(RFID):
                    tag = label[len(RFID):]
                    same = [roll for roll in rolls if self._x_same_po_product(roll, tag.lstrip('0'))]
                    if same:
                        # Tags 0001<PO><product><date><seq> are an old print format; others can be a real roll not in Odoo yet.
                        hints[loc, label] = '%s, same PO + product as %s' % (
                            'probably old/second tag' if tag.startswith('0001') else 'check the roll label',
                            same[0] if len(same) == 1 else '%d rolls in this bin' % len(same))
                else:
                    same = [roll for roll in rolls if roll != label and roll.endswith('-' + label)]
                    if same:
                        hints[loc, label] = 'probably old label, roll is now %s' % same[0]
        return hints

    def _x_same_po_product(self, roll, tag):
        parts = roll.split('.')
        if len(parts) < 3:
            return False
        key = ''.join(char for char in parts[0] if char.isdigit()).lstrip('0') + parts[1]
        return len(key) >= 11 and tag.startswith(key)

    # ---- order for the bins that are not scanned yet ----

    def _x_scan_plan(self, subset):
        """Priority from the GSheet result, the movements since x_rapi.plan_since and the reserved rolls."""
        since = datetime.strptime(self.env['ir.config_parameter'].get_param('x_rapi.plan_since') or '2026-12-01', '%Y-%m-%d')
        self.search(subset + [('x_state', '!=', 'todo'), ('x_plan', '!=', False)]).write(
            {'x_plan': False, 'x_plan_reason': False, 'x_plan_beam': 0})
        bins = self.search(subset + [('x_state', '=', 'todo')])
        bin_ids, last_move = bins.x_location_id.ids, {}
        for field in ('location_id', 'location_dest_id'):
            for location, date in self.env['stock.move.line']._read_group(
                    [('state', '=', 'done'), ('date', '>=', since - WIB), (field, 'in', bin_ids)], [field], ['date:max']):
                last_move[location.id] = max(last_move.get(location.id, date), date)
        rolls, reserved = defaultdict(set), defaultdict(set)
        for quant in self.env['stock.quant'].search_read(
                [('location_id', 'in', bin_ids), ('quantity', '>', 0)], ['location_id', 'lot_id', 'reserved_quantity']):
            loc, lot = quant['location_id'][0], quant['lot_id'] and quant['lot_id'][0]
            rolls[loc].add(lot)
            if quant['reserved_quantity'] > 0:
                reserved[loc].add(lot)

        plan, first = {}, defaultdict(int)
        for rack_bin in bins:
            loc = rack_bin.x_location_id.id
            movement = 'last movement %s' % (last_move[loc] + WIB).strftime('%d %b %Y') if loc in last_move \
                else 'no movement since %s' % since.strftime('%d %b %Y')
            reason = '%s, %s' % (GSHEET.get(rack_bin.x_gs_kat, 'Not in GSheet'), movement)
            if loc not in rolls:
                plan[rack_bin] = '5', 'No stock in Odoo: check that the bin is empty'
            elif loc in reserved:
                plan[rack_bin] = '4', '%d of %d rolls reserved, content will change' % (len(reserved[loc]), len(rolls[loc]))
            elif rack_bin.x_gs_kat != 'verified':
                plan[rack_bin] = '3', reason
            elif loc in last_move:
                plan[rack_bin] = '2', reason
            else:
                plan[rack_bin] = '1', reason
                first[rack_bin.x_session, rack_bin.x_beam] += 1
        for rack_bin, (priority, reason) in plan.items():
            loc = rack_bin.x_location_id.id
            vals = {'x_plan': priority, 'x_plan_reason': reason, 'x_last_move': last_move.get(loc, False),
                    'x_reserved': len(reserved.get(loc, ()))}
            if not subset:  # a part of the bins can not give the number per beam
                vals['x_plan_beam'] = first.get((rack_bin.x_session, rack_bin.x_beam), 0)
            if any(rack_bin[name] != value for name, value in vals.items()):
                rack_bin.write(vals)


class RackSession(models.Model):
    _inherit = 'x_rapi_session'

    def _x_dashboard(self):
        now = fields.Datetime.now()
        for session in self:
            rows = self.env['x_rapi_zone'].search_read(
                [('x_session', '=', session.x_session)], ['x_state', 'x_beam', 'x_gs_kat', *ROLL_TOTALS])
            count = {state: 0 for state in ('todo', 'scanning', 'issue', 'rescan', 'ok')}
            beams = {}
            for row in rows:
                count[row['x_state'] or 'todo'] += 1
                beams[row['x_beam']] = beams.get(row['x_beam'], True) and row['x_state'] == 'ok'
            gsheet_ok, total = sum(row['x_gs_kat'] == 'verified' for row in rows), len(rows) or 1
            session.write({
                'x_n_bin': len(rows), 'x_refresh': now, 'x_n_beam': len(beams), 'x_n_beam_done': sum(beams.values()),
                'x_gs_ok': gsheet_ok, 'x_gs_bad': len(rows) - gsheet_ok,
                'x_pct_scanned': 100.0 * (count['issue'] + count['rescan'] + count['ok']) / total,
                'x_pct_ok': 100.0 * count['ok'] / total,
                **{'x_n_%s' % state: number for state, number in count.items()},
                **{name: sum(row[name] for row in rows) for name in ROLL_TOTALS}})
