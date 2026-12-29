from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged('post_install', '-at_install')
class TestReceiptScan(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.user = new_test_user(env, 'rs_gudang', groups='stock.group_stock_user,stock.group_production_lot')
        cls.leader = new_test_user(env, 'rs_leader', groups='mst17_receipt_scan.group_coordinator')
        cls.wh = env.ref('stock.warehouse0')
        cls.wh.code = 'WH'
        cls.product = env['product.product'].create({'name': 'RS Cotton', 'default_code': '13029971', 'type': 'product', 'tracking': 'lot',
                                                     'purchase_ok': True})
        cls.vendor = env['res.partner'].create({'name': 'RS Vendor'})
        cls._since('2020-01-01')

    @classmethod
    def _since(cls, date):
        cls.env['ir.config_parameter'].set_param('x_scan_wajib_sejak', date)

    def _receipt(self, number, rolls=3, typed=0):
        order = self.env['purchase.order'].create({'partner_id': self.vendor.id, 'order_line': [Command.create({
            'product_id': self.product.id, 'product_qty': 10 * (rolls + typed), 'price_unit': 1, 'name': 'RS'})]})
        order.button_confirm()
        picking, move = order.picking_ids, order.picking_ids.move_ids
        move.move_line_ids.unlink()
        names = ['P0%s.13029971.01.%04d.01000' % (number, index + 1) for index in range(rolls + typed)]
        lots = self.env['stock.lot'].create([{'name': name, 'product_id': self.product.id, 'company_id': self.env.company.id,
                                              'x_epc': '1A0%s13029971010%03d00000000000' % (number, index + 1)}
                                             for index, name in enumerate(names[:rolls])])
        self.env['stock.move.line'].create([{
            'move_id': move.id, 'picking_id': picking.id, 'product_id': self.product.id, 'quantity': 10, 'picked': True,
            'location_id': move.location_id.id, 'location_dest_id': move.location_dest_id.id,
            **({'lot_id': lots[index].id} if index < rolls else {'lot_name': name})} for index, name in enumerate(names)])
        if 'qty_a0' in move._fields:
            move.qty_a0 = 10 * len(names)
        return picking, lots, names

    def _scan(self, picking, tags, via='rfid', user=None):
        """The way MST Mobile does it."""
        action = self.env['ir.actions.server'].with_user(user or self.user).browse(picking.x_scan_action_id)
        return action.with_context(active_model='stock.picking', active_id=picking.id, x_tags=tags, x_via=via).run()['x_hasil']

    def test_scan(self):
        picking, lots, names = self._receipt('9801', typed=1)
        other = self._receipt('9802', rolls=1)[1]
        epc = lots[0].x_epc
        result = self._scan(picking, [epc.lower(), epc.strip('0'), ' ', other.x_epc, 'E2000', '88-' + other.name])
        self.assertEqual({key: result[key] for key in ('baru', 'sudah', 'lain', 'tidak_dikenal', 'terverifikasi', 'total')}, {
            'baru': 1, 'sudah': 1, 'lain': [other.name] * 2, 'tidak_dikenal': ['E2000'], 'terverifikasi': 1, 'total': 4})
        self.assertEqual(result['belum'], names[1:])
        line = picking.move_line_ids.filtered(lambda ml: ml.lot_id == lots[0])
        self.assertEqual((line.x_scan_ok, line.x_scan_by, line.x_scan_via), (True, self.user, 'rfid'))
        # QR text, and a lot name that is only typed so far.
        result = self._scan(picking, ['%s-%s' % (self.product.id, names[1]), names[3]], 'qr')
        self.assertEqual((result['baru'], picking.x_scan_info), (2, '3 / 4 rolls scanned'))
        # Another roll on a scanned line.
        line.lot_id = lots[0].copy({'name': 'P09801.13029971.01.0099.01000'})
        self.assertFalse(line.x_scan_ok)

    def test_validate_needs_scan(self):
        picking, lots, names = self._receipt('9803', rolls=2, typed=1)
        self._scan(picking, names[:1])
        with self.assertRaisesRegex(UserError, '2 rolls are not scanned'), self.cr.savepoint():
            picking.button_validate()
        self._scan(picking, names)
        picking.button_validate()
        self.assertEqual((picking.state, picking.move_line_ids.mapped('x_scan_ok')), ('done', [True] * 3))
        with self.assertRaises(UserError):
            self._scan(picking, names)

    def test_validate_without_scan(self):
        self._since('2999-01-01')
        picking = self._receipt('9804')[0]
        picking.button_validate()
        self.assertEqual(picking.state, 'done', 'the check is off')

    def test_backorder_left_out(self):
        picking, lots, names = self._receipt('9805')
        self._scan(picking, names[:2])
        picking.move_line_ids.filtered(lambda ml: ml.lot_id == lots[2]).unlink()
        picking.with_context(skip_backorder=True).button_validate()
        self.assertEqual((picking.state, len(picking.backorder_ids)), ('done', 1))

    def test_allow(self):
        picking = self._receipt('9806')[0]
        with self.assertRaises(UserError):
            picking.with_user(self.user).action_x_allow_without_scan()
        with self.assertRaises(UserError):
            picking.with_user(self.leader).action_x_allow_without_scan()
        picking.with_user(self.leader).x_scan_alasan = 'RFID reader broken'
        picking.with_user(self.leader).action_x_allow_without_scan()
        self.assertEqual(picking.x_scan_izin_by, self.leader)
        self.assertIn('RFID reader broken', picking.message_ids[0].body)
        picking.move_line_ids[0].unlink()
        picking.with_context(skip_backorder=True).button_validate()
        self.assertEqual(picking.state, 'done')
        self.assertFalse(picking.backorder_ids.x_scan_izin, 'a backorder needs its own permission')

    def test_label_renamed_after_scan(self):
        """Roll Input of mst17_label_epc: a corrected qty gives a new label, to be scanned again."""
        picking, lots, names = self._receipt('9807', rolls=1)
        picking.move_line_ids.unlink()
        lots.unlink()
        picking.write({'origin': 'P09807'})
        picking.move_ids.k3l = 'K1'
        batch = self.env['x_label_batch'].browse(picking.action_x_roll_input()['res_id'])
        self.env['x_label_line'].create([{'x_batch_id': batch.id, 'x_product_id': self.product.id, 'x_no_lot': '1', 'x_no_pcs': str(pcs),
                                          'x_qty': 5} for pcs in (1, 2)])
        batch.action_save_receipt()
        self.assertEqual(batch.x_roll_ids.mapped('x_status'), ['ok', 'ok'], batch.x_roll_ids.mapped('x_pesan'))
        self.assertEqual(self._scan(picking, batch.x_roll_ids.mapped('x_epc'))['terverifikasi'], 2)
        batch.x_roll_ids[0].x_qty = 6
        batch.action_save_receipt()
        self.assertEqual(picking.x_scan_info, '1 / 2 rolls scanned')
