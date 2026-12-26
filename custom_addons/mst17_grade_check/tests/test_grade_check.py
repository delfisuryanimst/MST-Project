from odoo.tests import Form, tagged
from odoo.tests.common import TransactionCase


@tagged('post_install', '-at_install')
class TestGradeCheck(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.wh = cls.env['stock.warehouse'].search([('company_id', '=', cls.env.company.id)], limit=1)
        cls.wh.code = 'WH'
        cls.receipts = cls.wh.in_type_id
        cls.receipts.name = 'Receipts'
        cls.fabric = cls.env['product.product'].create({'name': 'Grade Fabric', 'default_code': 'FAB1', 'type': 'product',
                                                        'tracking': 'lot'})
        cls.plain = cls.env['product.product'].create({'name': 'Plain', 'type': 'product'})

    def _receipt(self, product=None, qty=100, ptype=None):
        ptype = ptype or self.receipts
        pk = self.env['stock.picking'].create({
            'picking_type_id': ptype.id, 'location_id': self.env.ref('stock.stock_location_suppliers').id,
            'location_dest_id': ptype.default_location_dest_id.id})
        self.env['stock.move'].create({
            'name': 'grade', 'picking_id': pk.id, 'product_id': (product or self.fabric).id, 'product_uom_qty': qty,
            'product_uom': (product or self.fabric).uom_id.id, 'location_id': pk.location_id.id,
            'location_dest_id': pk.location_dest_id.id})
        pk.action_confirm()
        return pk

    def test_01_grades_short_then_ok(self):
        pk = self._receipt()
        move = pk.move_ids
        move.quantity = 100
        move.write({'qty_a0': 60, 'qty_b0': 20})
        self.assertTrue(pk.x_grade_mismatch)
        self.assertEqual(move.x_grade_difference, 20)
        self.assertIn('Line 1 (FAB1): <b>20 short</b>', pk.x_grade_mismatch_lines)
        move.qty_bs = 25
        self.assertIn('5 over', pk.x_grade_mismatch_lines)
        move.qty_bs = 20
        self.assertFalse(pk.x_grade_mismatch)
        self.assertFalse(pk.x_grade_mismatch_lines)

    def test_02_not_received_and_not_lot_skipped(self):
        pk0 = self._receipt()
        pk0.move_ids.quantity = 0
        self.assertFalse(pk0.x_grade_mismatch, 'Quantity 0 = not received yet')
        pk = self._receipt(self.plain)
        pk.move_ids.quantity = 100
        self.assertFalse(pk.x_grade_mismatch, 'not lot-tracked')

    def test_03_only_wh_receipts(self):
        other = self.receipts.copy({'name': 'Receipts 1 step', 'sequence_code': 'IN1'})
        pk = self._receipt(ptype=other)
        pk.move_ids.quantity = 100
        self.assertFalse(pk.x_grade_mismatch)

    def test_04_form_shows_grey_validate(self):
        pk = self._receipt()
        pk.move_ids.quantity = 100
        arch = pk.get_views([(False, 'form')])['views']['form']['arch']
        self.assertIn('Grade total must equal Quantity', arch)
        self.assertTrue(Form(pk).x_grade_mismatch)
