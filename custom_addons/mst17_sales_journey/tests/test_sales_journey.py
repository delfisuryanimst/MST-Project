from datetime import datetime, timedelta

from freezegun import freeze_time
from lxml import etree

from odoo import Command, fields
from odoo.tests import Form, TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestSalesJourney(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.Line = env["sale.order.line"]
        cls.wh = env.ref("stock.warehouse0")
        cls.partner = env["res.partner"].create({"name": "Journey Customer"})
        cls.vendor = env["res.partner"].create({"name": "Journey Vendor"})
        cls.yard = env.ref("uom.product_uom_yard")
        cls.stock_product = cls._product("Journey Stock")
        mto = env.ref("stock.route_warehouse0_mto")
        mto.active = True
        cls.mto_product = cls._product("Journey MTO", tracking="lot", routes=[
            env.ref("purchase_stock.route_warehouse0_buy").id, mto.id])
        cls.sales = env["res.users"].with_context(no_reset_password=True).create({
            "login": "journey_sales", "name": "Journey Sales",
            "groups_id": [Command.set([env.ref("base.group_user").id, env.ref("sales_team.group_sale_salesman").id])]})

    @classmethod
    def _product(cls, name, tracking="none", routes=()):
        return cls.env["product.product"].create({
            "name": name, "type": "product", "tracking": tracking, "uom_id": cls.yard.id, "uom_po_id": cls.yard.id,
            "route_ids": [Command.set(list(routes))], "invoice_policy": "delivery",
            "seller_ids": [Command.create({"partner_id": cls.vendor.id, "price": 1})]})

    def _order(self, product, qty, confirm=True, commitment=None, user=None):
        order = self.env["sale.order"].create({
            "partner_id": self.partner.id, "user_id": (user or self.env.user).id, "commitment_date": commitment,
            "order_line": [Command.create({"product_id": product.id, "product_uom_qty": qty})]})
        if confirm:
            order.action_confirm()
        return order

    def _journey(self, order):
        return order.order_line._journey_build(self.Line._journey_settings())

    def _deliver(self, order, qty):
        picking = order.picking_ids.filtered(lambda p: p.state not in ("done", "cancel"))
        picking.move_ids.quantity = qty
        picking.move_ids.picked = True
        picking.with_context(skip_short_stock_check=True)._action_done()  # a backorder is made for the rest

    # ------------------------------------------------------------ rules
    def test_conclusion(self):
        conclusion = self.Line._journey_conclusion
        self.assertEqual(conclusion(True, 100, 150, 0), ("ready", 0))
        self.assertEqual(conclusion(True, 100, 40, 60), ("waiting_qc", 0))
        self.assertEqual(conclusion(True, 100, 40, 20), ("short", 40))
        self.assertEqual(conclusion(False, 100, 0, 0), (False, 0))

    def test_quotation_and_cancel(self):
        quotation = self._order(self.stock_product, 10, confirm=False)
        data = self._journey(quotation)
        self.assertEqual((data["stage"], data["conclusion"]), ("quotation", False))
        self.assertEqual([s["status"] for s in data["steps"]][:2], ["current", "todo"])
        quotation._action_cancel()
        data = self._journey(quotation)
        self.assertEqual((data["stage"], data["steps"][-1]["title"]), ("cancel", "Dibatalkan"))

    def test_from_stock_ready_short_partial_done(self):
        """Sold from stock: reserved = on rack; then partly delivered, delivered, invoiced."""
        self.env["stock.quant"]._update_available_quantity(self.stock_product, self.wh.lot_stock_id, 500)
        ready = self._order(self.stock_product, 300)
        data = self._journey(ready)
        self.assertEqual((data["stage"], data["conclusion"], data["rack"]), ("ready", "ready", 300))
        self.assertTrue(data["from_stock"])
        self.assertEqual(next(s for s in data["steps"] if s["key"] == "arrival")["title"], "Siap di rak")

        short = self._order(self.stock_product, 400)  # only 200 left to reserve
        data = self._journey(short)
        self.assertEqual((data["conclusion"], data["short_qty"]), ("short", 200))

        self._deliver(ready, 100)
        self.assertEqual(self._journey(ready)["stage"], "partial")
        self._deliver(ready, 200)
        self.assertEqual(self._journey(ready)["stage"], "to_invoice")
        ready._create_invoices().action_post()
        data = self._journey(ready)
        self.assertEqual((data["stage"], data["invoice"]["state"], data["invoice"]["count"]), ("done", "full", 1))
        self.assertEqual((data["steps"][-1]["key"], data["steps"][-1]["status"]), ("closed", "done"))

    def test_from_stock_not_reserved(self):
        """Free stock on the rack counts before the delivery is reserved, after earlier deliveries."""
        location = self.wh.lot_stock_id
        self.env["stock.quant"]._update_available_quantity(self.stock_product, location, 100)
        first, second = self._order(self.stock_product, 70), self._order(self.stock_product, 50)
        (first | second).picking_ids.do_unreserve()
        second.picking_ids.move_ids.date = first.picking_ids.move_ids.date + timedelta(days=1)

        data = self._journey(first)
        self.assertEqual((data["stage"], data["conclusion"], data["rack"], data["unreserved"]), ("ready", "ready", 70, 70))
        self.assertIn("70 yd masih stok bebas di rak", first.journey_html)
        data = self._journey(second)  # 100 - 70 for the first order
        self.assertEqual((data["conclusion"], data["rack"], data["short_qty"]), ("short", 30, 20))

        second.picking_ids.action_assign()  # reserved by hand: now it really has its 50
        self.assertEqual((self._journey(second)["rack"], self._journey(second)["unreserved"]), (50, 0))
        data = self._journey(first)
        self.assertEqual((data["rack"], data["short_qty"]), (50, 20))

    def test_from_stock_other_unit(self):
        """The order is in metres, the stock in yards: everything is shown in metres."""
        self.env["stock.quant"]._update_available_quantity(self.stock_product, self.wh.lot_stock_id, 109.36)
        order = self._order(self.stock_product, 1, confirm=False)
        order.order_line.write({"product_uom": self.env.ref("uom.product_uom_meter").id, "product_uom_qty": 100})
        order.action_confirm()
        order.picking_ids.do_unreserve()
        data = self._journey(order)
        self.assertAlmostEqual(data["rack"], 100, delta=0.02)

    def test_from_stock_without_stock(self):
        """No stock and nothing ordered: the line is not at a vendor."""
        self.assertEqual(self._journey(self._order(self.stock_product, 10))["stage"], "waiting_stock")

    def test_qc_and_sample_stock_is_not_on_rack(self):
        for name in ("QC0500", "SAM0500"):
            location = self.env["stock.location"].create({"name": name, "location_id": self.wh.lot_stock_id.id})
            self.env["stock.quant"]._update_available_quantity(self.stock_product, location, 100)
        order = self._order(self.stock_product, 10)
        order.picking_ids.do_unreserve()
        data = self._journey(order)
        self.assertEqual((data["rack"], data["conclusion"]), (0, "short"))

    def test_dispatch(self):
        """Shows what was dispatched and for when; the Delivery Date still decides if the line is late."""
        if "x_perintah_kirim_wiz" not in self.env:
            self.skipTest("mst17_dispatch is not installed")
        self.env["stock.quant"]._update_available_quantity(self.stock_product, self.wh.lot_stock_id, 1000)
        today = fields.Date.context_today(self.Line)
        order = self._order(self.stock_product, 1000, commitment=fields.Datetime.now() - timedelta(days=3))
        line = order.order_line

        def dispatch(picking, days, qty=0):
            picking.move_ids.x_qty_kirim = qty
            self.env["x_perintah_kirim_wiz"].create({
                "x_picking_id": picking.id, "x_tanggal": today + timedelta(days=days)}).action_x_process()

        def stored():
            line._journey_refresh()
            return line.journey_dispatch_state, line.journey_dispatch_qty, line.journey_dispatch_date
        self.assertEqual(stored(), ("none", 0, False))
        self.assertIn("belum di-dispatch", order.journey_html)

        first = order.picking_ids
        dispatch(first, 5, 800)
        self.assertEqual(stored(), ("partial", 800, today + timedelta(days=5)))
        self.assertTrue(line.journey_overdue)
        order.invalidate_recordset(["journey_html"])
        self.assertIn("Sisa 200 yd belum di-dispatch", order.journey_html)
        found = self.Line.search([("id", "=", line.id), ("journey_conclusion", "=", "ready"),
                                  ("journey_dispatch_state", "in", ("none", "partial"))])
        self.assertEqual(found, line)

        dispatch(first, 2)
        self.assertEqual(stored(), ("full", 1000, today + timedelta(days=2)))
        data = self._journey(order)["dispatch"]
        self.assertEqual([d["qty"] for d in data["dates"]], [200, 800])
        self.assertTrue(line.journey_data)  # JSON for other readers

        for picking in order.picking_ids:
            picking.move_ids.write({"quantity": picking.move_ids.product_uom_qty, "picked": True})
            picking._action_done()
        self.assertEqual(stored(), (False, 0, False))

    def test_overdue(self):
        """Late from the day after the Delivery Date, in local time (WIB), also for a user without time zone."""
        self.env.user.tz = False
        order = self._order(self.stock_product, 50, commitment=datetime(2026, 12, 29, 17, 0))  # 30 Dec 00:00 WIB
        for now, late in (("2026-12-29 18:00", False), ("2026-12-30 16:59", False), ("2026-12-30 17:01", True)):
            with freeze_time(now):
                self.assertEqual(self._journey(order)["overdue"], late, now)

    def test_make_to_order_production_and_qc(self):
        """Bought for the order: production until received, then the received lots in QC with their age."""
        order = self._order(self.mto_product, 300)
        purchase_line = order.order_line._journey_purchase_lines()
        self.assertEqual(len(purchase_line), 1)
        purchase_line.order_id.button_confirm()
        data = self._journey(order)
        self.assertEqual((data["stage"], data["conclusion"], data["short_qty"]), ("production", "short", 300))
        self.assertTrue(data["steps"][2]["info"].startswith("Rencana datang"))

        receipt = purchase_line.order_id.picking_ids
        receipt.move_ids.move_line_ids.write({"lot_name": "J-ROLL-1", "quantity": 300})
        receipt.move_ids.picked = True
        receipt._action_done()
        self.env.flush_all()
        self.env.cr.execute("UPDATE stock_move_line SET date = %s WHERE move_id IN %s",
                            (fields.Datetime.now() - timedelta(days=20), tuple(receipt.move_ids.ids)))
        self.env.invalidate_all()
        # The received lots are where the receipt put them; call that location the QC location here.
        self.env["ir.config_parameter"].set_param(
            "mst17_sales_journey.qc_location_name", receipt.move_ids.location_dest_id.name)
        data = self._journey(order)
        self.assertEqual((data["stage"], data["conclusion"], data["qc_total"]), ("qc", "waiting_qc", 300))
        self.assertEqual((data["qc_age"], data["qc_batches"][0]["warning"]), (20, True))

    def test_shared_production(self):
        order = self._order(self.mto_product, 100)
        other = self._order(self.mto_product, 50)
        purchase_line = order.order_line._journey_purchase_lines()
        purchase_line.move_dest_ids |= other.order_line.move_ids
        data = self._journey(order)
        self.assertEqual(data["shared_orders"], [other.name])
        self.assertEqual(data["conclusion"], False)

    # ------------------------------------------------------- subcontracting
    def _subcon(self, orders, product, stage="Dyeing", qty=100):
        if "subcontracting.line" not in self.env:
            self.skipTest("subcontracting is not installed")
        state = self.env["subcontracting.state"].create({"name": stage}) if stage else False
        subcon = self.env["subcontracting"].create({
            "vendor_id": self.vendor.id, "sale_ids": [Command.set(orders.ids)],
            "subcon_line_ids": [Command.create({
                "product_id": product.id, "quantity": qty, "expected_arrival_date": "2030-11-18",
                "vendor_state": state and state.id})]})
        subcon.state = "process"
        return subcon

    def _step(self, data, key="process"):
        return next(s for s in data["steps"] if s["key"] == key)

    def test_subcon_stage(self):
        """Stage and planned date at the vendor, without vendor name or document number."""
        order = self._order(self.stock_product, 100, user=self.sales)
        subcon = self._subcon(order, self.stock_product)
        data = self._journey(order)
        self.assertEqual(self._step(data)["info"], "Dyeing · Rencana datang 18 Nov")
        self.assertEqual((self._step(data)["status"], data["stage"]), ("current", "production"))
        self.assertFalse(data["from_stock"])
        html = order.with_user(self.sales).journey_html
        self.assertIn("Dyeing", html)
        self.assertNotIn(self.vendor.name, html)
        self.assertNotIn(subcon.name, html)

        subcon.subcon_line_ids.vendor_state = False
        self.assertIn("Belum ada status", self._step(self._journey(order))["info"])
        for stage in ("clsoe", "Selesai"):
            subcon.subcon_line_ids.vendor_state = self.env["subcontracting.state"].create({"name": stage})
            self.assertEqual(self._step(self._journey(order))["info"], "Selesai")
        subcon.state = "cancel"
        self.assertTrue(self._journey(order)["from_stock"])

    def test_subcon_other_product(self):
        order = self._order(self.stock_product, 100)
        self._subcon(order, self.mto_product)
        self.assertEqual(self._step(self._journey(order))["info"], "Tidak perlu")

    def test_subcon_shared(self):
        order, other = self._order(self.stock_product, 100), self._order(self.stock_product, 50)
        self._subcon(order | other, self.stock_product)
        data = self._journey(order)
        self.assertEqual((data["shared_orders"], data["conclusion"]), ([other.name], False))

    def test_subcon_received(self):
        """Part received: the rolls are followed, and the vendor status still keeps production open."""
        product = self._product("Journey Subcon", tracking="lot")
        fee = self._product("Journey Fee")
        order = self._order(product, 100)
        subcon = self._subcon(order, product)
        purchase = self.env["purchase.order"].create({"partner_id": self.vendor.id, "order_line": [
            Command.create({"product_id": p.id, "product_qty": 60, "price_unit": 1,
                            "subcontracting_line_id": subcon.subcon_line_ids.id}) for p in (product, fee)]})
        purchase.button_confirm()
        move = purchase.picking_ids.move_ids.filtered(lambda m: m.product_id == product)
        move.move_line_ids.write({"lot_name": "J-SUB-1", "quantity": 60})
        purchase.picking_ids.move_ids.picked = True
        purchase.picking_ids._action_done()
        data = self._journey(order)
        self.assertEqual((data["rack"], data["conclusion"], data["short_qty"]), (60, "short", 40))
        self.assertTrue(self._step(data)["info"].startswith("Dyeing"))
        self.assertEqual(self._step(data, "arrival")["info"], "60 / 100")

    # ------------------------------------------------------- stored status
    def test_refresh_and_cron_domain(self):
        self.env["stock.quant"]._update_available_quantity(self.stock_product, self.wh.lot_stock_id, 100)
        order = self._order(self.stock_product, 100)
        line = order.order_line
        self.assertIn(line, self.Line.search(self.Line._journey_cron_domain()))
        line._journey_refresh()
        self.assertEqual((line.journey_stage, line.journey_conclusion), ("ready", "ready"))
        self.assertFalse(line._journey_has_changed({"journey_short_qty": 0.1 + 0.2 - 0.3}))
        self._deliver(order, 100)
        order._create_invoices().action_post()
        line._journey_refresh()
        self.assertEqual(line.journey_stage, "done")
        self.assertNotIn(line, self.Line.search(self.Line._journey_cron_domain()))

    def test_done_line_reopens_after_return(self):
        """The cron picks a finished line up again when the customer returned goods."""
        self.env["stock.quant"]._update_available_quantity(self.stock_product, self.wh.lot_stock_id, 100)
        order = self._order(self.stock_product, 100)
        line = order.order_line
        self._deliver(order, 100)
        order._create_invoices().action_post()
        line._journey_refresh()
        self.assertEqual(line.journey_stage, "done")

        picking = order.picking_ids
        wizard = Form(self.env["stock.return.picking"].with_context(
            active_id=picking.id, active_ids=picking.ids, active_model="stock.picking")).save()
        wizard.product_return_moves.write({"quantity": 40, "to_refund": True})
        returned = self.env["stock.picking"].browse(wizard.create_returns()["res_id"])
        returned.move_ids.write({"quantity": 40, "picked": True})
        returned._action_done()
        self.assertIn(line, self.Line.search(self.Line._journey_cron_domain()))
        line._journey_refresh()
        self.assertEqual((line.journey_stage, line.journey_qty_remaining), ("partial", 40))

    def test_row_click_opens_journey_tab(self):
        order = self._order(self.stock_product, 10)
        action = order.order_line.action_open_journey_order()
        self.assertEqual((action["res_model"], action["res_id"]), ("sale.order", order.id))
        arch = etree.fromstring(self.env["sale.order"].get_view(action["views"][0][0], "form")["arch"])
        self.assertEqual(arch.xpath("//page[@name='journey']/@autofocus"), ["autofocus"])
        # The normal sales order form keeps opening on the order lines.
        arch = etree.fromstring(self.env["sale.order"].get_view(self.env.ref("sale.view_order_form").id, "form")["arch"])
        self.assertFalse(arch.xpath("//page[@name='journey']/@autofocus"))
        self.assertNotEqual(self.env["sale.order"].get_view(view_type="form")["id"], action["views"][0][0])
        tree = etree.fromstring(self.Line.get_view(
            self.env.ref("mst17_sales_journey.sale_order_line_journey_tree").id, "tree")["arch"])
        self.assertEqual((tree.get("action"), tree.get("type")), ("action_open_journey_order", "object"))

    def test_tab_for_sales_user(self):
        """The Journey tab is built for a sales user without purchase or stock rights."""
        order = self._order(self.mto_product, 3000, user=self.sales)
        html = order.with_user(self.sales).journey_html
        self.assertIn("Journey MTO", html)
        self.assertIn("Barang belum lengkap, kurang 3.000", html)

    def test_booking_expiring(self):
        """R-06: filter "Booking hampir habis" = an active booking ending within the warning days."""
        if "reservation_ids" not in self.env["sale.order"]._fields:
            self.skipTest("mst17_sales_booking is not installed")
        self.env["stock.quant"]._update_available_quantity(self.stock_product, self.wh.lot_stock_id, 100)
        soon = self._order(self.stock_product, 10, confirm=False)
        later = self._order(self.stock_product, 10, confirm=False)
        Reservation = self.env["stock.reservation"]
        today = fields.Date.context_today(self.Line)
        Reservation.create({"sale_order_line_id": soon.order_line.id, "product_id": self.stock_product.id,
                            "product_uom_qty": 10,
                            "date_validity": today + timedelta(days=2)})
        Reservation.create({"sale_order_line_id": later.order_line.id, "product_id": self.stock_product.id,
                            "product_uom_qty": 10,
                            "date_validity": today + timedelta(days=20)})
        found = self.Line.search([("journey_booking_expiring", "=", True)])
        self.assertIn(soon.order_line, found)
        self.assertNotIn(later.order_line, found)
        self.assertTrue(soon.order_line.journey_booking_expiring)
