from odoo.exceptions import UserError
from odoo.tests import Form, new_test_user, tagged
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
        cls.user = new_test_user(cls.env, 'grade_wh', groups='base.group_user,stock.group_stock_user')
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

    def _validate_from_list(self, pickings):
        return self.env.ref('stock.action_validate_picking').with_user(self.user).with_context(
            active_model='stock.picking', active_id=pickings[0].id, active_ids=pickings.ids).run()

    def _ready(self, lot, **grades):
        pk = self._receipt()
        pk.move_ids.quantity = 100
        pk.move_ids.move_line_ids.lot_name = lot
        pk.move_ids.write(grades)
        return pk

    def test_05_list_validate_is_stopped(self):
        good, wrong = self._ready('GL1', qty_a0=100), self._ready('GL2', qty_a0=80)
        with self.assertRaisesRegex(UserError, r'line 1 \(FAB1\) 20 short') as error:
            self._validate_from_list(good + wrong)
        self.assertIn(wrong.name, str(error.exception))
        self.assertNotIn(good.name, str(error.exception))
        self.assertNotIn('done', (good + wrong).mapped('state'), 'nothing of the selection is validated')
        wrong.move_ids.qty_b0 = 20
        self._validate_from_list(good + wrong)
        self.assertEqual((good + wrong).mapped('state'), ['done', 'done'])

    def test_06_other_ways_stay_the_same(self):
        other = self.receipts.copy({'name': 'Receipts 1 step', 'sequence_code': 'IN1'})
        pk = self._receipt(self.plain, ptype=other)
        pk.move_ids.quantity = 100
        self._validate_from_list(pk)
        self.assertEqual(pk.state, 'done', 'only WH receipts are checked')
        mobile = self._ready('GL3', qty_a0=80)
        mobile.button_validate()
        self.assertEqual(mobile.state, 'done', 'MST Mobile calls button_validate itself: not blocked')
