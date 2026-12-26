from odoo.exceptions import UserError
from odoo.tests import new_test_user, tagged
from odoo.tests.common import TransactionCase


@tagged('post_install', '-at_install')
class TestCancelQc(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.canceller = new_test_user(cls.env, 'cqc_user', groups='base.group_user,stock.group_stock_user,mst17_qc_cancel.group_cancel_qc')
        cls.canceller.email = 'cqc@example.com'
        cls.other = new_test_user(cls.env, 'cqc_other', groups='base.group_user,stock.group_stock_user')
        cls.wh = cls.env['stock.warehouse'].search([('company_id', '=', cls.env.company.id)], limit=1)
        cls.product = cls.env['product.product'].create({'name': 'CQC Roll', 'type': 'product', 'tracking': 'lot'})
        cls.Check = cls.env['sh.quality.check.line']

    def _requested(self):
        """Receipt with one roll and a requested QC, as Request QC on live leaves it."""
        pk = self.env['stock.picking'].create({
            'picking_type_id': self.wh.in_type_id.id, 'location_id': self.env.ref('stock.stock_location_suppliers').id,
            'location_dest_id': self.wh.lot_stock_id.id})
        move = self.env['stock.move'].create({
            'name': 'cqc', 'picking_id': pk.id, 'product_id': self.product.id, 'product_uom_qty': 10,
            'product_uom': self.product.uom_id.id, 'location_id': pk.location_id.id, 'location_dest_id': pk.location_dest_id.id})
        pk.action_confirm()
        move.move_line_ids.write({'lot_name': 'CQC-%s' % pk.id, 'quantity': 10})
        ml = move.move_line_ids
        ml.write({'qc_request_status': 'QC Requested', 'qc_request_count': 1})
        check = self.Check.create({'name': 'QC %s' % pk.id, 'picking_id': pk.id, 'product_id': self.product.id,
                                   'stock_move_line_id': ml.id})
        return pk, ml, check

    def _cancel(self, check, reason='double request', user=None):
        user = user or self.canceller
        action = check.with_user(user).action_x_cancel_qc_open()
        dialog = self.env['x_cancel_qc_dialog'].with_user(user).with_context(action['context']).create({'x_reason': reason})
        return dialog.action_x_confirm()

    def test_01_only_group(self):
        _pk, _ml, check = self._requested()
        with self.assertRaises(UserError):
            check.with_user(self.other).action_x_cancel_qc_open()

    def test_02_cancel_keeps_record_and_clears_request(self):
        pk, ml, check = self._requested()
        self._cancel(check)
        self.assertTrue(check.x_cancelled)
        self.assertEqual(check.x_cancel_reason, 'double request')
        self.assertFalse(ml.qc_request_status)
        self.assertEqual(ml.qc_request_count, 0)
        self.assertIn('QC cancelled by', check.message_ids[0].body)
        self.assertIn('double request', pk.message_ids[0].body)

    def test_03_started_qc_refused(self):
        _pk, _ml, check = self._requested()
        check.pass_fail_type = 'pass'
        with self.assertRaisesRegex(UserError, 'already started'):
            self._cancel(check)
        self.assertFalse(check.x_cancelled)

    def test_04_quality_alert_refused(self):
        _pk, _ml, check = self._requested()
        self.env['sh.quality.alert'].create({'name': 'A', 'qc_line_id': check.id})
        with self.assertRaisesRegex(UserError, 'Quality Alert'):
            self._cancel(check)

    def test_05_done_transfer_keeps_count(self):
        pk, ml, check = self._requested()
        pk.move_ids.picked = True
        pk.button_validate()
        self.assertEqual(pk.state, 'done')
        with self.assertRaisesRegex(UserError, 'enter the Cancel reason'):
            check.with_user(self.canceller)._x_cancel_qc('  ')
        self._cancel(check, 'roll already in stock')
        self.assertFalse(ml.qc_request_status)
        self.assertEqual(ml.qc_request_count, 1, 'count kept: blocks a new request on a done transfer')
        self.assertIn('already done', check.message_ids[0].body)

    def test_06_cancelled_qc_cannot_be_edited(self):
        _pk, _ml, check = self._requested()
        self._cancel(check)
        with self.assertRaises(UserError):
            check.write({'name': 'edited'})
        with self.assertRaises(UserError):
            check.action_validate()

    def test_07_other_active_check_keeps_badge(self):
        pk, ml, check = self._requested()
        self.Check.create({'name': 'QC second', 'picking_id': pk.id, 'product_id': self.product.id, 'stock_move_line_id': ml.id})
        self._cancel(check)
        self.assertEqual(ml.qc_request_status, 'QC Requested')

    def test_08_row_button_opens_dialog(self):
        _pk, ml, check = self._requested()
        action = ml.with_user(self.canceller).action_x_cancel_qc_request()
        self.assertEqual(action['context']['default_x_check_ids'], [(6, 0, check.ids)])
        _pk2, ml2, _c2 = self._requested()
        ml2.qc_request_status = False
        with self.assertRaises(UserError):
            ml2.with_user(self.canceller).action_x_cancel_qc_request()

    def test_09_user_without_email_posts_as_odoobot(self):
        self.canceller.email = False
        _pk, _ml, check = self._requested()
        self._cancel(check)
        msg = check.message_ids[0]
        self.assertEqual(msg.author_id, self.env.ref('base.partner_root'))
        self.assertIn(self.canceller.name, msg.body)
