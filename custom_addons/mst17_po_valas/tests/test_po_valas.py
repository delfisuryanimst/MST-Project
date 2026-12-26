from odoo.exceptions import UserError
from odoo.tests import new_test_user, tagged
from odoo.tests.common import TransactionCase


@tagged('post_install', '-at_install')
class TestPoValas(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.usd = cls.env.ref('base.USD')
        cls.usd.active = True
        cls.import_vendor = cls.env['res.partner'].create({
            'name': 'Valas Vendor', 'x_pakai_harga_valas': True, 'x_mata_uang_valas_id': cls.usd.id})
        cls.local_vendor = cls.env['res.partner'].create({'name': 'Local Vendor'})
        cls.product = cls.env['product.product'].create({'name': 'Valas Fabric', 'type': 'consu'})

    def _po(self, vendor, qty=10, price=150000, valas=10):
        return self.env['purchase.order'].create({'partner_id': vendor.id, 'order_line': [(0, 0, {
            'product_id': self.product.id, 'product_qty': qty, 'price_unit': price, 'x_harga_valas': valas})]})

    def test_01_currency_from_vendor(self):
        po = self._po(self.import_vendor)
        self.assertEqual(po.x_mata_uang_valas_id, self.usd)
        self.assertFalse(self._po(self.local_vendor).x_mata_uang_valas_id)
        contact = self.env['res.partner'].create({'name': 'Sales', 'parent_id': self.import_vendor.id})
        self.assertEqual(self._po(contact).x_mata_uang_valas_id, self.usd, 'taken from the company of the contact')

    def test_02_totals_and_ratio(self):
        po = self._po(self.import_vendor, qty=10, price=150000, valas=10)
        line = po.order_line
        self.assertEqual(line.x_subtotal_valas, 100)
        self.assertEqual(po.x_total_valas, 100)
        self.assertEqual(line.x_rasio_valas, 15000)

    def test_03_print_valas(self):
        po = self._po(self.import_vendor)
        buyer = new_test_user(self.env, 'valas_buyer', groups='base.group_user,purchase.group_purchase_user')
        action = po.with_user(buyer).action_x_print_valas()
        self.assertEqual(action['report_name'], 'mst17_po_valas.report_po_valas')
        html = self.env['ir.actions.report']._render_qweb_html('mst17_po_valas.report_po_valas', po.ids)[0].decode()
        self.assertIn('USD', html)
        with self.assertRaisesRegex(UserError, 'tidak memakai harga valas'):
            (po | self._po(self.local_vendor)).action_x_print_valas()

    def test_04_set_valas_currency(self):
        user = new_test_user(self.env, 'valas_user', groups='base.group_user,purchase.group_purchase_user,mst17_po_valas.group_valas_price')
        old = self._po(self.import_vendor)
        old.x_mata_uang_valas_id = False
        local = self._po(self.local_vendor)
        msg = (old | local).with_user(user).action_x_set_valas_currency()['params']['message']
        self.assertEqual(old.x_mata_uang_valas_id, self.usd)
        self.assertFalse(local.x_mata_uang_valas_id)
        self.assertIn('1 PO diisi', msg)
        self.assertIn('vendor tidak dicentang', msg)
        other = new_test_user(self.env, 'valas_other', groups='base.group_user,purchase.group_purchase_user')
        with self.assertRaises(UserError):
            old.with_user(other).action_x_set_valas_currency()
