from odoo.tests import tagged
from odoo.tests.common import TransactionCase


@tagged('post_install', '-at_install')
class TestFillSecondary(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if 'sh_sec_uom' not in cls.env['purchase.order.line']._fields:
            cls.skipTest(cls, 'no secondary unit module (install local_secondary_unit locally)')
        cls.yard = cls.env.ref('uom.product_uom_yard')
        cls.meter = cls.env.ref('uom.product_uom_meter')
        cls.kg = cls.env.ref('uom.product_uom_kgm')
        cls.vendor = cls.env['res.partner'].create({'name': 'Sec Vendor'})
        cls.fabric = cls.env['product.product'].create({'name': 'Sec Fabric', 'uom_id': cls.yard.id, 'uom_po_id': cls.yard.id})
        cls.yarn = cls.env['product.product'].create({'name': 'Sec Yarn', 'default_code': 'YARN', 'uom_id': cls.yard.id,
                                                      'uom_po_id': cls.yard.id})

    def _po(self, product, qty):
        return self.env['purchase.order'].create({'partner_id': self.vendor.id, 'order_line': [(0, 0, {
            'product_id': product.id, 'product_qty': qty, 'product_uom': self.yard.id, 'price_unit': 1})]})

    def test_01_fill_and_skip(self):
        po_ok, po_skip = self._po(self.fabric, 100), self._po(self.yarn, 10)
        # products get a secondary unit after the lines exist
        self.fabric.write({'sh_is_secondary_unit': True, 'sh_secondary_uom': self.meter.id})
        self.yarn.write({'sh_is_secondary_unit': True, 'sh_secondary_uom': self.kg.id})
        msg = (po_ok | po_skip).action_x_fill_secondary_unit()['params']['message']
        line = po_ok.order_line
        self.assertEqual((line.sh_sec_uom, line.sh_sec_qty), (self.meter, 91.44))
        self.assertEqual(line.product_qty, 100, 'Quantity not touched')
        self.assertFalse(po_skip.order_line.sh_sec_uom)
        self.assertIn('1 line(s) filled, 1 skipped', msg)
        self.assertIn('YARN', msg)
        self.assertIn('0 line(s) filled', po_ok.action_x_fill_secondary_unit()['params']['message'], 'rerun = nothing')

    def test_02_cancelled_po_left_alone(self):
        po = self._po(self.fabric, 50)
        po.button_cancel()
        self.fabric.write({'sh_is_secondary_unit': True, 'sh_secondary_uom': self.meter.id})
        po.action_x_fill_secondary_unit()
        self.assertFalse(po.order_line.sh_sec_uom)
