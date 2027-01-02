from odoo import Command
from odoo.tests import Form, TransactionCase, new_test_user, tagged

from ..models.sale_order_line import BOOKING_FORECAST


@tagged("post_install", "-at_install")
class TestBookingForecast(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.warehouse = cls.env["stock.warehouse"].search([("company_id", "=", cls.env.company.id)], limit=1)
        cls.stock = cls.warehouse.lot_stock_id
        cls.partner = cls.env["res.partner"].create({"name": "Booking Forecast Customer"})
        cls.product = cls.env["product.product"].create({"name": "Booking Forecast Fabric", "type": "product"})
        cls.env["stock.quant"]._update_available_quantity(cls.product, cls.stock, 1921.31)
        suppliers, customers = (cls.env.ref(f"stock.stock_location_{name}") for name in ("suppliers", "customers"))
        cls._move(570.40, cls.stock, customers, cls.warehouse.out_type_id)
        cls._move(4990.17, suppliers, cls.stock, cls.warehouse.in_type_id)

    @classmethod
    def _move(cls, qty, source, dest, picking_type):
        cls.env["stock.move"].create({
            "name": "booking forecast", "product_id": cls.product.id, "product_uom_qty": qty,
            "location_id": source.id, "location_dest_id": dest.id, "picking_type_id": picking_type.id,
        })._action_confirm()

    def _quotation(self, **vals):
        return self.env["sale.order"].create({
            "partner_id": self.partner.id, "warehouse_id": self.warehouse.id,
            "order_line": [Command.create({"product_id": self.product.id, "product_uom_qty": 1875, **vals})],
        }).order_line

    def _numbers(self, line):
        return {row["name"]: row["qty"] for row in line.booking_forecast}

    def test_numbers(self):
        numbers = self._numbers(self._quotation())
        expected = {"qty_available": 1921.31, "incoming_qty": 4990.17, "outgoing_qty": 570.40, "reservation_count": 0,
                    "x_total_subcon_remaining": 0, "x_qty_on_qc": 0, "x_ready_to_sell": 1350.91, "free_stock": 1350.91, "x_virtual_available_2": 6341.08}
        self.assertEqual(set(numbers), set(expected))
        for name, qty in expected.items():
            self.assertAlmostEqual(numbers[name], qty, 2, name)

    def test_numbers_are_columns_of_the_list(self):
        arch = self.env.ref("mst17_product_stock.x_booking_forecast_ready_to_sell_qc").arch
        for name, _label in BOOKING_FORECAST:
            self.assertIn(f'name="{name}"', arch)

    def _forecast_free_stock(self):
        report = self.env["stock.forecasted_product_product"].with_context(warehouse=self.warehouse.id)
        lines = report._get_report_data(product_ids=self.product.ids)["lines"]
        return sum(l["quantity"] for l in lines if not l["move_in"] and not l["move_out"] and not l["in_transit"])

    def test_free_stock_same_as_forecast_report(self):
        """Rolls that wait for QC in WH/Input are in Ready to Sell, not in Free Stock. Nor does an internal transfer change it."""
        self.env["stock.quant"]._update_available_quantity(self.product, self.warehouse.wh_input_stock_loc_id, 500)
        shelf = self.env["stock.location"].create({"name": "Shelf", "location_id": self.stock.id})
        self._move(46, self.stock, shelf, self.warehouse.int_type_id)
        numbers = self._numbers(self._quotation())
        self.assertAlmostEqual(numbers["x_ready_to_sell"], 1850.91, 2)
        self.assertAlmostEqual(numbers["free_stock"], 1350.91, 2)
        self.assertAlmostEqual(numbers["free_stock"], self._forecast_free_stock(), 2)

    def test_free_stock_without_deliveries_and_other_warehouse(self):
        self.product = self.env["product.product"].create({"name": "No Delivery Fabric", "type": "product"})
        self.env["stock.quant"]._update_available_quantity(self.product, self.stock, 300)
        line = self._quotation()
        self.assertEqual(self._numbers(line)["free_stock"], 300)
        line.order_id.warehouse_id = self.env["stock.warehouse"].create({"name": "Forecast Other", "code": "BFO"})
        self.assertEqual(self._numbers(line)["free_stock"], 0)

    def test_free_stock_never_negative(self):
        self._move(3000, self.stock, self.env.ref("stock.stock_location_customers"), self.warehouse.out_type_id)
        self.assertEqual(self._numbers(self._quotation())["free_stock"], 0)

    def test_open_list(self):
        user = new_test_user(self.env, "booking_forecast_open", "sales_team.group_sale_salesman")
        action = self.product.with_user(user).action_x_booking_forecast()
        self.assertEqual(self.env[action["res_model"]].with_user(user).search(action["domain"]), self.product)

    def test_line_unit(self):
        numbers = self._numbers(self._quotation(product_uom=self.env.ref("uom.product_uom_dozen").id))
        self.assertAlmostEqual(numbers["x_ready_to_sell"], 112.58, 2)

    def test_salesperson_sees_it_while_typing(self):
        user = new_test_user(self.env, "booking_forecast_sales", "sales_team.group_sale_salesman")
        with Form(self.env["sale.order"].with_user(user)) as order:
            order.partner_id = self.partner
            with order.order_line.new() as line:
                line.product_id = self.product
                self.assertAlmostEqual(self._numbers(line)["x_ready_to_sell"], 1350.91, 2)

    def test_confirmed_order_has_none(self):
        line = self._quotation()
        line.order_id.action_confirm()
        self.assertFalse(line.booking_forecast)
