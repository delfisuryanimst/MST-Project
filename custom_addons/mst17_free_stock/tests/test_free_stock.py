from odoo import Command, fields
from odoo.tests import Form, TransactionCase, new_test_user, tagged


@tagged("post_install", "-at_install")
class TestFreeStock(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.warehouse = cls.env["stock.warehouse"].search([("company_id", "=", cls.env.company.id)], limit=1)
        cls.stock = cls.warehouse.lot_stock_id
        cls.customers = cls.env.ref("stock.stock_location_customers")
        cls.partner = cls.env["res.partner"].create({"name": "Free Stock Customer"})
        cls.product = cls.env["product.product"].create({"name": "Free Stock Fabric", "type": "product"})
        cls.env["stock.quant"]._update_available_quantity(cls.product, cls.stock, 1921.31)

    def _move(self, qty, source, dest, picking_type, days=0):
        move = self.env["stock.move"].create({
            "name": "free stock", "product_id": self.product.id, "product_uom_qty": qty,
            "location_id": source.id, "location_dest_id": dest.id, "picking_type_id": picking_type.id,
            "date": fields.Datetime.add(fields.Datetime.now(), days=days),
        })
        move._action_confirm(merge=False)
        move._do_unreserve()
        return move

    def _quotation(self, *lines):
        return self.env["sale.order"].create({
            "partner_id": self.partner.id, "warehouse_id": self.warehouse.id,
            "order_line": [Command.create({"product_id": self.product.id, "product_uom_qty": 1875, **vals}) for vals in lines or [{}]],
        }).order_line

    def _forecast_free_stock(self):
        report = self.env["stock.forecasted_product_product"].with_context(warehouse=self.warehouse.id)
        lines = report._get_report_data(product_ids=self.product.ids)["lines"]
        return sum(l["quantity"] for l in lines if not l["move_in"] and not l["move_out"] and not l["in_transit"])

    def test_same_as_forecast_report(self):
        """The case of S14508: two open deliveries not reserved, 46 reserved by an internal transfer, two receipts."""
        out, internal = self.warehouse.out_type_id, self.warehouse.int_type_id
        self._move(370.40, self.stock, self.customers, out, days=-90)
        self._move(200, self.stock, self.customers, out, days=30)
        shelf = self.env["stock.location"].create({"name": "Shelf", "location_id": self.stock.id})
        self._move(46, self.stock, shelf, internal)._action_assign()
        self._move(4921.25, self.env.ref("stock.stock_location_suppliers"), self.stock, self.warehouse.in_type_id, days=28)
        line = self._quotation()
        self.assertAlmostEqual(line.free_qty_today, 1875.31, 2)
        self.assertAlmostEqual(line.free_stock_qty, 1350.91, 2)
        self.assertAlmostEqual(line.free_stock_qty, self._forecast_free_stock(), 2)

    def test_stock_waiting_in_input_is_not_free(self):
        """Received rolls that wait for QC in WH/Input are on hand, but the report does not call them free."""
        self.env["stock.quant"]._update_available_quantity(self.product, self.warehouse.wh_input_stock_loc_id, 500)
        self.assertAlmostEqual(self._quotation().free_stock_qty, 1921.31, 2)
        self._move(100, self.stock, self.customers, self.warehouse.out_type_id)
        line = self._quotation()
        self.assertAlmostEqual(line.free_stock_qty, 1821.31, 2)
        self.assertAlmostEqual(line.free_stock_qty, self._forecast_free_stock(), 2)

    def test_salesperson_sees_it_while_typing(self):
        user = new_test_user(self.env, "free_stock_sales", "sales_team.group_sale_salesman")
        self._move(100, self.stock, self.customers, self.warehouse.out_type_id)
        with Form(self.env["sale.order"].with_user(user)) as order:
            order.partner_id = self.partner
            with order.order_line.new() as line:
                line.product_id = self.product
                self.assertAlmostEqual(line.free_stock_qty, 1821.31, 2)

    def test_never_negative(self):
        self._move(3000, self.stock, self.customers, self.warehouse.out_type_id)
        self.assertEqual(self._quotation().free_stock_qty, 0)

    def test_line_unit(self):
        line = self._quotation({"product_uom": self.env.ref("uom.product_uom_dozen").id})
        self.assertAlmostEqual(line.free_stock_qty, 160.10, 2)

    def test_other_warehouse(self):
        other = self.env["stock.warehouse"].create({"name": "Free Stock Other", "code": "FSO"})
        line = self._quotation()
        line.order_id.warehouse_id = other
        self.assertEqual(line.free_stock_qty, 0)

    def test_confirmed_order_has_no_value(self):
        line = self._quotation()
        line.order_id.action_confirm()
        self.assertEqual(line.free_stock_qty, 0)
