from datetime import timedelta

from odoo import fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import Form, TransactionCase, new_test_user, tagged


@tagged('post_install', '-at_install')
class TestDispatch(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.wh = cls.env['stock.warehouse'].search([('company_id', '=', cls.env.company.id)], limit=1)
        cls.wh.code = 'WH'
        cls.partner = cls.env['res.partner'].create({'name': 'Dispatch Customer'})
        cls.prod_a, cls.prod_b = cls.env['product.product'].create([
            {'name': 'Dispatch A', 'type': 'product'}, {'name': 'Dispatch B', 'type': 'product'}])
        for p in (cls.prod_a, cls.prod_b):
            cls.env['stock.quant']._update_available_quantity(p, cls.wh.lot_stock_id, 1000)
        cls.tomorrow = fields.Date.context_today(cls.env['res.users']) + timedelta(days=2)

    def _so(self, qa=100, qb=50):
        so = self.env['sale.order'].create({'partner_id': self.partner.id, 'warehouse_id': self.wh.id, 'order_line': [
            (0, 0, {'product_id': self.prod_a.id, 'product_uom_qty': qa}),
            (0, 0, {'product_id': self.prod_b.id, 'product_uom_qty': qb})]})
        so.action_confirm()
        return so, so.picking_ids

    def _dispatch(self, pk, **vals):
        wiz = pk.env['x_perintah_kirim_wiz'].with_context(default_x_picking_id=pk.id).create(
            dict({'x_tanggal': self.tomorrow}, **vals))
        return wiz.action_x_process()

    def _move(self, pk, product):
        return pk.move_ids.filtered(lambda m: m.product_id == product and m.state != 'cancel')

    def test_01_whole_picking(self):
        so, pk = self._so()
        self.assertTrue(pk.x_pakai_dispatch)
        res = self._dispatch(pk)
        self.assertEqual(res['params']['next']['res_id'], pk.id)
        self.assertEqual((pk.x_status_kirim, pk.printed, pk.x_tgl_kirim_pertama), ('perintah', True, self.tomorrow))
        self.assertEqual((pk.scheduled_date + timedelta(hours=7)).date(), self.tomorrow)
        self.assertEqual(len(so.picking_ids), 1)
        self.assertFalse(pk.x_sudah_reschedule)

    def test_02_split_and_revert_line(self):
        so, pk = self._so()
        self._move(pk, self.prod_a).x_qty_kirim = 40
        new = self.env['stock.picking'].browse(self._dispatch(pk)['params']['next']['res_id'])
        self.assertNotEqual(new, pk)
        self.assertEqual(new.x_perintah_kirim_dari_id, pk)
        self.assertEqual(new.move_ids.mapped('product_uom_qty'), [40])
        self.assertEqual(self._move(pk, self.prod_a).product_uom_qty, 60)
        self.assertFalse(pk.x_status_kirim == 'perintah')
        # ↺ the line goes back and merges into the same SO line
        new.move_ids.action_x_revert()
        self.assertEqual(self._move(pk, self.prod_a).product_uom_qty, 100)
        self.assertEqual((new.state, new.x_status_kirim), ('cancel', 'cancel'))

    def test_03_over_demand_and_existing_picking(self):
        so, pk = self._so()
        self._move(pk, self.prod_a).x_qty_kirim = 40
        new = self.env['stock.picking'].browse(self._dispatch(pk)['params']['next']['res_id'])
        wiz = self.env['x_perintah_kirim_wiz'].with_context(default_x_picking_id=pk.id).create({})
        self.assertEqual(wiz.x_jml_wh_out_ada, 1)
        self._move(pk, self.prod_b).x_qty_kirim = 60  # more than Demand 50
        res = self._dispatch(pk, x_kirim_ke='ada', x_gabung_ke_id=new.id)
        self.assertIn('more than Demand', res['params']['message'])
        self.assertEqual(self._move(new, self.prod_b).product_uom_qty, 60)
        self.assertEqual(self._move(pk, self.prod_a).product_uom_qty, 60)
        with self.assertRaises(UserError):
            self._dispatch(pk, x_kirim_ke='ada', x_gabung_ke_id=pk.id)

    def test_04_revert_all(self):
        so, pk = self._so()
        self._dispatch(pk)
        res = pk.action_x_revert_all()
        self.assertEqual(res['tag'], 'display_notification')
        self.assertEqual((pk.x_status_kirim, pk.printed, pk.state != 'cancel'), ('belum', False, True))
        # split picking: Revert All empties and cancels it
        self._move(pk, self.prod_a).x_qty_kirim = 10
        new = self.env['stock.picking'].browse(self._dispatch(pk)['params']['next']['res_id'])
        new.action_x_revert_all()
        self.assertEqual(new.x_status_kirim, 'cancel')
        self.assertEqual(self._move(pk, self.prod_a).product_uom_qty, 100)
        self.assertFalse(new.move_ids)
        with self.assertRaises(UserError):  # not dispatched
            pk.move_ids.action_x_revert()

    def test_05_confirm_dialog(self):
        so, pk = self._so()
        self._dispatch(pk)
        pk.action_assign()
        self.assertTrue(pk.x_sudah_disiapkan)
        act = pk.action_x_revert_all_confirm()
        dialog = self.env['x_dispatch_confirm'].browse(act['res_id'])
        self.assertTrue(dialog.x_semua)
        dialog.action_x_confirm()
        self.assertEqual(pk.x_status_kirim, 'belum')

    def test_06_backorder_and_cancel(self):
        so, pk = self._so()
        self._dispatch(pk)
        pk.action_assign()
        self._move(pk, self.prod_a).quantity = 30
        self._move(pk, self.prod_b).quantity = 50
        pk.move_ids.picked = True
        res = pk.button_validate()
        Form(self.env['stock.backorder.confirmation'].with_context(res['context'])).save().process()
        bo = so.picking_ids - pk
        self.assertEqual((bo.backorder_id, bo.x_status_kirim, bo.printed), (pk, 'perintah', True))
        bo.action_cancel()
        self.assertEqual(bo.x_status_kirim, 'cancel')

    def test_07_so_qty_guard(self):
        so, pk = self._so()
        self._dispatch(pk)
        line = so.order_line.filtered(lambda l: l.product_id == self.prod_a)
        with self.assertRaises(ValidationError):
            line.product_uom_qty = 80
        line.product_uom_qty = 120  # increase is fine

    def test_08_checks(self):
        so, pk = self._so()
        with self.assertRaises(UserError):
            self._dispatch(pk, x_tanggal=self.tomorrow - timedelta(days=5))
        with self.assertRaises(UserError):
            self._dispatch(pk, x_tanggal=False)
        receipt = self.env['stock.picking'].create({
            'picking_type_id': self.wh.in_type_id.id, 'partner_id': self.partner.id,
            'location_id': self.env.ref('stock.stock_location_suppliers').id, 'location_dest_id': self.wh.lot_stock_id.id})
        self.assertFalse(receipt.x_pakai_dispatch)
        with self.assertRaises(UserError):
            receipt.action_x_dispatch_open()
        wh2 = self.env['stock.warehouse'].create({'name': 'Other WH', 'code': 'OT2'})
        self.assertFalse(self.env['stock.picking'].new({'picking_type_id': wh2.out_type_id.id}).x_pakai_dispatch)

    def test_09_access(self):
        so, pk = self._so()
        ppic = new_test_user(self.env, 'dsp_ppic', groups='stock.group_stock_user,sales_team.group_sale_salesman,mst17_dispatch.group_dispatch')
        other = new_test_user(self.env, 'dsp_other', groups='stock.group_stock_user')
        self.assertEqual(pk.with_user(ppic).action_x_dispatch_open()['res_model'], 'x_perintah_kirim_wiz')
        self._dispatch(pk.with_user(ppic))
        self.assertEqual(pk.x_status_kirim, 'perintah')
        with self.assertRaises(AccessError):
            self.env['x_perintah_kirim_wiz'].with_user(other).create({'x_picking_id': pk.id})
