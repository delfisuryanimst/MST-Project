from datetime import timedelta

from odoo import Command, fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import Form, TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestDeliveryRequest(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.wh = env.ref("stock.warehouse0")
        cls.stock = cls.wh.lot_stock_id
        cls.customers = env.ref("stock.stock_location_customers")
        cls.partner = env["res.partner"].create({"name": "Request Customer"})
        Product = env["product.product"]
        cls.orion = Product.create({"name": "Req Orion", "detailed_type": "product", "list_price": 10})
        cls.ottawa = Product.create({"name": "Req Ottawa", "detailed_type": "product", "list_price": 20})
        for product in (cls.orion, cls.ottawa):
            env["stock.quant"]._update_available_quantity(product, cls.stock, 5000)
        cls.so = cls._sale_order(cls, [(cls.orion, 1000), (cls.ottawa, 500)])
        cls.delivery = cls.so.picking_ids
        group = env.ref("mst17_delivery_request.group_delivery_request")
        cls.admin_sales = env["res.users"].create({
            "name": "Req Admin Sales", "login": "req_admin_sales", "email": "req_admin_sales@example.com",
            "tz": "Asia/Jakarta", "groups_id": [(6, 0, [env.ref("sales_team.group_sale_salesman_all_leads").id, group.id])]})
        cls.warehouse = env["res.users"].create({
            "name": "Req Warehouse", "login": "req_warehouse", "email": "req_warehouse@example.com",
            "tz": "Asia/Jakarta", "groups_id": [(6, 0, [env.ref("stock.group_stock_user").id])]})
        cls.today = fields.Date.today()
        cls.future = cls.today + timedelta(days=3)

    def _sale_order(self, lines):
        so = self.env["sale.order"].create({
            "partner_id": self.partner.id, "warehouse_id": self.wh.id,
            "order_line": [(0, 0, {"product_id": p.id, "product_uom_qty": q}) for p, q in lines]})
        so.action_confirm()
        return so

    def _move(self, product, picking=None):
        return (picking or self.delivery).move_ids.filtered(lambda m: m.product_id == product and m.state != "cancel")

    def _wizard(self, picking, mode, **values):
        action = getattr(picking.with_user(self.admin_sales),
                         "action_open_order" if mode == "order" else "action_open_change_date")()
        wizard = self.env[action["res_model"]].with_user(self.admin_sales).with_context(action["context"]).create(
            {"date": self.future, **values})
        return wizard.action_process()

    def _order(self, quantities=None, picking=None, date=None, note=False):
        """Admin fills Qty Kirim and gives the Perintah Kirim; returns (notification, delivery that ships)."""
        picking = picking or self.delivery
        before = picking.sale_id.picking_ids
        for product, qty in (quantities or {}).items():
            self._move(product, picking).with_user(self.admin_sales).request_qty = qty
        result = self._wizard(picking, "order", date=date or self.future, note=note)
        return result, (picking.sale_id.picking_ids - before) or picking

    def _fill(self, picking, product, qty):
        picking.action_assign()
        move = self._move(product, picking)
        move.quantity = qty
        move.picked = True

    def _validate(self, picking, product, qty):
        self._fill(picking, product, qty)
        return picking.with_user(self.warehouse).button_validate()

    def _backorder(self, action):
        wizard = Form(self.env[action["res_model"]].with_user(self.warehouse).with_context(action["context"])).save()
        wizard.process()

    # Perintah Kirim

    def test_new_delivery_waits_for_order(self):
        self.assertEqual(self.delivery.delivery_state, "waiting")

    def test_order_part(self):
        # P-01: Qty Kirim on 1 line: a NEW delivery is ordered, this one keeps the rest and keeps waiting.
        orion_line = self._move(self.orion).sale_line_id
        result, ship = self._order({self.orion: 300}, note="tahap 1")
        self.assertNotEqual(ship, self.delivery)
        self.assertEqual(result["params"]["type"], "success")
        self.assertIn(ship.name, result["params"]["message"])
        self.assertEqual((ship.delivery_state, ship.priority), ("ordered", "0"), "no automatic star")
        self.assertEqual((result["params"]["next"]["res_model"], result["params"]["next"]["res_id"]),
                         ("stock.picking", ship.id), "opens the new delivery")
        self.assertEqual((ship.request_date, ship.request_first_date), (self.future, self.future))
        self.assertFalse(ship.request_late)
        self.assertEqual(ship.request_user_id, self.admin_sales)
        local = fields.Datetime.context_timestamp(ship.with_context(tz="Asia/Jakarta"), ship.scheduled_date)
        self.assertEqual((local.date(), local.hour), (self.future, 8))
        self.assertEqual(ship.move_ids.product_id, self.orion)
        self.assertEqual(self._move(self.orion, ship).product_uom_qty, 300)
        self.assertEqual(self._move(self.orion, ship).sale_line_id, orion_line)
        self.assertEqual((ship.sale_id, ship.origin, ship.partner_id), (self.so, self.delivery.origin, self.partner))
        self.assertEqual((self.delivery.delivery_state, self.delivery.priority), ("waiting", "0"))
        self.assertFalse(self.delivery.request_date)
        self.assertEqual(self._move(self.orion).product_uom_qty, 700)
        self.assertEqual(self._move(self.ottawa).product_uom_qty, 500)
        self.assertFalse(any(self.delivery.move_ids.mapped("request_qty")))
        self.assertIn("tahap 1", ship.message_ids[0].body)
        self.assertIn(self.delivery.name, ship.message_ids[0].body)
        self.assertIn(ship.name, self.delivery.message_ids[0].body)

    def test_order_all_when_empty(self):
        # P-02: Qty Kirim empty: the whole delivery is ordered, no new document.
        result, ship = self._order()
        self.assertEqual(ship, self.delivery)
        self.assertEqual(self.so.picking_ids, self.delivery)
        self.assertEqual(self.delivery.delivery_state, "ordered")
        self.assertEqual(self._move(self.orion).product_uom_qty, 1000)
        self.assertEqual(result["params"]["next"]["type"], "ir.actions.act_window_close")

    def test_order_all_lines_in_full(self):
        _result, ship = self._order({self.orion: 1000, self.ottawa: 500})
        self.assertEqual(ship, self.delivery)
        self.assertEqual(self.delivery.delivery_state, "ordered")

    def test_late_order_only_warns(self):
        # P-03: for today the H-1 15:00 limit has always passed: warning, the order still goes through.
        result, ship = self._order(date=self.today)
        self.assertEqual(result["params"]["type"], "warning")
        self.assertTrue(ship.request_late)
        self.assertEqual(ship.delivery_state, "ordered")
        self.assertIn("PERINGATAN", ship.message_ids[0].body)

    def test_change_date(self):
        # P-04: reason is required; the first date is kept.
        _result, ship = self._order({self.orion: 300})
        later = self.future + timedelta(days=3)
        with self.assertRaisesRegex(UserError, "Alasan"):
            self._wizard(ship, "change", date=later)
        self._wizard(ship, "change", date=later, reason="customer", note="gudang customer penuh")
        self.assertEqual((ship.request_date, ship.request_first_date), (later, self.future))
        self.assertEqual(ship.date_change_count, 1)
        self.assertEqual(ship.date_change_reason, "Customer minta mundur / maju: gudang customer penuh")
        local = fields.Datetime.context_timestamp(ship.with_context(tz="Asia/Jakarta"), ship.scheduled_date)
        self.assertEqual(local.date(), later)

    def test_past_date_refused(self):
        # P-05
        with self.assertRaisesRegex(UserError, "mulai hari ini"):
            self._order(date=self.today - timedelta(days=1))
        self.assertEqual(self.delivery.delivery_state, "waiting")
        self.assertEqual(self.so.picking_ids, self.delivery)

    def test_qty_over_demand_refused(self):
        with self.assertRaisesRegex(UserError, "antara 0 dan Demand"):
            self._order({self.orion: 1001})

    def test_only_group_can_order(self):
        # P-06: warehouse users cannot order, change the date, fill Qty Kirim or return a line.
        with self.assertRaises(AccessError):
            self.delivery.with_user(self.warehouse).action_open_order()
        with self.assertRaises(AccessError):
            self._move(self.orion).with_user(self.warehouse).request_qty = 10
        _result, ship = self._order({self.orion: 300})
        with self.assertRaises(AccessError):
            ship.with_user(self.warehouse).action_open_change_date()
        with self.assertRaises(AccessError):
            self._move(self.orion, ship).with_user(self.warehouse).action_return_line()

    def test_filters(self):
        # P-07
        Picking = self.env["stock.picking"]
        tomorrow = self.today + timedelta(days=1)
        _result, ship = self._order({self.orion: 300}, date=tomorrow)
        ordered = Picking.search([("delivery_state", "=", "ordered"), ("request_date", "=", tomorrow)])
        self.assertIn(ship, ordered)
        self.assertNotIn(self.delivery, ordered)
        self.assertIn(self.delivery, Picking.search([("delivery_state", "=", "waiting")]))

    def test_order_again_from_rest(self):
        # P-08: order again from the same delivery; ship both; one SO line per product.
        _result, ship = self._order({self.orion: 300})
        self._validate(ship, self.orion, 300)
        self.assertEqual(ship.state, "done")
        _result, second = self._order({self.orion: 200, self.ottawa: 500})
        self.assertNotIn(second, ship | self.delivery)
        self.assertEqual(self._move(self.orion).product_uom_qty, 500)
        self.assertFalse(self._move(self.ottawa))
        self._fill(second, self.ottawa, 500)
        self._validate(second, self.orion, 200)
        self.assertEqual(second.state, "done")
        self.assertEqual(self.so.order_line.mapped("qty_delivered"), [500, 500])
        self.assertEqual(len(self.so.order_line), 2)
        self.assertEqual(self.delivery.delivery_state, "waiting")

    def test_order_reserved_delivery(self):
        self.delivery.action_assign()
        _result, ship = self._order({self.orion: 300})
        ship.action_assign()
        self.assertEqual(self._move(self.orion, ship).quantity, 300)

    def test_order_keeps_forecast(self):
        before = (self.orion.outgoing_qty, self.ottawa.outgoing_qty)
        self._order({self.orion: 300})
        self.env.invalidate_all()
        self.assertEqual((self.orion.outgoing_qty, self.ottawa.outgoing_qty), before)

    def test_new_document_never_urgent(self):
        self.delivery.priority = "1"
        _result, ship = self._order({self.orion: 300})
        self.assertEqual(ship.priority, "0")
        self.assertEqual(self.delivery.priority, "1", "the original keeps its own priority")

    # Pulihkan All

    def test_restore_all(self):
        _result, ship = self._order({self.orion: 300, self.ottawa: 200})
        action = ship.with_user(self.admin_sales).action_restore_all()
        self.assertEqual(action["res_id"], self.delivery.id)
        self.assertEqual(ship.state, "cancel")
        self.assertFalse(ship.move_ids)
        self.assertEqual((ship.delivery_state, ship.request_date), ("cancel", False))
        self.assertEqual((self._move(self.orion).product_uom_qty, self._move(self.ottawa).product_uom_qty), (1000, 500))
        self.assertEqual(self.delivery.delivery_state, "waiting")
        self.assertEqual(self.so.order_line.mapped("qty_delivered"), [0, 0])

    def test_restore_all_whole_delivery(self):
        _result, ship = self._order()
        self.assertTrue(ship.with_user(self.admin_sales).action_restore_all())
        self.assertEqual((self.delivery.delivery_state, self.delivery.state != "cancel"), ("waiting", True))
        self.assertFalse(self.delivery.request_date)

    def test_restore_all_refused_when_picked(self):
        _result, ship = self._order({self.orion: 300})
        self._fill(ship, self.orion, 100)
        with self.assertRaisesRegex(UserError, "mulai disiapkan"):
            ship.with_user(self.admin_sales).action_restore_all()
        with self.assertRaises(AccessError):
            ship.with_user(self.warehouse).action_restore_all()

    # Kembalikan a line

    def test_return_line_to_waiting_delivery(self):
        _result, ship = self._order({self.orion: 300, self.ottawa: 200})
        self._move(self.ottawa, ship).with_user(self.admin_sales).action_return_line()
        self.assertEqual(self._move(self.ottawa).product_uom_qty, 500)
        self.assertFalse(self._move(self.ottawa, ship))
        self._move(self.orion, ship).with_user(self.admin_sales).action_return_line()
        self.assertEqual(self._move(self.orion).product_uom_qty, 1000)
        self.assertEqual(ship.state, "cancel")
        self.assertFalse(ship.move_ids)
        self.assertEqual((ship.delivery_state, ship.request_date, ship.priority), ("cancel", False, "0"))
        self.assertIn("dibatalkan", ship.message_ids[0].body)
        self.assertEqual(len(self.delivery.move_ids.filtered(lambda m: m.state != "cancel")), 2)

    def test_return_line_moves_whole_line(self):
        _result, ship = self._order({self.orion: 300, self.ottawa: 500})
        self.assertFalse(self._move(self.ottawa))
        self._move(self.ottawa, ship).with_user(self.admin_sales).action_return_line()
        self.assertEqual(self._move(self.ottawa).product_uom_qty, 500)
        self.assertEqual(ship.delivery_state, "ordered")

    def test_return_last_line_without_rest(self):
        self.so.order_line.filtered(lambda l: l.product_id == self.ottawa).product_uom_qty = 0
        self._order()
        self._move(self.orion).with_user(self.admin_sales).action_return_line()
        self.assertEqual((self.delivery.delivery_state, self.delivery.priority), ("waiting", "0"))
        self.assertFalse(self.delivery.request_date)

    def test_return_line_creates_rest(self):
        self._order()
        self._move(self.ottawa).with_user(self.admin_sales).action_return_line()
        rest = self.so.picking_ids - self.delivery
        self.assertEqual(rest.delivery_state, "waiting")
        self.assertEqual(self._move(self.ottawa, rest).product_uom_qty, 500)
        self.assertEqual(self.delivery.delivery_state, "ordered")

    def test_return_picked_line_refused(self):
        _result, ship = self._order({self.orion: 300})
        self._fill(ship, self.orion, 100)
        with self.assertRaisesRegex(UserError, "mulai disiapkan"):
            self._move(self.orion, ship).with_user(self.admin_sales).action_return_line()

    # SO changes and Pulihkan Kiriman

    def test_more_qty_goes_to_waiting_delivery(self):
        _result, ship = self._order({self.orion: 300})
        self.so.order_line.filtered(lambda l: l.product_id == self.orion).product_uom_qty = 1200
        self.assertEqual(self._move(self.orion, ship).product_uom_qty, 300)
        self.assertEqual(self._move(self.orion).product_uom_qty, 900)

    def test_restore_cancelled_delivery(self):
        _result, ship = self._order({self.orion: 300})
        ship.action_cancel()
        self.assertEqual(ship.state, "cancel")
        self.so.with_user(self.admin_sales).action_restore_delivery()
        self.assertEqual(self._move(self.orion).product_uom_qty, 1000)
        self.assertEqual(self.delivery.delivery_state, "waiting")
        with self.assertRaisesRegex(UserError, "Tidak ada yang perlu dipulihkan"):
            self.so.with_user(self.admin_sales).action_restore_delivery()

    def test_restore_creates_delivery(self):
        self.delivery.action_cancel()
        self.so.with_user(self.admin_sales).action_restore_delivery()
        new = self.so.picking_ids.filtered(lambda p: p.state != "cancel")
        self.assertEqual(new.delivery_state, "waiting")
        self.assertEqual(sorted(new.move_ids.mapped("product_uom_qty")), [500, 1000])
        with self.assertRaises(AccessError):
            self.so.with_user(self.warehouse).action_restore_delivery()

    def test_cancel_sets_status(self):
        _result, ship = self._order({self.orion: 300})
        ship.action_cancel()
        self.assertEqual(ship.delivery_state, "cancel")
        self.assertEqual(self.delivery.delivery_state, "waiting")
        self.so._action_cancel()
        self.assertEqual(self.delivery.delivery_state, "cancel")

    def test_so_qty_zero_sets_cancel(self):
        self.so.order_line.write({"product_uom_qty": 0})
        self.assertEqual((self.delivery.state, self.delivery.delivery_state), ("cancel", "cancel"))

    def test_delete_line_blocked(self):
        with self.assertRaisesRegex(UserError, "tidak bisa dihapus"):
            self.delivery.write({"move_ids_without_package": [Command.delete(self._move(self.orion).id)]})

    # Validate

    def test_backorder_refused_when_stock_is_there(self):
        _result, ship = self._order({self.orion: 400})
        action = self._validate(ship, self.orion, 300)
        with self.assertRaisesRegex(UserError, "Backorder hanya untuk stok yang kurang"):
            self._backorder(action)
        self.assertNotEqual(ship.state, "done")

    def test_backorder_allowed_when_stock_is_short(self):
        short = self.env["product.product"].create({"name": "Req Short", "detailed_type": "product"})
        self.env["stock.quant"]._update_available_quantity(short, self.stock, 700)
        so = self._sale_order([(short, 1000)])
        delivery = so.picking_ids
        self._order(picking=delivery)
        action = self._validate(delivery, short, 700)
        self._backorder(action)
        backorder = so.picking_ids - delivery
        self.assertEqual(delivery.state, "done")
        self.assertEqual(backorder.backorder_id, delivery)
        self.assertEqual(self._move(short, backorder).product_uom_qty, 300)
        self.assertTrue(backorder.short_stock)
        self.assertEqual((backorder.delivery_state, backorder.request_date), ("ordered", self.future))

    def test_no_backorder_blocked(self):
        action = self._validate(self.delivery, self.orion, 300)
        wizard = Form(self.env[action["res_model"]].with_context(action["context"])).save()
        self.assertTrue(wizard.has_sale_delivery)
        with self.assertRaisesRegex(UserError, "harus menjadi backorder"):
            wizard.process_cancel_backorder()

    # Add a line on a delivery from a sales order

    def test_add_line_on_so_delivery_blocked(self):
        product = self.env["product.product"].create({"name": "Req Extra", "detailed_type": "product"})
        with self.assertRaisesRegex(UserError, "baris SO, bukan di DO"):
            self.env["stock.move"].create({
                "name": product.name, "product_id": product.id, "product_uom_qty": 5,
                "product_uom": product.uom_id.id, "picking_id": self.delivery.id,
                "location_id": self.stock.id, "location_dest_id": self.customers.id})

    def test_detailed_operation_new_product_blocked(self):
        product = self.env["product.product"].create({"name": "Req Extra", "detailed_type": "product"})
        with self.assertRaisesRegex(UserError, "baris SO, bukan di DO"):
            self.env["stock.move.line"].create({
                "picking_id": self.delivery.id, "product_id": product.id, "quantity": 5,
                "product_uom_id": product.uom_id.id, "location_id": self.stock.id,
                "location_dest_id": self.customers.id})

    def test_manual_delivery_allowed(self):
        picking = self.env["stock.picking"].create({
            "picking_type_id": self.wh.out_type_id.id, "partner_id": self.partner.id,
            "location_id": self.stock.id, "location_dest_id": self.customers.id})
        self.env["stock.move"].create({
            "name": "manual", "product_id": self.orion.id, "product_uom_qty": 5, "product_uom": self.orion.uom_id.id,
            "picking_id": picking.id, "location_id": self.stock.id, "location_dest_id": self.customers.id})
        self.assertFalse(picking.is_sale_delivery)
        self.assertFalse(picking.delivery_state)
        picking.action_confirm()
        picking.action_assign()
        picking.move_ids.quantity = 5
        picking.move_ids.picked = True
        picking.button_validate()
        self.assertEqual(picking.state, "done")
