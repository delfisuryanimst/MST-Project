import io
from base64 import b64encode

from openpyxl import Workbook

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, new_test_user, tagged

from ..models import label_tools as tools

K3L = 'K3L:21-D-000736'


@tagged('post_install', '-at_install')
class TestLabelEpc(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        user = new_test_user(cls.env, 'lb_gudang', groups='stock.group_stock_user,stock.group_production_lot')
        cls.manager = cls.env
        cls.env = cls.env(user=user)
        cls.wh = cls.manager.ref('stock.warehouse0')
        cls.wh.code = 'WH'
        cls.yard = cls.manager.ref('uom.product_uom_yard')

        def product(name, code):
            return cls.manager['product.product'].create({
                'name': name, 'default_code': code, 'type': 'product', 'tracking': 'lot', 'uom_id': cls.yard.id, 'uom_po_id': cls.yard.id})
        cls.fabric, cls.bgrade = product('LB Cotton', '13029991'), product('LB Cotton B', '99999991')
        cls.denim, cls.greige = product('LB Denim', '79509991'), product('LB Cotton Grg', '01019991')
        cls.vendor = cls.manager.ref('stock.stock_location_suppliers')

    def _picking(self, *products, origin='P09911', kind=None, dest=None, k3l=K3L, unit=None):
        kind = kind or self.wh.in_type_id
        source = self.vendor if kind.code == 'incoming' else self.wh.lot_stock_id
        dest = dest or self.wh.lot_stock_id
        picking = self.manager['stock.picking'].create({
            'picking_type_id': kind.id, 'origin': origin, 'location_id': source.id, 'location_dest_id': dest.id,
            'move_ids': [Command.create({
                'name': p.name, 'product_id': p.id, 'product_uom_qty': 1000, 'product_uom': (unit or p.uom_id).id, 'k3l': k3l,
                'location_id': source.id, 'location_dest_id': dest.id}) for p in products]})
        picking.action_confirm()
        return picking.with_env(self.env)

    def _batch(self, action):
        return self.env['x_label_batch'].browse(action['res_id'])

    def _input(self, picking, *rolls):
        batch = self._batch(picking.action_x_roll_input())
        keys = ('x_product_id', 'x_no_lot', 'x_no_pcs', 'x_qty', 'x_grade_kode')
        self.env['x_label_line'].create([dict(zip(keys, roll), x_batch_id=batch.id) for roll in rolls])
        return batch

    def _receive(self, *rolls, **kw):
        picking = self._picking(self.fabric, **kw)
        batch = self._input(picking, *rolls)
        batch.action_save_receipt()
        picking.with_env(self.manager).with_context(skip_backorder=True, picking_ids_not_to_backorder=picking.ids).button_validate()
        self.assertEqual(picking.state, 'done')
        return batch.x_roll_ids.x_lot_id

    def test_epc_formulas(self):
        # Real rolls of the trial on tama_uji.
        for name, epc in (('P00772.79506041.08.K146-04-04-01.07600', 'A0077279506041082014604040107600'),
                          ('P04118.79003017.10.KA40-11-08-01.13500', 'A04118790030171020A4011080113500'),
                          ('01017361.All', '01017361A2121')):
            self.assertEqual(tools.old_epc(name, tools.parse_lot(name)), epc)
        data = tools.parse_lot('P00201.13021013.01.0010.10000')
        self.assertEqual(tools.new_epc(data, 0, lambda: '00000000141'), '1A002011302101301001000000000141')
        data = tools.parse_lot('P00201.99990001.13021013.K.7.05000')
        self.assertEqual((data['kind'], tools.new_epc(data, 3, None)), ('bgrade', '2A00201999900011302101320007' + '0003'))
        self.assertIsNone(tools.new_epc(tools.parse_lot('GP1.13021013.01.0010.10000'), 0, None))

    def test_roll_input(self):
        picking = self._picking(self.fabric, self.bgrade)
        batch = self._input(picking, (self.fabric.id, '1', '1', 100, 'a'), (False, '', '', 50.5, 'b'), (self.bgrade.id, '1', '1', 20, 'b'))
        batch.action_save_receipt()
        self.assertEqual(batch.x_state, 'diperiksa')
        self.assertIn('Item A', batch.x_roll_ids[2].x_pesan)
        self.assertFalse(picking.move_line_ids.lot_id, 'nothing is saved while a roll has an error')
        batch.x_roll_ids[2].x_item_a_id = self.fabric
        batch.write({'x_qc_product_id': self.bgrade.id, 'x_qc_item_a_id': self.fabric.id, 'x_qc_lot': '1', 'x_qc_pcs': '2',
                     'x_qc_qtys': '10\n1.010,5\tx'})
        with self.assertRaises(UserError):
            batch.action_quick_add()
        batch.x_qc_qtys = '10;12,5'
        batch.action_quick_add()
        batch.action_save_receipt()
        self.assertEqual(batch.x_roll_ids.mapped('x_name'), [
            'P09911.13029991.01.0001.10000', 'P09911.13029991.01.0002.05050', 'P09911.99999991.13029991.01.001.02000',
            'P09911.99999991.13029991.01.002.01000', 'P09911.99999991.13029991.01.003.01250'])
        lots = batch.x_roll_ids.x_lot_id
        self.assertEqual((len(set(lots.mapped('x_epc'))), {len(e) for e in lots.mapped('x_epc')}), (5, {32}))
        self.assertEqual(set(lots.mapped('x_k3l')), {K3L})
        self.assertEqual(picking.move_line_ids.mapped('quantity'), [100, 50.5, 20, 10, 12.5])
        fabric = picking.move_ids.filtered(lambda m: m.product_id == self.fabric)
        self.assertEqual((fabric.qty_a0, fabric.qty_b0, fabric.x_roll_info), (100, 50.5, '2 rolls | 150.50 y'))
        # Printed, then one roll corrected and one deleted.
        batch.action_mark_printed()
        self.assertEqual(self._batch(picking.action_x_roll_input()), batch, 'one list per receipt')
        old_epc = lots[1].x_epc
        batch.x_roll_ids[1].x_qty = 51
        batch.x_roll_ids[4].unlink()
        batch.action_save_receipt()
        self.assertEqual((lots[1].name, lots[1].x_lot_lama), ('P09911.13029991.01.0002.05100', 'P09911.13029991.01.0002.05050'))
        self.assertEqual((lots[1].x_epc_lama, batch.x_roll_ids[1].x_cetak, batch.x_roll_ids[0].x_cetak), (old_epc, 'ulang', 'sudah'))
        self.assertEqual((picking.move_line_ids.mapped('quantity'), fabric.qty_b0), ([100, 51, 20, 10], 51))
        self.assertFalse(lots[4].exists())
        self.assertEqual(len(self.env['x_label_line'].search(batch.action_view_labels()['domain'])), 1)

    def test_roll_input_checks(self):
        received = self._receive((self.fabric.id, '1', '1', 100))
        picking = self._picking(self.fabric, self.denim, self.greige, k3l=False)
        batch = self._input(picking, (self.fabric.id, '1', '1', 90), (self.greige.id, '1', '1', 90), (self.greige.id, '1', '1', 80),
                            (self.denim.id, '1', '1', 80), (self.greige.id, '123', '12345', 1000))
        batch.action_check_rolls()
        self.assertEqual(batch.x_roll_ids.mapped('x_status'), ['error', 'ok', 'error', 'error', 'error'])
        self.assertIn('K3L', batch.x_roll_ids[0].x_pesan)
        self.assertTrue(picking.move_ids.filtered(lambda m: m.product_id == self.greige).k3l.isdigit(), 'greige: arrival date')
        picking.move_ids[0].k3l = K3L
        batch.action_check_rolls()
        self.assertIn(received.name, batch.x_roll_ids[0].x_pesan)
        self.assertFalse(received.x_label_batch_id.x_pk_open)
        with self.assertRaises(UserError):
            received.x_label_batch_id.action_save_receipt()
        with self.assertRaises(UserError):
            self._picking(self.fabric, kind=self.wh.out_type_id).action_x_roll_input()

    def test_label_yards_on_meter_receipt(self):
        picking = self._picking(self.fabric, unit=self.manager.ref('uom.product_uom_meter'))
        self._input(picking, (self.fabric.id, '1', '1', 100, 'a')).action_save_receipt()
        self.assertEqual((picking.move_line_ids.product_uom_id, picking.move_line_ids.quantity), (self.yard, 100))
        self.assertAlmostEqual(picking.move_ids.qty_a0, 91.44, 2)

    def _upload(self, picking, *rows):
        book = Workbook()
        book.active.title = 'Other'
        sheet = book.create_sheet('Bartender')
        for row in (['Title'], ['Serial Number', 'K3L', 'Grade', 'RFID Encode'], *rows):
            sheet.append(row)
        stream = io.BytesIO()
        book.save(stream)
        batch = self._batch(picking.action_x_upload_label())
        batch.write({'x_file': b64encode(stream.getvalue()), 'x_file_name': 'vendor.xlsx'})
        batch.action_check_file()
        return batch

    def test_upload(self):
        picking = self._picking(self.fabric, self.denim, k3l=False)
        roll = 'P09911.79509991.10.KA40-11-08-0%s.13500'
        epc = 'A09911795099911020A40110801' + '13500'
        batch = self._upload(
            picking, ['8410-P09911.13029991.01.0001.10000', 'K1', 'A', ''], [roll % 1, 'K2', 'B', epc],
            [roll % 2, 'K2', 'A', epc], [roll % 3, 'K2', 'A', 'AAAA'], [roll % 4, 'K2', 'A', ''], ['P09999.13029991.01.0001.10000', '', '', ''],
            ['P09911.13029991.01.0002.10000', '', '', ''], ['no roll', '', '', ''])
        self.assertEqual(batch.x_line_ids.mapped('x_status'), ['ok', 'ok', 'error', 'warn', 'error', 'skip', 'error'])
        self.assertEqual((batch.x_sheet, batch.x_jumlah_ok, batch.x_jumlah_error), ('Bartender', 3, 3))
        batch.action_create_lots()
        self.assertEqual(batch.x_state, 'siap')
        self.assertEqual(sorted(picking.move_line_ids.mapped('quantity')), [100, 135, 135])
        denim = picking.move_ids.filtered(lambda m: m.product_id == self.denim)
        self.assertEqual((denim.qty_a0, denim.qty_b0, denim.k3l), (135, 135, 'K2'))
        self.assertEqual(batch.x_line_ids[1].x_lot_id.x_epc, epc)
        self.assertEqual(batch.x_line_ids[0].x_epc[:21], '1A09911130299910100' + '01')
        again = self._upload(picking, [roll % 1, 'K2', 'B', epc])
        self.assertIn('already exists', again.x_line_ids.x_pesan)

    def _cut(self, lots, qty):
        """Sample cut of some yards of every roll."""
        dest = self.manager['stock.location'].create({'name': 'Pemakaian Sample', 'usage': 'inventory'})
        kind = self.wh.int_type_id
        kind.sequence_code = 'INT'
        picking = self._picking(self.fabric, kind=kind, dest=dest).with_env(self.manager)
        picking.move_line_ids.unlink()
        for lot in lots:
            self.manager['stock.move.line'].create({
                'move_id': picking.move_ids.id, 'picking_id': picking.id, 'product_id': lot.product_id.id, 'lot_id': lot.id,
                'quantity': qty, 'product_uom_id': self.yard.id, 'location_id': self.wh.lot_stock_id.id, 'location_dest_id': dest.id,
                'picked': True})
        with self.assertRaises(UserError):
            picking.action_x_print_label()
        picking.with_context(skip_backorder=True, picking_ids_not_to_backorder=picking.ids).button_validate()
        return self._batch(picking.with_env(self.env).action_x_print_label())

    def test_sample_cut(self):
        lots = self._receive((self.fabric.id, '1', '1', 100), (False, '', '', 5), (False, '', '', 80))
        sent = lots[2]
        customer = self.manager.ref('stock.stock_location_customers')
        out = self._picking(self.fabric, kind=self.wh.out_type_id, dest=customer).with_env(self.manager)
        out.move_line_ids.unlink()
        self.manager['stock.move.line'].create({
            'move_id': out.move_ids.id, 'picking_id': out.id, 'product_id': self.fabric.id, 'lot_id': sent.id, 'quantity': 10,
            'product_uom_id': self.yard.id, 'location_id': out.location_id.id, 'location_dest_id': customer.id, 'picked': True})
        out.with_context(skip_backorder=True, picking_ids_not_to_backorder=out.ids).button_validate()
        batch = self._cut(lots, 5)
        self.assertEqual(batch.x_line_ids.mapped('x_status'), ['ok', 'skip', 'pilih'])
        batch.x_line_ids[2].x_aksi = 'konversi'
        epc = lots[0].x_epc
        batch.action_process_sample()
        self.assertEqual((lots[0].name, lots[0].x_epc_lama), ('P09911.13029991.01.0001.09500', epc))
        self.assertEqual((batch.x_line_ids[0].x_qty, batch.x_line_ids[0].x_epc), (95, lots[0].x_epc))
        self.assertEqual(sent.name, 'P09911.13029991.01.0003.08000')
        new_lot = self.env['stock.lot'].search([('x_lot_asal_id', '=', sent.id)])
        order = self.manager['qc.conversion'].search([('produce_line_ids.lot_id', '=', new_lot.id)])
        self.assertEqual((new_lot.name, new_lot.x_k3l, order.state, order.produce_total), ('P09911.13029991.01.0003.06500', K3L, 'draft', 65))

    def test_qc_result_and_reprint(self):
        lot, other = self._receive((self.fabric.id, '1', '1', 100), (False, '', '', 60))
        area = self.manager['stock.location'].search([('complete_name', '=', 'WH/Stock/QC0500')], limit=1) or self.manager[
            'stock.location'].create({'name': 'QC0500', 'location_id': self.wh.lot_stock_id.id})
        new_lot = lot.with_env(self.manager).create({'name': 'P09911.99999991.13029991.01.001.10000', 'product_id': self.bgrade.id,
                                                     'company_id': self.manager.company.id})
        for item, qty in ((lot, 100), (other, 1)):
            self.manager['stock.quant']._update_available_quantity(self.fabric, area, qty, lot_id=item.with_env(self.manager))
        self.manager['qc.conversion'].create({'name': 'LB', **{key: [Command.create({
            'line_type': side, 'product_id': item.product_id.id, 'lot_id': item.id, 'qty': 100, 'location_id': area.id})]
            for key, side, item in (('consume_line_ids', 'consume', lot), ('produce_line_ids', 'produce', new_lot))}}).action_validate()
        kind = self.wh.int_type_id
        kind.sequence_code = 'INT'
        picking = self.manager['stock.picking'].create({
            'picking_type_id': kind.id, 'location_id': area.id, 'location_dest_id': self.wh.lot_stock_id.id, 'move_line_ids': [
                Command.create({'product_id': item.product_id.id, 'lot_id': item.id, 'quantity': 1, 'location_id': area.id,
                                'location_dest_id': self.wh.lot_stock_id.id}) for item in (new_lot, other)]})
        batch = self._batch(picking.with_env(self.env).action_x_print_label())
        self.assertEqual(batch.x_line_ids.mapped('x_status'), ['ok', 'skip'])
        self.assertEqual((new_lot.x_lot_asal_id, new_lot.x_k3l), (lot, K3L))
        batch.action_create_lots()
        self.assertTrue(new_lot.x_epc.startswith('2A09911'))
        epc = new_lot.x_epc
        batch = self._batch((new_lot | other).with_env(self.env).action_x_reprint_label())
        self.assertEqual((new_lot.x_epc_lama, new_lot.x_label_count, len(batch.x_line_ids)), (epc, 2, 2))
        self.assertEqual(len({epc, new_lot.x_epc, other.x_epc}), 3)
        self.assertEqual(batch.x_line_ids.mapped('x_qty'), [100, 61])
