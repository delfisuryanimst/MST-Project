from lxml import etree

from odoo.tests import new_test_user, tagged
from odoo.tests.common import TransactionCase


@tagged('post_install', '-at_install')
class TestStockLock(TransactionCase):

    def _arch(self, user, xmlid):
        view = self.env.ref(xmlid)
        arch = self.env['stock.quant'].with_user(user).get_views([(view.id, 'list')])['views']['list']['arch']
        return etree.fromstring(arch)

    def test_01_on_hand_readonly(self):
        admin = new_test_user(self.env, 'lock_admin', groups='base.group_user,stock.group_stock_manager')
        tree = self._arch(admin, 'stock.view_stock_quant_tree_editable')
        self.assertEqual(tree.xpath("//field[@name='inventory_quantity_auto_apply']")[0].get('readonly'), '1')

    def test_02_counted_only_for_counter(self):
        g = 'base.group_user,stock.group_stock_manager'
        staff = new_test_user(self.env, 'lock_staff', groups=g)
        counter = new_test_user(self.env, 'lock_counter', groups=g + ',mst17_stock_lock.group_physical_inventory_counter')
        xmlid = 'stock.view_stock_quant_tree_inventory_editable'
        staff_tree, counter_tree = self._arch(staff, xmlid), self._arch(counter, xmlid)
        staff_fields = staff_tree.xpath("//field[@name='inventory_quantity']")
        self.assertEqual(len(staff_fields), 1)
        self.assertEqual(staff_fields[0].get('readonly'), '1')
        self.assertFalse(staff_tree.xpath("//button[@name='action_set_inventory_quantity']"))
        self.assertFalse(staff_tree.xpath("//button[@name='action_clear_inventory_quantity']"))
        counter_fields = counter_tree.xpath("//field[@name='inventory_quantity']")
        self.assertEqual(len(counter_fields), 1)
        self.assertNotEqual(counter_fields[0].get('readonly'), '1')
        self.assertTrue(counter_tree.xpath("//button[@name='action_set_inventory_quantity']"))
