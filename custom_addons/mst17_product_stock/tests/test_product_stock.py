from lxml import etree

from odoo import Command
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestProductStock(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.wh = env.ref("stock.warehouse0")
        Location = env["stock.location"]

        def area(name):
            return Location.search([("complete_name", "=", "WH/Stock/" + name)], limit=1) or Location.create(
                {"name": name, "location_id": cls.wh.lot_stock_id.id})
        cls.partner = env["res.partner"].create({"name": "PS Partner"})
        cls.product = env["product.product"].create({"name": "PS Fabric; 150 cm", "type": "product", "barcode": "PS0001"})
        cls.qc = area("QC0500")
        for location, qty in ((cls.wh.lot_stock_id, 100), (cls.qc, 40), (area("SAM0500"), 5)):
            env["stock.quant"]._update_available_quantity(cls.product, location, qty)

    def _subcon(self, qty, produced=0, status=None, uom=None):
        status = status and self.env["subcontracting.state"].create({"name": status}).id
        subcon = self.env["subcontracting"].create({
            "vendor_id": self.partner.id,
            "subcon_line_ids": [Command.create({"product_id": self.product.id, "quantity": qty, "quantity_produced": produced,
                                                "vendor_state": status, "uom_id": (uom or self.product.uom_id).id})]})
        subcon.prepare_process()
        return subcon

    def _sell(self, qty):
        order = self.env["sale.order"].create({
            "partner_id": self.partner.id,
            "order_line": [Command.create({"product_id": self.product.id, "product_uom_qty": qty})]})
        order.action_confirm()
        return order

    def test_ready_to_sell(self):
        product = self.product
        self.assertEqual((product.x_qty_on_qc, product.x_qty_sample, product.x_ready_to_sell), (40, 5, 100))
        self._sell(120)
        product.invalidate_recordset()
        self.assertEqual(product.x_ready_to_sell, 25)

    def test_subcon_remaining(self):
        product = self.product
        first = self._subcon(50, produced=20)
        self._subcon(10, status="Finishing")  # a production step: still to come
        self._subcon(1000, status="Closed")
        self._subcon(1, uom=self.env.ref("uom.product_uom_dozen"))
        self._subcon(5, produced=8)
        self.assertAlmostEqual(product.x_total_subcon_remaining, 30 + 10 + 12)
        first.action_close_subcon()
        self.assertAlmostEqual(product.x_total_subcon_remaining, 22)

    def test_forecasted_2_is_stored_and_ignores_the_warehouse_filter(self):
        other = self.env["stock.warehouse"].create({"name": "PS Other", "code": "PSO"})
        product = self.product
        self._sell(30)
        self._subcon(20)
        Product = self.env["product.product"].with_context(warehouse=other.id)
        self.assertTrue(Product.search([("id", "=", product.id), ("x_virtual_available_2", "=", 135)],
                                       order="x_virtual_available_2 desc"))  # 145 - 30 + 20
        self._sell(200)
        self.assertTrue(Product.search([("id", "=", product.id), ("x_virtual_available_2", "<", -50)]))

    def test_views_and_menu(self):
        arch = etree.fromstring(self.env["product.product"].get_view(
            self.env.ref("stock.product_product_stock_tree").id, "tree")["arch"])
        self.assertTrue(arch.xpath("//field[@name='x_virtual_available_2']") and arch.xpath("//field[@name='x_total_subcon_remaining']"))
        user = self.env["res.users"].with_context(no_reset_password=True).create({
            "name": "PS Sales", "login": "ps_sales",
            "groups_id": [Command.set([self.env.ref("base.group_user").id, self.env.ref("sales_team.group_sale_salesman").id])]})
        self.assertIn(self.env.ref("mst17_product_stock.menu_booking_forecast_sales").id,
                      self.env["ir.ui.menu"].with_user(user)._visible_menu_ids())
        self._subcon(20)
        self.assertEqual(self.product.with_user(user).x_total_subcon_remaining, 20)
        self.assertEqual(self.product.with_user(user).x_ready_to_sell, 100)

    def test_labels(self):
        self.env["stock.quant"]._update_available_quantity(self.product, self.wh.lot_stock_id, 1134.5)
        template = self.product.product_tmpl_id
        for report in ("action_label_clean", "action_label_denim"):
            html = self.env["ir.actions.report"]._render_qweb_html(
                "mst17_product_stock." + report, template.ids)[0].decode()
            text = " ".join(" ".join(etree.HTML(html).itertext()).split())
            self.assertIn("1,234.5", text)
            self.assertIn("PS0001", text)
            self.assertIn("PS Fabric; 150 cm", text)
