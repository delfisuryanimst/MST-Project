from odoo.exceptions import AccessError
from odoo.tests import new_test_user, tagged
from odoo.tests.common import TransactionCase

from ..models.hakatex_po import VENDOR_REF
from ..models.shrinkage_calc import refs


@tagged('post_install', '-at_install')
class TestHakatexShrinkage(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Shrinkage = cls.env['x_hakatex_shrinkage']
        cls.warehouse = cls.env['stock.warehouse'].search([], limit=1)
        cls.stock = cls.warehouse.lot_stock_id
        cls.supplier = cls.env.ref('stock.stock_location_suppliers')
        cls.vendor = cls.env['res.partner'].create({'name': 'Hakatex Test', 'ref': VENDOR_REF})
        cls.tag = cls.env['product.tag'].create({'name': 'HKTest'})
        cls.fabric, cls.other = cls.env['product.product'].create([
            {'name': 'PRN HKTest Red', 'type': 'product', 'product_tag_ids': [(6, 0, cls.tag.ids)]},
            {'name': 'PRN HKTest Blue', 'type': 'product', 'product_tag_ids': [(6, 0, cls.tag.ids)]}])
        cls.greige = cls.env['product.product'].create({'name': 'Grg HKTest', 'type': 'product'})
        cls.user = new_test_user(cls.env, 'hk_stock', groups='base.group_user,stock.group_stock_user')

    def _po(self, lines, greige_ref=False):
        po = self.env['purchase.order'].create({
            'partner_id': self.vendor.id, 'incoterm_location': greige_ref,
            'order_line': [(0, 0, {'product_id': p.id, 'product_qty': q, 'price_unit': 1}) for p, q in lines]})
        po.button_confirm()
        return po

    def _move(self, name, picking_type, src, dst, product, qty, **vals):
        picking = self.env['stock.picking'].create({
            'name': name, 'picking_type_id': picking_type.id, 'location_id': src.id, 'location_dest_id': dst.id,
            'origin': vals.pop('origin', False), 'note': vals.pop('note', False)})
        move = self.env['stock.move'].create({
            'name': name, 'picking_id': picking.id, 'product_id': product.id, 'product_uom_qty': qty,
            'product_uom': product.uom_id.id, 'location_id': src.id, 'location_dest_id': dst.id, **vals})
        move.quantity = qty
        move.picked = True
        picking._action_done()
        return move

    def _receive(self, line, qty, name='WH/IN/HK001', **vals):
        return self._move(name, self.warehouse.in_type_id, self.supplier, self.stock, line.product_id, qty, purchase_line_id=line.id, **vals)

    def _return(self, line, qty, name='WH/RTN/HK001', **vals):
        return self._move(name, self.warehouse.out_type_id, self.stock, self.supplier, line.product_id, qty, purchase_line_id=line.id, **vals)

    def _rows(self, po):
        self.Shrinkage.action_x_recalculate()
        return self.Shrinkage.search([('x_po_id', '=', po.id)], order='x_line_no')

    def test_01_shrinkage_with_shared_greige(self):
        self._move('WH/OUT/HK900', self.warehouse.out_type_id, self.stock, self.env.ref('stock.stock_location_customers'), self.greige, 1000)
        po = self._po([(self.fabric, 300), (self.other, 700)], 'WH/OUT/HK900')
        self._receive(po.order_line[0], 300, qty_a0=280, qty_b0=20)
        qcp = self.env['stock.picking'].create({
            'name': 'WH/QCP/HK1', 'picking_type_id': self.warehouse.int_type_id.id, 'location_id': self.stock.id, 'location_dest_id': self.stock.id})
        self.env['sh.quality.check.line'].create({
            'product_id': self.fabric.id, 'picking_id': qcp.id, 'qty_to_test': 300, 'yard_counter_qty': 290, 'pass_qty': 280, 'down_qty': 10})
        self.env['x_greige_bgrade'].create({'x_po_name': po.name, 'x_product_id': self.fabric.id, 'x_qty': 5})
        first, second = self._rows(po)
        self.assertEqual((first.x_qty_greige, second.x_qty_greige), (300, 700), 'greige is shared by demand')
        self.assertAlmostEqual(first.x_shrinkage_pct, (300 - 290 * 0.9144) / 300 * 100, 4)
        self.assertEqual((first.x_finish, first.x_grade_check, first.x_qty_b, first.x_b_bs_finish), (300, 'valid', 15, 5))
        self.assertEqual((first.x_out_greige, second.x_out_greige), ('WH/OUT/HK900', False), 'shown once per group')
        self.assertEqual(second.x_grade_check, 'no_receipt')

    def test_02_return_follows_receipt_grades(self):
        po = self._po([(self.fabric, 100)])
        self._receive(po.order_line, 100, qty_a0=80, qty_b0=20)
        self._return(po.order_line, 10, origin='Return of WH/IN/HK001')
        self.env['x_greige_manual'].create({'x_po_name': po.name.lower(), 'x_qty': 95})
        row = self._rows(po)
        self.assertEqual((row.x_finish, row.x_qty_a0, row.x_qty_b_recv, row.x_qty_return), (90, 72, 18, 10))
        self.assertEqual((row.x_qty_greige, row.x_greige_src), (95, 'Manual'), 'the source stays readable when there is a return')
        self._return(po.order_line, 4, name='WH/RTN/HK002', origin='unknown')
        row = self._rows(po)
        self.assertEqual(row.x_qty_a0, 68, 'a return without receipt is taken from grade A')
        self.assertIn('Return without origin WH/IN: 4.0', row.x_remarks)

    def test_03_not_valid_grades(self):
        po = self._po([(self.fabric, 100)])
        self._receive(po.order_line, 100, qty_b0=30)
        row = self._rows(po)
        self.assertEqual((row.x_grade_check, row.x_qty_a0), ('not_valid', 70))

    def test_04_admin_return_is_left_out(self):
        po = self._po([(self.fabric, 100)])
        self._receive(po.order_line, 100, qty_a0=100)
        self._receive(po.order_line, 50, name='WH/IN/HK002', qty_a0=50)
        self._return(po.order_line, 50, origin='Return of WH/IN/HK002', note='<p>RETUR&nbsp;<b>Admin</b></p>')
        row = self._rows(po)
        self.assertEqual((row.x_finish, row.x_qty_return, row.x_qty_admin_return), (100, 0, 50))
        self.assertEqual(row.x_reference, 'WH/IN/HK001')

    def test_05_po_check(self):
        po = self._po([(self.fabric, 1)])
        local = po.copy({'partner_id': self.env['res.partner'].create({'name': 'Other'}).id})
        check = lambda name: self.env['x_greige_manual'].create({'x_po_name': name}).x_po_check
        self.assertEqual([check(n) for n in (po.name, local.name, 'NOPE-1', False)], ['ok', 'not_hakatex', 'not_found', 'empty'])

    def test_06_open_and_access(self):
        po = self._po([(self.fabric, 1)])
        Report = self.Shrinkage.with_user(self.user)
        self.assertEqual(Report.action_x_open()['res_model'], 'x_hakatex_shrinkage')
        calculated = self.Shrinkage.search([]).ids
        Report.action_x_open()
        self.assertEqual(self.Shrinkage.search([]).ids, calculated, 'not recalculated within 10 minutes')
        self.env['x_hakatex_po'].with_user(self.user).action_x_open_bgrade()
        self.assertEqual(self.env['x_hakatex_po'].search([('x_po_id', '=', po.id)]).x_product_ids, self.fabric)
        with self.assertRaises(AccessError):
            self.env['x_greige_manual'].with_user(self.user).create({'x_qty': 1})
        with self.assertRaises(AccessError):
            self.Shrinkage.with_user(new_test_user(self.env, 'hk_none', groups='base.group_user')).action_x_recalculate()

    def test_07_refs(self):
        self.assertEqual(refs('Return of wh/in/001, WH/OUT/A-2 WH/IN/001', 'WH/IN/', 'WH/OUT/'), ['WH/IN/001', 'WH/OUT/A-2'])

    def _qc(self, lots, date, name='WH/QCP/HK1'):
        """lots: {roll: (yard counter, down)}"""
        qcp = self.env['stock.picking'].create({
            'name': name, 'picking_type_id': self.warehouse.int_type_id.id, 'location_id': self.stock.id, 'location_dest_id': self.stock.id})
        qcp.date_done = date
        self.env['sh.quality.check.line'].create([{
            'product_id': self.fabric.id, 'picking_id': qcp.id, 'lot_name': lot, 'qty_to_test': counter,
            'yard_counter_qty': counter, 'pass_qty': counter - down, 'down_qty': down} for lot, (counter, down) in lots.items()])

    def _set_lots(self, move, lots):
        """Split the move over rolls, the way old done transfers look."""
        qty = move.quantity
        for lot in lots:
            line = move.move_line_ids[:1].copy({'lot_name': lot, 'quantity': 1})
            self.env.flush_all()
            self.env.cr.execute('UPDATE stock_move_line SET quantity = %s WHERE id = %s', (qty / len(lots), line.id))
        self.env.cr.execute('DELETE FROM stock_move_line WHERE move_id = %s AND lot_name IS NULL', (move.id,))
        self.env.cr.execute('UPDATE stock_move SET quantity = %s WHERE id = %s', (qty, move.id))
        self.env.invalidate_all()

    def test_08_returned_rolls_are_not_in_qc(self):
        po = self._po([(self.fabric, 100)])
        self._set_lots(self._receive(po.order_line, 100, qty_a0=100), ['R1', 'R2'])
        self._qc({'r1 ': (50, 20), 'R2': (50, 5)}, '2026-01-10')
        self.assertEqual(self._rows(po).x_down, 25)
        back = self._return(po.order_line, 50, origin='Return of WH/IN/HK001')
        self._set_lots(back, ['R1'])
        back.picking_id.date_done = '2026-01-20'
        row = self._rows(po)
        self.assertEqual((row.x_finish, row.x_qty_to_test, row.x_yard_counter, row.x_down, row.x_b_bs_finish_pct), (50, 50, 50, 5, 10))
        self._set_lots(self._receive(po.order_line, 50, name='WH/IN/HK002', qty_a0=50), ['R1'])
        self._qc({'R1': (50, 2)}, '2026-01-30', 'WH/QCP/HK2')
        self.assertEqual(self._rows(po).x_down, 7, 'the roll came in again: only its new QC counts')

    def test_09_greige_sent_once_per_group(self):
        self._move('WH/OUT/HK901', self.warehouse.out_type_id, self.stock, self.env.ref('stock.stock_location_customers'), self.greige, 900)
        first = self._po([(self.fabric, 300)], 'WH/OUT/HK901')
        second = self._po([(self.other, 600)], 'WH/OUT/HK901')
        rows = self._rows(second) + self.Shrinkage.search([('x_po_id', '=', first.id)])
        self.assertEqual(rows.mapped('x_out_greige_qty'), [900, 0], 'on the newest PO, the first line in the list')
        self.assertEqual(rows.mapped('x_out_greige'), ['WH/OUT/HK901', False])
        self.assertEqual(rows.mapped('x_qty_greige'), [600, 300])

    def test_10_partial_admin_return(self):
        po = self._po([(self.fabric, 100)])
        self._set_lots(self._receive(po.order_line, 100, qty_a0=80, qty_b0=20), ['R1', 'R2'])
        self._qc({'R1': (50, 20), 'R2': (50, 5)}, '2026-01-10')
        self._set_lots(self._return(po.order_line, 50, origin='Return of WH/IN/HK001', note='<p>1 ROLL RETUR ADMIN</p>'), ['R1'])
        row = self._rows(po)
        self.assertEqual((row.x_finish, row.x_qty_a0, row.x_qty_b_recv, row.x_grade_check), (50, 40, 10, 'valid'))
        self.assertEqual((row.x_qty_return, row.x_qty_admin_return, row.x_down, row.x_reference), (0, 50, 5, 'WH/IN/HK001'))

    def test_11_menu_for_every_reader(self):
        menus = {'hk_buyer': ('purchase.group_purchase_user', 'menu_shrinkage'), 'hk_wh': ('stock.group_stock_user', 'menu_shrinkage_stock_report')}
        for login, (group, menu) in menus.items():
            user = new_test_user(self.env, login, groups='base.group_user,' + group)
            menu = self.env.ref('mst17_hakatex_shrinkage.' + menu)
            visible = self.env['ir.ui.menu'].with_user(user)._visible_menu_ids()
            while menu:
                self.assertIn(menu.id, visible, login)
                menu = menu.parent_id
