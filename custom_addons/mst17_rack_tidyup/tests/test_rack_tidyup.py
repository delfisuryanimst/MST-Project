from datetime import datetime, timedelta

from odoo.exceptions import AccessError, UserError
from odoo.tests import new_test_user, tagged
from odoo.tests.common import TransactionCase


@tagged('post_install', '-at_install')
class TestRackTidyup(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.wh = cls.env['stock.warehouse'].search([('company_id', '=', cls.env.company.id)], limit=1)
        Location = cls.env['stock.location']
        cls.area = Location.create({'name': 'RT0100', 'location_id': cls.wh.lot_stock_id.id})
        cls.loc1, cls.loc2, cls.dicari = Location.create(
            [{'name': name, 'location_id': cls.area.id} for name in ('RT-1', 'RT-2', 'DICARI')])
        cls.move_type = cls.env['stock.picking.type'].create({
            'name': 'Rack Move', 'code': 'internal', 'sequence_code': 'MOVE', 'warehouse_id': cls.wh.id,
            'default_location_src_id': cls.wh.lot_stock_id.id, 'default_location_dest_id': cls.wh.lot_stock_id.id})
        cls.env['ir.config_parameter'].set_param('x_rapi.move_type_id', cls.move_type.id)
        cls.product = cls.env['product.product'].create(
            {'name': 'RT Fabric', 'type': 'product', 'tracking': 'lot', 'default_code': 'RTFABRIC'})
        cls.bin1, cls.bin2 = cls.env['x_rapi_zone'].create([
            {'x_name': loc.name, 'x_location_id': loc.id, 'x_session': 'RT', 'x_gudang': 'L0100', 'x_beam': 'B1', 'x_sort': loc.name,
             'x_gs_kat': 'verified'} for loc in (cls.loc1, cls.loc2)])
        cls.session = cls.env['x_rapi_session'].create({'x_name': 'L0100', 'x_session': 'RT', 'x_root_id': cls.area.id})
        groups = 'stock.group_stock_user,mst17_stock_opname.group_opname_coordinator'
        cls.coordinator = new_test_user(cls.env, 'rt_coordinator', groups=groups)
        cls.stock_user = new_test_user(cls.env, 'rt_stock', groups='stock.group_stock_user')
        cls.now = datetime.now().replace(microsecond=0)
        cls.scan_time = cls.now - timedelta(days=2)

    def _roll(self, name, loc=None, qty=10):
        lot = self.env['stock.lot'].create({'name': name, 'product_id': self.product.id})
        if loc:
            self.env['stock.quant']._update_available_quantity(self.product, loc, qty, lot_id=lot)
        return lot

    def _scan(self, loc, lots=(), labels=(), state='selesai', when=None, epc=()):
        when = when or self.scan_time
        base = {'x_name': 'RT', 'x_mode': 'rak', 'x_location_id': loc.id, 'x_aktif': True, 'x_waktu': when}
        self.env['x_stock_opname_line'].create(
            [{**base, 'x_lot_id': lot.id, 'x_lot_name': lot.name} for lot in lots] + [{**base, 'x_lot_name': label} for label in labels]
            + [{**base, 'x_epc': tag} for tag in epc])
        status = self.env['x_stock_opname_lokasi'].create(
            {'x_name': 'RT', 'x_mode': 'rak', 'x_location_id': loc.id, 'x_state': state, 'x_device': 'HP1'})
        self.env.flush_all()
        self.env.cr.execute('UPDATE x_stock_opname_lokasi SET write_date = %s WHERE id = %s', (when, status.id))
        self.env.invalidate_all()
        return status

    def _move(self, lot, source, dest, origin='Test', when=None):
        qty = 10
        picking = self.env['stock.picking'].create({
            'picking_type_id': self.move_type.id, 'location_id': source.id, 'location_dest_id': dest.id, 'origin': origin,
            'move_ids': [(0, 0, {'name': 'rt', 'product_id': self.product.id, 'product_uom': self.product.uom_id.id, 'product_uom_qty': qty,
                                 'location_id': source.id, 'location_dest_id': dest.id})]})
        self.env['stock.move.line'].create({
            'move_id': picking.move_ids.id, 'picking_id': picking.id, 'product_id': self.product.id, 'lot_id': lot.id, 'quantity': qty,
            'product_uom_id': self.product.uom_id.id, 'picked': True, 'location_id': source.id, 'location_dest_id': dest.id})
        picking.with_context(skip_backorder=True).button_validate()
        self.assertEqual(picking.state, 'done')
        if when:
            picking.move_line_ids.date = when
        return picking

    def _kinds(self, rack_bin):
        return sorted((line.x_kind, line.x_name) for line in rack_bin.x_line_ids)

    def _where(self, lot):
        return self.env['stock.quant'].search(
            [('lot_id', '=', lot.id), ('location_id.usage', '=', 'internal'), ('quantity', '>', 0)]).location_id

    def test_01_not_scanned_scanning_matched(self):
        lot = self._roll('RT-A', self.loc1)
        self.bin1.with_user(self.stock_user).action_x_refresh()
        self.assertEqual((self.bin1.x_state, self.bin1.x_roll_odoo, self.bin1.x_n_open), ('todo', 1, 1))
        status = self._scan(self.loc1, lot, state='berjalan')
        self.bin1._x_refresh()
        self.assertEqual(self.bin1.x_state, 'scanning')
        status.x_state = 'selesai'
        self.bin1._x_refresh()
        self.assertEqual((self.bin1.x_state, self.bin1.x_roll_match, self.bin1.x_n_ok, self.bin1.x_device), ('ok', 1, 1, 'HP1'))
        self.assertFalse(self.bin1.x_plan)

    def test_02_differences(self):
        here, missing, other = self._roll('RT-A', self.loc1), self._roll('RT-B', self.loc1), self._roll('RT-C', self.loc2)
        self._scan(self.loc1, here + other + self._roll('RT-D'), ['STRANGE'])
        self.bin1._x_refresh()
        self.assertEqual(self._kinds(self.bin1), [
            ('nostock', 'RT-D'), ('nostock', 'STRANGE'), ('not_found', 'RT-B'), ('wrong', 'RT-C')])
        self.assertEqual(self.bin1.x_state, 'issue')
        self.assertEqual((self.bin1.x_roll_scan, self.bin1.x_roll_match, self.bin1.x_nostock), (4, 1, 2))
        self.assertEqual(self.bin1.x_line_ids.filtered(lambda l: l.x_kind == 'wrong').x_location_now_id, self.loc2)
        self.assertEqual(self.bin1.x_line_ids.filtered(lambda l: l.x_kind == 'not_found').x_lot_id, missing)

    def test_03_arrived_after_scan(self):
        lot, accepted = self._roll('RT-A', self.loc2), self._roll('RT-B', self.loc2)
        self._scan(self.loc1)
        self._move(accepted, self.loc2, self.loc1, 'MST Mobile 1')
        self.bin1._x_refresh()
        self.assertEqual((self.bin1.x_state, self.bin1.x_roll_match), ('ok', 1))
        self.assertIn('accepted', self.bin1.x_note)
        self._move(lot, self.loc2, self.loc1)
        self.bin1._x_refresh()
        self.assertEqual((self.bin1.x_state, self.bin1.x_arrived), ('rescan', 1))
        self.assertEqual(self._kinds(self.bin1), [('arrived', 'RT-A')])

    def test_04_moved_out_and_old_scan(self):
        lot = self._roll('RT-A', self.loc1)
        status = self._scan(self.loc1, lot)
        self._move(lot, self.loc1, self.loc2)
        self.bin1._x_refresh()
        self.assertEqual((self.bin1.x_state, self._kinds(self.bin1)), ('ok', [('moved', 'RT-A')]))
        self.env.flush_all()
        self.env.cr.execute('UPDATE x_stock_opname_lokasi SET write_date = %s WHERE id = %s', (self.now - timedelta(days=20), status.id))
        self.env.invalidate_all()
        self.bin1._x_refresh()
        self.assertEqual((self.bin1.x_state, self.bin1.x_note), ('rescan', 'Scan older than 14 days'))

    def test_05_hints(self):
        lot = self._roll('PO12345.6789012.A-77', self.loc1)
        self._scan(self.loc1, lot, ['77'], epc=['0001234567890125555', '99'])
        self.bin1._x_refresh()
        names = self.bin1.x_line_ids.mapped('x_name')
        self.assertIn('77 (probably old label, roll is now PO12345.6789012.A-77)', names)
        self.assertIn('Unknown RFID tag 99', names)
        self.assertIn('Unknown RFID tag 0001234567890125555 (probably old/second tag, same PO + product as PO12345.6789012.A-77)', names)
        self.assertIn('2 of them probably', self.bin1.x_note)

    def test_06_move_not_found(self):
        lost, reserved, left = self._roll('RT-A', self.loc1), self._roll('RT-B', self.loc1), self._roll('RT-C', self.loc1)
        self._scan(self.loc1)
        self.bin1._x_refresh()
        self.env['stock.quant']._update_reserved_quantity(self.product, self.loc1, 10, lot_id=reserved)
        self._move(left, self.loc1, self.loc2)  # after the refresh: the roll is not lost
        action = self.bin1.with_user(self.coordinator).action_x_move_not_found()
        self.assertEqual([self._where(lot) for lot in (lost, reserved, left)], [self.dicari, self.loc1, self.loc2])
        message = action['params']['message']
        self.assertIn('RT-B: reserved in another transfer', message)
        self.assertIn('RT-C: now in RT-2', message)
        picking = self.env['stock.picking'].search([('origin', '=', 'Rack Tidy-up RT-1')])
        self.assertEqual((len(picking), picking.state, len(picking.move_line_ids)), (1, 'done', 1))
        self.assertEqual(self._kinds(self.bin1), [('not_found', 'RT-B')])

    def test_07_not_found_guards(self):
        lot = self._roll('RT-A', self.loc2)
        self._move(lot, self.loc2, self.loc1, when=self.scan_time - timedelta(hours=3))
        self._scan(self.loc1)
        self.bin1._x_refresh()
        self.assertEqual(self._kinds(self.bin1), [('not_found', 'RT-A')])
        self.assertIn('less than 24 hours', self.bin1.action_x_move_not_found()['params']['message'])
        self.env['x_stock_opname_line'].create({
            'x_name': 'RT', 'x_mode': 'rak', 'x_location_id': self.loc1.id, 'x_aktif': True, 'x_lot_name': '1.RTFABRIC.2', 'x_waktu': self.scan_time})
        self.bin1._x_refresh()
        self.assertIn('unknown label/tag of the same product', self.bin1.action_x_move_not_found()['params']['message'])
        self.assertEqual(self._where(lot), self.loc1)

    def test_08_move_wrong(self):
        lot, touched = self._roll('RT-A', self.loc2), self._roll('RT-B', self.loc2)
        self._scan(self.loc1, lot + touched)
        self._move(touched, self.loc2, self.dicari)
        self._move(lot, self.loc2, self.dicari, 'Rack Tidy-up RT-2')
        self.bin1._x_refresh()
        message = self.bin1.with_user(self.coordinator).action_x_move_wrong()['params']['message']
        self.assertEqual((self._where(lot), self._where(touched)), (self.loc1, self.dicari))
        self.assertIn('RT-B (moved by a transfer after it was scanned here)', message)

    def test_09_only_discrepancy_and_rights(self):
        with self.assertRaises(UserError):
            self.bin1.action_x_move_wrong()
        for name in ('action_x_move_wrong', 'action_x_move_not_found', 'action_x_rescan'):
            with self.assertRaises(AccessError):
                getattr(self.bin1.with_user(self.stock_user), name)()
        with self.assertRaises(AccessError):
            self.env['x_rapi_zone'].with_user(new_test_user(self.env, 'rt_none')).action_x_refresh()

    def test_10_rescan(self):
        status = self._scan(self.loc1, self._roll('RT-A', self.loc1))
        self.bin1._x_refresh()
        self.bin1.with_user(self.coordinator).action_x_rescan()
        self.assertEqual((status.x_state, self.bin1.x_state, self.bin1.x_roll_scan), ('dibuka', 'scanning', 0))
        self.assertFalse(self.env['x_stock_opname_line'].search([('x_name', '=', 'RT'), ('x_aktif', '=', True)]))

    def test_11_plan_and_dashboard(self):
        self._roll('RT-A', self.loc1)
        self.env['ir.config_parameter'].set_param('x_rapi.plan_since', self.now.strftime('%Y-%m-%d'))
        self.bin1._x_refresh()
        self.assertEqual((self.bin1.x_plan, self.bin2.x_plan, self.bin1.x_plan_beam), ('1', '5', 1))
        self.bin1.x_gs_kat = 'changed'
        self.bin1._x_refresh()
        self.assertEqual(self.bin1.x_plan, '3')
        self._scan(self.loc2)
        self.bin1._x_refresh()
        self.assertEqual((self.session.x_n_bin, self.session.x_n_ok, self.session.x_pct_ok, self.session.x_n_beam_done), (2, 1, 50, 0))
        action = self.session.with_context(rapi_state='todo').action_x_open_bins()
        self.assertEqual(action['name'], 'L0100 - Not Scanned')
        self.assertEqual(self.env['x_rapi_zone'].search(action['domain']), self.bin1)
        self.env.ref('mst17_rack_tidyup.cron_rack_refresh').method_direct_trigger()

    def test_12_gsheet_lines_stay(self):
        self.env['x_rapi_line'].create({'x_zone_id': self.bin1.id, 'x_kind': 'gs_missing', 'x_name': 'OLD'})
        self.bin1._x_refresh()
        self.assertEqual(self.bin1.x_gs_line_ids.x_name, 'OLD')
        self.assertFalse(self.bin1.x_line_ids)

    def test_13_parse_bin_names(self):
        expected = {
            'A.R01.B02.C1': ('rack', 'A.R01', 'A.R01.B02', '0|A|001|002|C|1'),
            'AU-01.2': ('au', 'AU', 'AU-01', '1|AU-01|002|000||0'),
            'GBL-10': ('gbl', 'GBL', 'GBL-10', '2|GBL-10|000|000||0'),
            'LORONG.A.R01-R02': ('corridor', 'LORONG', 'LORONG.A.R01-R02', '3|LORONG.A.R01-R02|000|000||0'),
            'Zone 1': ('other', 'Other', 'Zone 1', '4|Zone 1|000|000||0')}
        for name, values in expected.items():
            vals = self.env['x_rapi_load']._x_parse(name)
            self.assertEqual(tuple(vals[key] for key in ('x_jenis', 'x_rack', 'x_beam', 'x_sort')), values)

    def test_14_load_bins(self):
        Load, Bin = self.env['x_rapi_load'].with_user(self.coordinator), self.env['x_rapi_zone']
        load = Load.create({'x_root_id': self.area.id})
        self.assertRegex(load.x_session, r'^RAPI-RT0100/\d{4}-\d\d$')
        load.action_x_load()
        bins = Bin.search([('x_session', '=', load.x_session)])
        self.assertEqual(bins.x_location_id, self.loc1 + self.loc2)  # not DICARI
        self.assertEqual(set(bins.mapped('x_state')), {'todo'})
        card = self.env['x_rapi_session'].search([('x_session', '=', load.x_session)])
        self.assertEqual((card.x_name, card.x_root_id, card.x_n_bin), ('RT0100', self.area, 2))
        self.env['stock.location'].create({'name': 'RT-3', 'location_id': self.area.id})
        self.assertIn('1 bin(s) added, 2 already there', load.action_x_load()['params']['message'])
        self.assertEqual(Bin.search_count([('x_session', '=', load.x_session)]), 3)
        self.assertEqual(self.env['x_rapi_session'].search_count([('x_session', '=', load.x_session)]), 1)

    def test_15_load_refused(self):
        Load = self.env['x_rapi_load']
        with self.assertRaises(UserError):  # no bins
            Load.create({'x_root_id': self.loc1.id}).action_x_load()
        with self.assertRaises(UserError):  # session of another area
            Load.create({'x_root_id': self.area.location_id.id, 'x_session': 'RT'}).action_x_load()
        with self.assertRaises(AccessError):
            Load.with_user(self.stock_user).create({'x_root_id': self.area.id})
