from datetime import timedelta

from odoo import Command, fields
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged("post_install", "-at_install")
class TestExtraColumns(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.sales = new_test_user(env, "xc_sales", groups="sales_team.group_sale_salesman")
        cls.other = new_test_user(env, "xc_other", groups="sales_team.group_sale_salesman_all_leads")
        cls.employee = new_test_user(env, "xc_employee", groups="base.group_user")
        cls.team, cls.team_2 = env["crm.team"].create([{"name": "XC Team"}, {"name": "XC Team 2"}])
        cls.partner = env["res.partner"].create({"name": "XC Customer", "ref": "XC-01", "user_id": cls.sales.id,
                                                 "team_id": cls.team.id})
        cls.product = env["product.product"].create({"name": "XC Fabric", "type": "product"})

    def _move(self, product, picking_type, days_ago, done=True):
        customers = self.env.ref("stock.stock_location_customers")
        stock = picking_type.warehouse_id.lot_stock_id
        incoming = picking_type.code == "incoming"
        picking = self.env["stock.picking"].create({
            "picking_type_id": picking_type.id, "location_id": (customers if incoming else stock).id,
            "location_dest_id": (stock if incoming else customers).id,
            "move_ids": [Command.create({"name": product.name, "product_id": product.id, "product_uom_qty": 5,
                                         "location_id": (customers if incoming else stock).id,
                                         "location_dest_id": (stock if incoming else customers).id})]})
        picking.action_confirm()
        if done:
            picking.move_ids.write({"quantity": 5, "picked": True})
            picking._action_done()
            picking.move_ids.date = fields.Datetime.now().replace(microsecond=0) - timedelta(days=days_ago)
        return picking.move_ids

    def test_last_receipt_date(self):
        warehouse = self.env.ref("stock.warehouse0")
        template = self.product.product_tmpl_id
        attribute = self.env["product.attribute"].create({
            "name": "XC Color", "value_ids": [Command.create({"name": "Red"}), Command.create({"name": "Blue"})]})
        colors = self.env["product.template"].create({
            "name": "XC Colors", "type": "product", "attribute_line_ids": [Command.create({
                "attribute_id": attribute.id, "value_ids": [Command.set(attribute.value_ids.ids)]})]})
        self._move(self.product, warehouse.in_type_id, 9)
        last = self._move(self.product, warehouse.in_type_id, 4)
        self._move(self.product, warehouse.out_type_id, 1)
        self._move(self.product, warehouse.in_type_id, 0, done=False)
        self._move(colors.product_variant_ids[0], warehouse.in_type_id, 8)
        newest = self._move(colors.product_variant_ids[1], warehouse.in_type_id, 2)
        never = self.env["product.template"].create({"name": "XC Never"})
        products = (template | colors | never).with_user(self.employee)
        self.assertEqual(products.mapped("x_last_receipt_date"), [last.date, newest.date, False])
        newest.product_id.active = False
        colors.invalidate_recordset(["x_last_receipt_date"])
        self.assertEqual(colors.x_last_receipt_date, newest.date, "An archived color still counts")

    def _order(self, user, qty, confirm=True):
        order = self.env["sale.order"].create({
            "partner_id": self.partner.id, "user_id": user.id,
            "order_line": [Command.create({"product_id": self.product.id, "product_uom_qty": qty})]})
        if confirm:
            order.action_confirm()
        return order

    def test_total_qty_ordered(self):
        self._order(self.sales, 10)
        self._order(self.other, 7)
        self._order(self.sales, 100, confirm=False)
        self._order(self.sales, 50)._action_cancel()
        empty = self.env["res.partner"].create({"name": "XC Empty"})
        self.assertEqual((self.partner | empty).mapped("x_total_qty_ordered"), [17, 0])
        self.assertEqual(self.partner.with_user(self.sales).x_total_qty_ordered, 10, "Own orders only")
        self.assertEqual(self.partner.with_user(self.other).x_total_qty_ordered, 17)

    def test_contact_list_without_order_access(self):
        Partner = self.env["res.partner"]
        view = self.env.ref("base.view_partner_tree").id
        self.assertIn("x_total_qty_ordered", Partner.with_user(self.sales).get_view(view, "tree")["arch"])
        self.assertNotIn("x_total_qty_ordered", Partner.with_user(self.employee).get_view(view, "tree")["arch"])

    def test_payment_and_ledger_follow_contact(self):
        payment = self.env["account.payment"].create({
            "payment_type": "inbound", "partner_type": "customer", "partner_id": self.partner.id, "amount": 100})
        self.assertEqual((payment.x_sales_contact, payment.x_team_contact), (self.sales, self.team))
        line = payment.move_id.line_ids[0]
        self.assertEqual((line.x_contact_ref, line.x_sales_team_id), ("XC-01", self.team))
        self.partner.write({"user_id": self.other.id, "team_id": self.team_2.id})
        self.assertEqual((payment.x_sales_contact, payment.x_team_contact), (self.other, self.team_2))
        self.assertEqual(line.x_sales_team_id, self.team_2)
        arch = self.env["account.move.line"].get_view(self.env.ref("account.view_move_line_tree_grouped_partner").id, "tree")["arch"]
        self.assertIn("x_sales_team_id", arch)

    def test_subcon_remaining(self):
        closed, dyeing = self.env["subcontracting.state"].create([{"name": "CLOSED"}, {"name": "Dyeing"}])
        subcon = self.env["subcontracting"].create({"vendor_id": self.partner.id, "subcon_line_ids": [
            Command.create({"product_id": self.product.id, "quantity": 10, "quantity_produced": produced, "vendor_state": state})
            for produced, state in ((4, False), (4, dyeing.id), (4, closed.id), (12, dyeing.id))]})
        self.assertEqual(subcon.subcon_line_ids.mapped("x_remaining_qty"), [6, 6, 0, 0])
        subcon.subcon_line_ids[1].vendor_state = closed
        self.assertEqual(subcon.subcon_line_ids[1].x_remaining_qty, 0)
