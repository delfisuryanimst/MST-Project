from odoo.exceptions import AccessError
from odoo.tests import new_test_user, tagged
from odoo.tests.common import TransactionCase


@tagged('post_install', '-at_install')
class TestSecondaryCheck(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if 'sh_sec_qty' not in cls.env['stock.move']._fields:
            cls.skipTest(cls, 'no secondary unit module (install local_secondary_move locally)')
        cls.wh = cls.env['stock.warehouse'].search([('company_id', '=', cls.env.company.id)], limit=1)
        cls.yard, cls.meter = cls.env.ref('uom.product_uom_yard'), cls.env.ref('uom.product_uom_meter')
        cls.kg = cls.env.ref('uom.product_uom_kgm')
        cls.fabric, cls.yarn, cls.plain = cls.env['product.product'].create([
            {'name': 'SC %s' % name, 'type': 'product', 'uom_id': cls.yard.id, 'uom_po_id': cls.yard.id, 'sh_is_secondary_unit': bool(sec),
             'sh_secondary_uom': sec and sec.id} for name, sec in (('Fabric', cls.meter), ('Yarn', cls.kg), ('Plain', False))])
        cls.env['stock.picking'].search([('x_status_kirim', '=', 'perintah')]).x_status_kirim = False
        cls.source = cls._picking(cls.fabric, 60)
        cls.dispatch = cls._picking(cls.fabric, 100, x_status_kirim='perintah', x_perintah_kirim_dari_id=cls.source.id)

    @classmethod
    def _picking(cls, product, qty, **vals):
        places = {'location_id': cls.wh.lot_stock_id.id, 'location_dest_id': cls.env.ref('stock.stock_location_customers').id}
        picking = cls.env['stock.picking'].create({'picking_type_id': cls.wh.out_type_id.id, **places, **vals, 'move_ids': [(0, 0, {
            'name': 'sc', 'product_id': product.id, 'product_uom': product.uom_id.id, 'product_uom_qty': qty, **places})]})
        picking.move_ids._action_confirm(merge=False)
        return picking

    def _values(self, picking):
        move = picking.move_ids
        return move.sh_sec_qty, move.sh_sec_done_qty, move.sh_sec_uom

    def _check(self):
        return self.env['stock.picking'].action_x_check_secondary()

    def test_01_check_lists_dispatch_and_source(self):
        other = self._picking(self.fabric, 10)
        ids = self._check()['domain'][0][2]
        self.assertEqual(set(ids), {self.source.id, self.dispatch.id})
        self.assertNotIn(other.id, ids, 'only Dispatch transfers')
        self.assertEqual(self._values(self.dispatch)[0], 0, 'check changes nothing')

    def test_02_fix_then_check(self):
        self.dispatch.move_ids.quantity = 50
        message = (self.source | self.dispatch).action_x_fix_secondary()['params']['message']
        self.assertIn('2 line(s) fixed on 2 Dispatch', message)
        self.assertEqual(self._values(self.dispatch), (91.44, 45.72, self.meter))
        self.assertEqual(self._values(self.source), (54.86, 0, self.meter))
        self.assertEqual((self.dispatch.move_ids.product_uom_qty, self.dispatch.move_ids.quantity), (100, 50), 'Demand and Quantity not touched')
        self.assertIn('2 line(s) on 2 Dispatch transfer(s) checked. All correct.', self._check()['params']['message'])
        self.assertIn('0 line(s) fixed', self.dispatch.action_x_fix_secondary()['params']['message'], 'rerun = nothing')

    def test_03_other_transfers_ignored(self):
        other = self._picking(self.fabric, 10)
        params = (other | self.dispatch).action_x_fix_secondary()['params']
        self.assertIn('1 non-Dispatch transfer(s) ignored', params['message'])
        self.assertEqual(params['type'], 'warning')
        self.assertFalse(self._values(other)[2])

    def test_04_other_unit_category_and_no_secondary(self):
        yarn = self._picking(self.yarn, 10, x_status_kirim='perintah')
        plain = self._picking(self.plain, 10, x_status_kirim='perintah')
        action = self._check()
        self.assertIn(yarn.id, action['domain'][0][2])
        self.assertNotIn(plain.id, action['domain'][0][2])
        self.assertIn('UoM category differs: 1', action['name'])
        message = (yarn | plain).action_x_fix_secondary()['params']['message']
        self.assertIn('0 line(s) fixed on 2 Dispatch transfer(s), 1 skipped (UoM category differs): %s' % yarn.name, message)

    def test_05_closed_transfers_left_alone(self):
        self.dispatch.action_cancel()
        self.dispatch.x_status_kirim = 'perintah'
        self.dispatch.action_x_fix_secondary()
        self.assertFalse(self._values(self.dispatch)[2])

    def test_06_same_rounding_as_dispatch(self):
        for qty in (6.25, 0.13, 118.75, 99.37):  # 6.25 y = 5.715 m
            self.dispatch.move_ids.product_uom_qty = qty
            self.dispatch.action_x_fix_secondary()
            self.source.action_x_fix_secondary()
            self.dispatch.move_ids._x_fix_secondary()
            self.assertIn('All correct', self._check()['params'].get('message', ''), qty)

    def test_07_needs_write_access(self):
        user = new_test_user(self.env, 'sc_user', groups='base.group_user')
        with self.assertRaises(AccessError):
            self.dispatch.with_user(user).action_x_fix_secondary()
