from odoo.exceptions import AccessError, UserError
from odoo.tests import new_test_user, tagged
from odoo.tests.common import TransactionCase


@tagged('post_install', '-at_install')
class TestMoveReserved(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.wh = cls.env['stock.warehouse'].search([('company_id', '=', cls.env.company.id)], limit=1)
        cls.stock = cls.wh.lot_stock_id
        Location = cls.env['stock.location']
        cls.area = Location.create({'name': 'MR0400', 'location_id': cls.stock.id})
        cls.bin1, cls.bin2, cls.bin3 = Location.create([{'name': 'MR-%d' % i, 'location_id': cls.area.id} for i in range(1, 4)])
        cls.product, cls.product2 = cls.env['product.product'].create(
            [{'name': 'MR Fabric %d' % i, 'type': 'product', 'tracking': 'lot'} for i in (1, 2)])
        cls.lots = cls.env['stock.lot'].create([
            {'name': 'MR-L%d' % i, 'product_id': (cls.product2 if i == 3 else cls.product).id} for i in range(1, 5)])
        cls.qty = dict(zip(cls.lots, (50.5, 40, 30, 20)))
        for lot, place in zip(cls.lots, (cls.bin1, cls.bin1, cls.bin2, cls.bin1)):
            cls.env['stock.quant']._update_available_quantity(lot.product_id, place, cls.qty[lot], lot_id=lot)
        # The delivery holds rolls 1, 2 (bin 1) and 3 (bin 2); roll 4 is free.
        cls.picking = cls._delivery(cls.lots[:3])
        cls.user = new_test_user(cls.env, 'mr_wms', groups='stock.group_stock_user,mst17_stock_opname.group_opname_wms')

    @classmethod
    def _delivery(cls, lots):
        customer = cls.env.ref('stock.stock_location_customers')
        picking = cls.env['stock.picking'].create({
            'picking_type_id': cls.wh.out_type_id.id, 'location_id': cls.stock.id, 'location_dest_id': customer.id})
        for product in lots.product_id:
            rolls = lots.filtered(lambda l: l.product_id == product)
            move = cls.env['stock.move'].create({
                'name': 'mr', 'picking_id': picking.id, 'product_id': product.id, 'product_uom': product.uom_id.id,
                'product_uom_qty': sum(cls.qty[l] for l in rolls), 'location_id': cls.stock.id, 'location_dest_id': customer.id})
            move._action_confirm()
            move.move_line_ids.unlink()
            for lot in rolls:
                quant = cls.env['stock.quant'].search([('lot_id', '=', lot.id), ('location_id.usage', '=', 'internal')])
                cls.env['stock.move.line'].create({
                    'picking_id': picking.id, 'move_id': move.id, 'product_id': product.id, 'product_uom_id': product.uom_id.id,
                    'lot_id': lot.id, 'quantity': cls.qty[lot], 'location_id': quant.location_id.id, 'location_dest_id': customer.id})
        return picking

    def _open(self, picking=None):
        action = (picking or self.picking).with_user(self.user).action_x_move_reserved()
        return self.env['x_move_reserved'].with_user(self.user).browse(action['res_id'])

    def _where(self, lot):
        quant = self.env['stock.quant'].search([('lot_id', '=', lot.id), ('location_id.usage', '=', 'internal'), ('quantity', '!=', 0)])
        return quant.location_id, quant.quantity, quant.reserved_quantity

    def test_01_move_all_keeps_reservation(self):
        lines = {l.id: (l.lot_id, l.quantity) for l in self.picking.move_line_ids}
        state, window = self.picking.state, self._open()
        self.assertEqual(window.x_lot_ids, self.lots[:3])
        self.assertIn('MR-1: 2 roll(s)', window.x_info)
        window.x_dest_id = self.bin3
        action = window.action_x_move()
        for lot in self.lots[:3]:
            self.assertEqual(self._where(lot), (self.bin3, self.qty[lot], self.qty[lot]))
        self.assertEqual({l.id: (l.lot_id, l.quantity) for l in self.picking.move_line_ids}, lines, 'same delivery lines')
        self.assertEqual(self.picking.move_line_ids.location_id, self.bin3)
        self.assertEqual(self.picking.state, state)
        transfers = self.env['stock.picking'].search([('origin', '=', 'Move Reserved %s' % self.picking.name)])
        self.assertEqual(len(transfers), 2, 'one transfer per source bin')
        self.assertEqual(set(transfers.mapped('state')), {'done'})
        self.assertEqual(action['params']['type'], 'success')
        self.assertTrue(window.x_done)
        with self.assertRaisesRegex(UserError, 'already done'):
            window.action_x_move()
        self.picking.move_ids.picked = True
        self.picking._action_done()
        self.assertEqual(self.picking.state, 'done', 'the delivery can still be shipped')
        self.assertFalse(self._where(self.lots[0])[0])

    def test_02_move_one_roll(self):
        window = self._open()
        window.write({'x_dest_id': self.bin3.id, 'x_lot_ids': [(6, 0, self.lots[0].ids)]})
        action = window.action_x_move()
        self.assertEqual(self._where(self.lots[0])[0], self.bin3)
        self.assertEqual(self._where(self.lots[1]), (self.bin1, 40, 40))
        self.assertEqual(action['params']['type'], 'warning')
        self.assertIn('2 roll(s) of this delivery are in another location', action['params']['message'])

    def test_03_rolls_already_there_are_left_alone(self):
        window = self._open()
        window.x_dest_id = self.bin2
        window.action_x_move()
        self.assertEqual(self.picking.move_line_ids.location_id, self.bin2)
        window = self._open()
        window.x_dest_id = self.bin2
        with self.assertRaisesRegex(UserError, 'already in'):
            window.action_x_move()

    def test_04_wrong_destination(self):
        Location = self.env['stock.location']
        qc = Location.create({'name': 'QC0500', 'location_id': self.stock.id})
        lost = Location.create({'name': 'DICARI', 'location_id': self.area.id})
        outside = Location.create({'name': 'MR-OUT', 'location_id': self.wh.view_location_id.id})
        window = self._open()
        for place, message in ((False, 'Choose the destination'), (self.area, 'not a bin'), (lost, 'not a bin'), (qc, 'QC / sample'),
                               (outside, 'Choose a bin inside')):
            window.x_dest_id = place
            with self.assertRaisesRegex(UserError, message):
                window.action_x_move()
        self.assertEqual(self._where(self.lots[0]), (self.bin1, 50.5, 50.5))

    def test_05_roll_not_fully_reserved(self):
        window = self._open()
        window.x_dest_id = self.bin3
        self.env['stock.quant']._update_available_quantity(self.product, self.bin1, 5, lot_id=self.lots[0])
        with self.assertRaisesRegex(UserError, 'Only a full roll'):
            window.action_x_move()
        self.env['stock.quant']._update_available_quantity(self.product, self.bin1, -5, lot_id=self.lots[0])
        self.env['stock.quant']._update_available_quantity(self.product, self.bin2, 5, lot_id=self.lots[0])
        with self.assertRaisesRegex(UserError, r'not \(only\) in'):
            window.action_x_move()

    def test_06_delivery_changed_after_opening(self):
        window = self._open()
        window.x_dest_id = self.bin3
        self.picking.move_line_ids.filtered(lambda l: l.lot_id == self.lots[1]).unlink()
        with self.assertRaisesRegex(UserError, 'changed since'):
            window.action_x_move()

    def test_07_only_open_deliveries(self):
        with self.assertRaisesRegex(UserError, 'Open one delivery'):
            (self.picking | self._delivery(self.lots[3])).action_x_move_reserved()
        internal = self.env['stock.picking'].create({
            'picking_type_id': self.wh.int_type_id.id, 'location_id': self.bin1.id, 'location_dest_id': self.bin2.id})
        with self.assertRaisesRegex(UserError, 'not shipped yet'):
            internal.action_x_move_reserved()
        window = self._open()
        window.x_dest_id = self.bin3
        self.picking.action_cancel()
        with self.assertRaisesRegex(UserError, 'can not be moved here'):
            window.action_x_move()

    def test_08_needs_the_wms_group(self):
        other = new_test_user(self.env, 'mr_other', groups='stock.group_stock_user')
        with self.assertRaises(AccessError):
            self.picking.with_user(other).action_x_move_reserved()
        window = self._open()
        window.x_dest_id = self.bin3
        with self.assertRaises(AccessError):
            window.with_user(other).action_x_move()

    def test_09_operation_type(self):
        PickingType = self.env['stock.picking.type']
        PickingType.search([('sequence_code', 'in', ('MOVE', 'INT'))]).write({'sequence_code': 'QCP'})
        window = self._open()
        self.assertEqual(window._x_picking_type(), self.wh.int_type_id)
        vals = {'code': 'internal', 'warehouse_id': self.wh.id, 'default_location_src_id': self.stock.id, 'default_location_dest_id': self.stock.id}
        internal = PickingType.create({'name': 'Internal', 'sequence_code': 'INT', **vals})
        self.assertEqual(window._x_picking_type(), internal, 'a renamed standard type is not used')
        self.wh.code = 'WH'
        rack_move = PickingType.create({'name': 'Rack Move', 'sequence_code': 'MOVE', **vals})
        self.assertEqual(window._x_picking_type(), rack_move)
