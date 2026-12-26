from odoo.exceptions import AccessError
from odoo.tests import new_test_user, tagged
from odoo.tests.common import TransactionCase


@tagged('post_install', '-at_install')
class TestReservedRecompute(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.wh = cls.env['stock.warehouse'].search([('company_id', '=', cls.env.company.id)], limit=1)
        cls.stock = cls.wh.lot_stock_id
        cls.product = cls.env['product.product'].create({'name': 'RR Roll', 'type': 'product', 'tracking': 'lot'})
        cls.lot = cls.env['stock.lot'].create({'name': 'RR-L1', 'product_id': cls.product.id})
        cls.lot2 = cls.env['stock.lot'].create({'name': 'RR-L2', 'product_id': cls.product.id})
        Quant = cls.env['stock.quant']
        Quant._update_available_quantity(cls.product, cls.stock, 10, lot_id=cls.lot)
        Quant._update_available_quantity(cls.product, cls.stock, 5, lot_id=cls.lot2)
        cls.q1 = Quant._gather(cls.product, cls.stock, lot_id=cls.lot, strict=True)
        cls.q2 = Quant._gather(cls.product, cls.stock, lot_id=cls.lot2, strict=True)
        # a DO that really holds 4 of lot 1
        pk = cls.env['stock.picking'].create({
            'picking_type_id': cls.wh.out_type_id.id, 'location_id': cls.stock.id,
            'location_dest_id': cls.env.ref('stock.stock_location_customers').id})
        cls.env['stock.move'].create({
            'name': 'rr', 'picking_id': pk.id, 'product_id': cls.product.id, 'product_uom_qty': 4,
            'product_uom': cls.product.uom_id.id, 'location_id': pk.location_id.id, 'location_dest_id': pk.location_dest_id.id})
        pk.action_confirm()
        pk.move_ids.move_line_ids.unlink()
        cls.env['stock.move.line'].create({
            'picking_id': pk.id, 'move_id': pk.move_ids.id, 'product_id': cls.product.id, 'product_uom_id': cls.product.uom_id.id,
            'location_id': cls.stock.id, 'location_dest_id': pk.location_dest_id.id, 'lot_id': cls.lot.id, 'quantity': 4})
        cls.picking = pk
        # corrupt: lot 1 reserved -8 (Return from Subcon case), lot 2 reserved 5 with no line
        cls.q1.sudo().write({'reserved_quantity': -8})
        cls.q2.sudo().write({'reserved_quantity': 5})
        cls.Log = cls.env['x_reserved_log']

    def _logs(self, status):
        return self.Log.search([('x_product_id', '=', self.product.id), ('x_status', '=', status)])

    def test_01_preview_changes_nothing(self):
        action = self.env['stock.quant'].action_x_preview_recompute_reserved()
        self.assertEqual(self.q1.reserved_quantity, -8)
        logs = self._logs('preview')
        self.assertEqual(len(logs), 2)
        row = logs.filtered(lambda r: r.x_lot_id == self.lot)
        self.assertEqual((row.x_jenis, row.x_reserved_new, row.x_selisih), ('minus', 4, 12))
        self.assertIn(self.picking.name, row.x_dokumen)
        self.assertEqual(logs.filtered(lambda r: r.x_lot_id == self.lot2).x_jenis, 'nol')
        self.assertIn('Preview:', action['name'])

    def test_02_apply_then_revert(self):
        self.env['stock.quant'].action_x_preview_recompute_reserved()
        self.env['stock.quant'].action_x_recompute_reserved()
        self.assertEqual((self.q1.reserved_quantity, self.q2.reserved_quantity), (4, 0))
        self.assertFalse(self._logs('preview'), 'old preview rows are cleared')
        self.assertEqual(len(self._logs('applied')), 2)
        # lot 2 changed after the recompute: revert must skip it
        self.q2.sudo().write({'reserved_quantity': 1})
        msg = self.env['stock.quant'].action_x_revert_recompute()['params']['message']
        self.assertEqual((self.q1.reserved_quantity, self.q2.reserved_quantity), (-8, 1))
        self.assertIn('1 rolls restored, 1 skipped', msg)
        self.assertEqual(len(self._logs('reverted')), 2)

    def test_03_second_run_finds_nothing(self):
        self.env['stock.quant'].action_x_recompute_reserved()
        self.env['stock.quant'].action_x_preview_recompute_reserved()
        self.assertFalse(self._logs('preview'))

    def test_04_settings_only(self):
        user = new_test_user(self.env, 'rr_stock', groups='base.group_user,stock.group_stock_manager')
        with self.assertRaises(AccessError):
            self.env['stock.quant'].with_user(user).action_x_recompute_reserved()
        with self.assertRaises(AccessError):
            self.env['stock.quant'].with_user(user).action_x_revert_recompute()
