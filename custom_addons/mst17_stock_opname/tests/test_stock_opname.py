from datetime import datetime, timedelta

from odoo.exceptions import AccessError, UserError
from odoo.tests import new_test_user, tagged
from odoo.tests.common import TransactionCase

from ..models import opname_core as core

CUT_OFF = datetime(2020, 11, 25, 2)


@tagged('post_install', '-at_install')
class TestStockOpname(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Location = cls.env['stock.location']
        cls.stock = cls.env['stock.warehouse'].search([('company_id', '=', cls.env.company.id)], limit=1).lot_stock_id
        cls.area = Location.create({'name': 'LTEST', 'location_id': cls.stock.id, 'usage': 'internal'})
        cls.rack_a, cls.rack_b = Location.create([{'name': n, 'location_id': cls.area.id, 'usage': 'internal'} for n in ('A1', 'B1')])
        cls.other = Location.create({'name': 'LOTHER', 'location_id': cls.stock.id, 'usage': 'internal'})
        cls.customer = cls.env.ref('stock.stock_location_customers')
        cls.product = cls.env['product.product'].create({
            'name': 'Opname Fabric', 'default_code': 'OPN1', 'type': 'product', 'tracking': 'lot'})
        cls.session = cls.env['x_stock_opname'].create({'x_name': 'SO-TEST', 'x_area': 'LTEST', 'x_tanggal': CUT_OFF})
        cls.coordinator = new_test_user(cls.env, 'opname_coord', groups='stock.group_stock_user,mst17_stock_opname.group_opname_coordinator')
        cls.stock_user = new_test_user(cls.env, 'opname_user', groups='stock.group_stock_user')

    def _lot(self, piece, qty=0, location=None, prefix='P00123.45678901.02'):
        lot = self.env['stock.lot'].create({
            'name': '%s.%04d.%05d' % (prefix, piece, round(qty * 100)), 'product_id': self.product.id, 'company_id': self.env.company.id})
        if qty:
            self.env['stock.quant']._update_available_quantity(self.product, location or self.rack_a, qty, lot_id=lot)
        return lot

    def _move(self, lot, qty, source, dest, when, reference='WH/OUT/1'):
        move = self.env['stock.move'].create({
            'name': reference, 'product_id': self.product.id, 'product_uom_qty': qty, 'location_id': source.id, 'location_dest_id': dest.id,
            'move_line_ids': [(0, 0, {'product_id': self.product.id, 'lot_id': lot.id, 'quantity': qty, 'picked': True,
                                      'location_id': source.id, 'location_dest_id': dest.id})]})
        move._action_confirm(merge=False)
        move.picked = True
        move._action_done()
        self.assertEqual(move.state, 'done')
        move.move_line_ids.date = when

    def _scan(self, lot, location, qty=0, mode='rak', **vals):
        return self.env['x_stock_opname_line'].create({
            'x_name': 'SO-TEST', 'x_aktif': True, 'x_mode': mode, 'x_location_id': location.id, 'x_lot_id': lot and lot.id,
            'x_product_id': lot and lot.product_id.id, 'x_qty_count': qty, 'x_waktu': CUT_OFF + timedelta(hours=1), **vals})

    def _close(self, location, mode='rak'):
        self.env['x_stock_opname_lokasi'].create({
            'x_name': 'SO-TEST', 'x_location_id': location.id, 'x_state': 'selesai', 'x_mode': mode})

    def _calculate(self):
        self.session.with_user(self.coordinator).action_x_calculate()

    def _product_row(self):
        return self.env['x_stock_opname_produk'].search([('x_name', '=', 'SO-TEST'), ('x_product_id', '=', self.product.id)])

    def _missing(self):
        return self.env['x_stock_opname_line'].search([('x_name', '=', 'SO-TEST'), ('x_uuid', '=like', 'rekap:%')])

    def test_01_rack_mode(self):
        matched, less, label, wrong, twice, lost = [
            self._lot(i, 100, self.other if i == 4 else self.rack_a) for i in range(1, 7)]
        self._close(self.rack_a)
        lines = [self._scan(matched, self.rack_a, 100), self._scan(less, self.rack_a, 90, x_qty_label=100),
                 self._scan(label, self.rack_a, 80, x_qty_label=80), self._scan(wrong, self.rack_a, 100),
                 self._scan(twice, self.rack_a, 100), self._scan(twice, self.rack_b, 100), self._scan(self._lot(7), self.rack_a, 50)]
        self._calculate()
        self.assertEqual([line.x_status for line in lines],
                         ['cocok', 'selisih', 'label', 'salah_lokasi', 'ganda', 'ganda', 'tidak_ada_stok'])
        self.assertEqual(lines[3].x_location_odoo_id, self.other)
        self.assertEqual((self._missing().x_lot_id, self._missing().x_status, self._missing().x_qty_odoo), (lost, 'tidak_ditemukan', 100))
        row = self._product_row()
        self.assertEqual((row.x_roll_odoo, row.x_qty_odoo, row.x_roll_ada, row.x_qty_ada), (6, 600, 6, 520))
        self.assertEqual((row.x_qty_lain, row.x_lain.split(':')[0]), (100, 'LOTHER'))
        self._calculate()
        self.assertEqual(len(self._missing()), 1)

    def test_02_area_mode(self):
        read, unread, elsewhere = self._lot(1, 100), self._lot(2, 50), self._lot(3, 70, self.other)
        self._close(self.area, 'area')
        first = self._scan(read, self.area, mode='area', x_device='HP1')
        again = self._scan(read, self.area, mode='area', x_device='HP2')
        far = self._scan(elsewhere, self.area, mode='area')
        self._calculate()
        self.assertEqual((first.x_status, again.x_status, far.x_status), ('terbaca', 'duplikat', 'area_lain'))
        self.assertEqual(first.x_catatan, 'Read by: HP1, HP2')
        self.assertEqual((self._missing().x_lot_id, self._missing().x_status), (unread, 'tidak_terbaca'))
        # A rack count wins over the area read.
        self._scan(read, self.rack_a, 95)
        self._calculate()
        row = self._product_row()
        self.assertEqual((row.x_qty_odoo, row.x_qty_ada), (150, 165))

    def test_03_stock_at_cut_off(self):
        sold = self._lot(1, 100)
        self._move(sold, 100, self.rack_a, self.customer, CUT_OFF + timedelta(days=1))
        arrived = self._lot(2)
        self._move(arrived, 40, self.env.ref('stock.stock_location_suppliers'), self.rack_a, CUT_OFF + timedelta(days=1), 'WH/IN/1')
        lines = [self._scan(sold, self.rack_a, 100, x_catatan='dekat pintu'), self._scan(arrived, self.rack_a, 40)]
        self._calculate()
        self._calculate()
        self.assertEqual([line.x_status for line in lines], ['cocok', 'tidak_ada_stok'])
        self.assertTrue(lines[0].x_catatan.startswith('dekat pintu · After cut-off: WH/OUT/1 to '))
        self.assertEqual(lines[0].x_catatan.count('After cut-off'), 1)

    def test_04_fill_counted(self):
        matched, wrong, lost, yards, sold = self._lot(1, 100), self._lot(2, 60, self.rack_b), self._lot(3, 30), self._lot(4, 91.44), self._lot(5, 80)
        self._move(sold, 80, self.rack_a, self.customer, CUT_OFF + timedelta(days=1))
        self._close(self.rack_a)
        self._scan(matched, self.rack_a, 100)
        self._scan(wrong, self.rack_a, 55)
        line = self._scan(yards, self.rack_a, 100)
        self._scan(sold, self.rack_a, 80)
        with self.assertRaises(UserError):
            self.session.with_user(self.coordinator).action_x_fill_counted()
        self._calculate()
        self.assertEqual(line.x_status, 'cocok')
        self.assertAlmostEqual(self._product_row().x_qty_selisih, 55 - 60 - 30)
        action = self.session.with_user(self.coordinator).action_x_fill_counted()
        quants = self.env['stock.quant'].browse(action['domain'][0][2])
        self.assertEqual({(q.lot_id, q.location_id): round(q.inventory_quantity, 2) for q in quants}, {
            (matched, self.rack_a): 100, (wrong, self.rack_a): 55, (wrong, self.rack_b): 0, (lost, self.rack_a): 0,
            (yards, self.rack_a): 91.44})  # meters of Odoo, not the 100 yards of the label; the sold roll is left out
        self.assertTrue(all(quants.mapped('inventory_quantity_set')))
        self.assertIn('1 moved after cut-off', action['name'])
        self.assertEqual(sum(matched.quant_ids.filtered(lambda q: q.location_id == self.rack_a).mapped('quantity')), 100)

    def test_05_old_labels_and_tags(self):
        current = self._lot(7, 80)
        same_roll = self._scan(False, self.area, mode='area', x_epc='A0012345678901020007' + '10000')
        delivered = self._lot(9, 50)
        self._move(delivered, 50, self.rack_a, self.customer, CUT_OFF - timedelta(days=5), 'WH/OUT/9')
        tag = self._scan(False, self.area, mode='area', x_epc='A00123456789010200090500')
        unknown = self._scan(False, self.area, mode='area', x_epc='A99999999999990200090500')
        self._calculate()
        self.assertEqual((same_roll.x_lot_id, same_roll.x_status, same_roll.x_qty_label, same_roll.x_cek_qty), (current, 'terbaca', 100, 'beda'))
        self.assertEqual((tag.x_status, tag.x_kategori_tag), ('tidak_ada_stok', 'terkirim'))
        self.assertIn('WH/OUT/9', tag.x_ket_tag)
        self.assertEqual(unknown.x_kategori_tag, 'tidak_ada')

    def test_06_replaced_lot(self):
        old, new = self._lot(1, 100), self._lot(1)
        smo = {'when': CUT_OFF + timedelta(days=1), 'reference': 'SMO/1'}
        production = self.env['stock.location'].search([('usage', '=', 'production')], limit=1)
        self._move(old, 100, self.rack_a, production, **smo)
        self._move(new, 90, production, self.rack_a, **smo)
        line = self._scan(new, self.rack_a, 100)
        self._calculate()
        self.assertEqual((line.x_status, line.x_qty_odoo), ('cocok', 100))
        self.assertIn('Lot replaced after cut-off: SMO/1', line.x_catatan)

    def test_07_core(self):
        for label, odoo, result in [(100, 100.4, 'sesuai'), (100, 91.44, 'beda_satuan'), (91.44, 100, 'beda_satuan'), (100, 80, 'beda'),
                                    (0, 80, False), (100, 0, False)]:
            self.assertEqual(core.compare_qty(label, odoo), result, (label, odoo))
        names = {1: 'P00123.45678901.02.0519.10000', 2: 'P00123.45678901.02.0520.10000'}
        labels = core.OldLabels({1: {5: 100.0}, 2: {5: 100.0}}, names)
        self.assertEqual(labels.same_roll('A00123456789010205190900'), (1, '0900'))
        self.assertEqual(labels.other_piece_format('A001234567890102519' + '09500'), (1, '519', '09500'))
        self.assertIsNone(labels.other_piece_format('A001234567890102519' + '00100'))
        self.assertEqual(core.lot_prefixes('A00123456789010205190900')[0], 'P00123.45678901.02.0519.')
        self.assertFalse(core.lot_prefixes('ABC'))

    def test_08_access_and_reports(self):
        with self.assertRaises(AccessError):
            self.session.with_user(self.stock_user).action_x_calculate()
        with self.assertRaises(UserError):
            self.env['x_stock_opname'].create({'x_name': 'SO-EMPTY'}).action_x_calculate()
        self._lot(1, 100)
        self._scan(self._lot(2, 50), self.rack_a, 50)
        self._scan(self._lot(3, 60), self.area, mode='area')
        self._close(self.rack_a)
        self._close(self.area, 'area')
        self._calculate()
        Report = self.env['ir.actions.report'].with_user(self.coordinator)
        for name in ('report_sesi', 'report_area', 'report_produk'):
            html = Report._render_qweb_html('mst17_stock_opname.%s' % name, self.session.ids)[0].decode()
            self.assertIn('SO-TEST', html)
        rack = self.env['x_stock_opname_lokasi'].search([('x_name', '=', 'SO-TEST'), ('x_location_id', '=', self.rack_a.id)])
        self.assertIn('A1', Report._render_qweb_html('mst17_stock_opname.report_lokasi', rack.ids)[0].decode())
