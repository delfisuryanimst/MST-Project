from odoo.exceptions import UserError
from odoo.tests import tagged
from odoo.tests.common import TransactionCase


@tagged('post_install', '-at_install')
class TestLotReserveGuard(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.wh = cls.env['stock.warehouse'].search([('company_id', '=', cls.env.company.id)], limit=1)
        cls.stock = cls.wh.lot_stock_id
        cls.out_type = cls.wh.out_type_id.copy({'name': 'Guard OUT', 'sequence_code': 'GOUT', 'reservation_method': 'manual'})
        cls.rack = cls.env['stock.location'].create({'name': 'Rack Guard', 'location_id': cls.stock.id})
        cls.customer = cls.env.ref('stock.stock_location_customers')
        cls.product = cls.env['product.product'].create({'name': 'Guard Roll', 'type': 'product', 'tracking': 'lot'})
        cls.lot = cls.env['stock.lot'].create({'name': 'GUARD-L1', 'product_id': cls.product.id})
        cls.env['stock.quant']._update_available_quantity(cls.product, cls.rack, 10, lot_id=cls.lot)

    def _picking(self, qty=10):
        pk = self.env['stock.picking'].create({
            'picking_type_id': self.out_type.id, 'location_id': self.stock.id, 'location_dest_id': self.customer.id})
        self.env['stock.move'].create({
            'name': 'guard', 'picking_id': pk.id, 'product_id': self.product.id, 'product_uom_qty': qty,
            'product_uom': self.product.uom_id.id, 'location_id': self.stock.id, 'location_dest_id': self.customer.id})
        pk.action_confirm()
        return pk

    def _line(self, pk, qty, location=None, lot=None):
        return self.env['stock.move.line'].create({
            'picking_id': pk.id, 'move_id': pk.move_ids.id, 'product_id': self.product.id,
            'product_uom_id': self.product.uom_id.id, 'location_id': (location or self.rack).id,
            'location_dest_id': self.customer.id, 'lot_id': (lot or self.lot).id, 'quantity': qty})

    def test_01_same_lot_on_two_transfers_blocked(self):
        a, b = self._picking(), self._picking()
        self._line(a, 10)
        with self.assertRaisesRegex(UserError, a.name):
            self._line(b, 10)

    def test_02_split_within_on_hand_allowed(self):
        a, b = self._picking(), self._picking()
        self._line(a, 4)
        line_b = self._line(b, 6)
        with self.assertRaises(UserError):
            line_b.quantity = 7

    def test_03_lot_not_in_location(self):
        empty = self.env['stock.location'].create({'name': 'Empty Rack', 'location_id': self.stock.id})
        with self.assertRaisesRegex(UserError, 'is not in'):
            self._line(self._picking(), 1, location=empty)

    def test_04_change_lot_on_line_blocked(self):
        lot2 = self.env['stock.lot'].create({'name': 'GUARD-L2', 'product_id': self.product.id})
        self.env['stock.quant']._update_available_quantity(self.product, self.rack, 5, lot_id=lot2)
        a, b = self._picking(), self._picking()
        self._line(a, 10)
        line_b = self._line(b, 5, lot=lot2)
        with self.assertRaises(UserError):
            line_b.lot_id = self.lot

    def test_05_import_blocked(self):
        a, b = self._picking(), self._picking()
        self._line(a, 10)
        fields = ['picking_id/.id', 'move_id/.id', 'product_id/.id', 'product_uom_id/.id', 'location_id/.id',
                  'location_dest_id/.id', 'lot_id/.id', 'quantity']
        row = [str(v) for v in (b.id, b.move_ids.id, self.product.id, self.product.uom_id.id, self.rack.id,
                                self.customer.id, self.lot.id, 10)]
        res = self.env['stock.move.line'].load(fields, [row])
        self.assertFalse(res['ids'])
        self.assertIn('already reserved', res['messages'][0]['message'])

    def test_06_check_availability_and_validate(self):
        a = self._picking()
        a.action_assign()
        self.assertEqual(a.move_ids.quantity, 10)
        b = self._picking()
        b.action_assign()
        self.assertEqual(b.move_ids.quantity, 0, 'standard reservation skips the reserved lot')
        a.move_ids.picked = True
        a.button_validate()
        self.assertEqual(a.state, 'done')

    def test_07_qc_qty_correction_skips_guard(self):
        """Taking a reserved roll out is blocked, except with the QC correction context; Odoo then frees the reservation."""
        a = self._picking()
        line_a = self._line(a, 10)
        loss = self.product.property_stock_inventory
        vals = {
            'name': 'qc', 'product_id': self.product.id, 'product_uom': self.product.uom_id.id, 'product_uom_qty': 10,
            'location_id': self.rack.id, 'location_dest_id': loss.id, 'is_inventory': True, 'picked': True,
            'move_line_ids': [(0, 0, {
                'product_id': self.product.id, 'product_uom_id': self.product.uom_id.id, 'lot_id': self.lot.id,
                'quantity': 10, 'location_id': self.rack.id, 'location_dest_id': loss.id, 'picked': True})]}
        with self.assertRaisesRegex(UserError, a.name):
            self.env['stock.move'].create(vals)
        move = self.env['stock.move'].with_context(x_skip_lot_guard=True).create(vals)
        move._action_done()
        self.assertEqual(move.state, 'done')
        self.assertFalse(line_a.exists().quantity)
