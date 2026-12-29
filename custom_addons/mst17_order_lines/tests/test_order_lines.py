from datetime import datetime

from odoo import Command
from odoo.tests import TransactionCase, tagged
from odoo.tools.safe_eval import safe_eval


@tagged("post_install", "-at_install")
class TestOrderLines(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.wh = env.ref("stock.warehouse0")
        cls.stock = cls.wh.lot_stock_id
        Location = env["stock.location"]

        def area(name):
            return Location.search([("complete_name", "=", "WH/Stock/" + name)], limit=1) or Location.create(
                {"name": name, "location_id": cls.stock.id})
        cls.qc, cls.sample = area("QC0500"), area("SAM0500")
        cls.partner = env["res.partner"].create({"name": "OL Customer"})
        cls.product = env["product.product"].create({"name": "OL Fabric", "type": "product"})
        for location, qty in ((cls.stock, 100), (cls.qc, 40), (cls.sample, 5)):
            env["stock.quant"]._update_available_quantity(cls.product, location, qty)
        cls.sales = cls._user("ol_sales", "sales_team.group_sale_salesman")

    @classmethod
    def _user(cls, login, group):
        return cls.env["res.users"].with_context(no_reset_password=True).create({
            "name": login, "login": login,
            "groups_id": [Command.set([cls.env.ref("base.group_user").id, cls.env.ref(group).id])]})

    def _line(self, qty=30, user=None, **line):
        return self.env["sale.order"].create({
            "partner_id": self.partner.id, "warehouse_id": self.wh.id, "user_id": (user or self.sales).id,
            "client_order_ref": "PO-1",
            "order_line": [Command.create({"product_id": self.product.id, "product_uom_qty": qty, **line})]}).order_line

    def test_stock_numbers(self):
        line = self._line()
        self.assertEqual((line.x_stock_on_hand, line.x_stock_on_qc, line.x_stock_reserved_qc), (105, 40, 0))
        self.assertEqual(line.x_ready_to_sell, 100)  # 145 - QC 40 - sample 5
        self._line(120).order_id.action_confirm()
        line.invalidate_recordset()
        self.assertEqual(line.x_ready_to_sell, 25)  # 145 - outgoing 120

    def test_stock_in_unit_of_the_line(self):
        dozen = self.env.ref("uom.product_uom_dozen")
        line = self._line(2, product_uom=dozen.id)
        self.assertAlmostEqual(line.x_stock_on_hand, 105 / 12)
        self.assertAlmostEqual(line.x_stock_on_qc, 40 / 12)
        self.assertAlmostEqual(line.x_ready_to_sell, 100 / 12)

    def test_order_fields_and_delivery_status(self):
        line = self._line()
        order = line.order_id
        order.tag_ids = [Command.create({"name": "OL A"}), Command.create({"name": "OL B"})]
        self.assertEqual((line.x_client_order_ref, line.x_create_date_order), ("PO-1", order.create_date))
        self.assertEqual(set(line.x_order_category.split(", ")), {"OL A", "OL B"})
        self.assertEqual(line.x_delivery_status_export, "Not Delivered")
        order.action_confirm()
        self.assertEqual((line.x_delivery_status, line.x_date_order), ("pending", order.date_order))
        order.picking_ids.move_ids.write({"quantity": 10, "picked": True})
        order.picking_ids.with_context(skip_backorder=True).button_validate()
        self.assertEqual((line.x_qty_outstanding, line.x_delivery_status), (20, "partial"))
        self.assertEqual(line.x_delivery_status_export, "Partially Delivered")

    def _po(self, origin, day, confirm=True):
        po = self.env["purchase.order"].create({
            "partner_id": self.partner.id, "origin": origin,
            "order_line": [Command.create({"product_id": self.product.id, "product_qty": 1, "price_unit": 1,
                                           "date_planned": day})]})
        if confirm:
            po.button_confirm()
        return po

    def test_expected_arrival_and_vendor_status(self):
        line, other = self._line(), self._line()
        order = line.order_id
        self.assertEqual((line.x_expected_arrival_date_2, line.x_vendor_status), (False, False))
        order.tag_ids = [Command.create({"name": "Fresh Order"})]
        self.assertEqual(line.x_expected_arrival_date_2, "Waiting PO")
        self._po(order.name, datetime(2027, 3, 1, 5), confirm=False)
        self._po("%s, SXX" % order.name, datetime(2027, 1, 10, 5))
        self._po(order.name, datetime(2027, 1, 8, 5))
        lines = (line | other).with_user(self.sales)
        lines.invalidate_recordset()
        self.assertEqual(lines.mapped("x_expected_arrival_date_2"), ["2027-01-10", False])
        self.assertEqual(lines.mapped("x_vendor_status"), ["Waiting Vendor Status", False])

    def test_subcon(self):
        if "sale_ids" not in self.env.get("subcontracting", self.partner)._fields:
            self.skipTest("no subcon module")
        line = self._line()
        state = self.env["subcontracting.state"].create({"name": "Dyeing"})
        subcon = self.env["subcontracting"].create({
            "vendor_id": self.partner.id, "sale_ids": [Command.set(line.order_id.ids)], "order_date": "2027-01-01",
            "subcon_line_ids": [Command.create({"product_id": self.product.id, "expected_arrival_date": "2027-02-05",
                                                "vendor_state": state.id})]})
        self.assertFalse(line.x_vendor_status)
        subcon.prepare_process()
        self._po(line.order_id.name, datetime(2027, 1, 8, 5))
        line.invalidate_recordset()
        self.assertEqual((line.x_expected_arrival_date_2, line.x_vendor_status), ("2027-02-05", "Dyeing"))

    def test_menus_and_team_domain(self):
        def seen(user, ref):
            return self.env.ref("mst17_order_lines." + ref).id in self.env["ir.ui.menu"].with_user(user)._visible_menu_ids()
        manager = self._user("ol_manager", "sales_team.group_sale_manager")
        self.assertTrue(seen(self.sales, "menu_order_lines_team") and seen(manager, "menu_order_lines_admin"))
        self.assertFalse(seen(self.sales, "menu_order_lines_admin"))
        own, other = self._line(), self._line(user=manager)
        other.order_id.team_id = False
        (own | other).order_id.action_confirm()
        domain = safe_eval(self.env.ref("mst17_order_lines.action_order_lines_team").domain, {"uid": self.sales.id})
        found = self.env["sale.order.line"].search(domain + [("id", "in", (own | other).ids)])
        self.assertEqual(found, own)
