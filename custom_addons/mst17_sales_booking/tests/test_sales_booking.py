from datetime import timedelta

from lxml import etree

from odoo import Command, fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestSalesBooking(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.wh = env.ref("stock.warehouse0")
        cls.partner = env["res.partner"].create({"name": "Booking Customer"})
        cls.other = env["res.partner"].create({"name": "Other Customer"})
        cls.product = env["product.product"].create({"name": "Booking Fabric", "type": "product"})
        env["stock.quant"]._update_available_quantity(cls.product, cls.wh.lot_stock_id, 100)
        cls.sales = env["res.users"].with_context(no_reset_password=True).create({
            "login": "booking_sales", "name": "Booking Sales",
            "groups_id": [Command.set([env.ref("base.group_user").id,
                                       env.ref("sales_team.group_sale_salesman").id])]})

    def _order(self, qty, partner=None, booking=None):
        return self.env["sale.order"].create({
            "partner_id": (partner or self.partner).id,
            "booking_id": booking and booking.id,
            "order_line": [Command.create({"product_id": self.product.id, "product_uom_qty": qty})],
        })

    def _free(self):
        return self.product.with_context(location=self.wh.lot_stock_id.id).free_qty

    # ------------------------------------------------------------ Booking Stock (stock reservation)
    def test_book_stock_holds_stock_without_approval(self):
        order = self._order(30)
        order.user_id = self.sales
        order.with_user(self.sales).action_book_stock()
        reservation = order.reservation_ids
        self.assertTrue(reservation.name.startswith("BOOK/"))
        self.assertEqual(reservation.booking_status, "booked")
        self.assertEqual(reservation.move_id.state, "assigned")
        self.assertEqual((order.booking_count, order.can_book_stock), (1, False))
        self.assertEqual(self._free(), 70)
        # Another customer cannot take the booked stock.
        other = self._order(80, partner=self.other)
        other.action_confirm()
        self.assertEqual(other.picking_ids.move_ids.quantity, 70)

    def test_not_enough_stock_waits_like_live(self):
        order = self._order(150)
        warning = order.action_book_stock()
        reservation = order.reservation_ids
        self.assertEqual(warning["params"]["type"], "warning")
        self.assertEqual((reservation.booking_status, reservation.held_qty), ("booked", 100))
        self.assertEqual(self._free(), 0)
        # Incoming goods go to the waiting booking first.
        self.env["stock.quant"]._update_available_quantity(self.product, self.wh.lot_stock_id, 80)
        reservation.move_id._action_assign()
        self.assertEqual(reservation.held_qty, 150)
        self.assertFalse(self._order(10).action_book_stock())  # fully held: no warning

    def test_partial_release_then_full(self):
        order = self._order(30)
        order.action_book_stock()
        reservation = order.reservation_ids
        wizard = self.env["mst.stock.reservation.release"].create({"reservation_id": reservation.id, "qty": 10})
        wizard.action_release()
        self.assertEqual((reservation.booking_status, reservation.remaining_qty), ("booked", 20))
        self.assertEqual(reservation.move_id.quantity, 20)
        self.assertEqual(self._free(), 80)
        with self.assertRaises(UserError):
            reservation._release(25)
        reservation._release(20)
        self.assertEqual((reservation.booking_status, reservation.released_qty), ("released", 30))
        self.assertEqual(self._free(), 100)
        # The released reservation stays as history and the quotation can book again.
        self.assertEqual((order.booking_count, order.can_book_stock), (1, True))
        order.action_book_stock()
        self.assertEqual(order.booking_count, 2)
        self.assertEqual(self._free(), 70)

    def test_confirm_uses_reservation(self):
        order = self._order(30)
        order.action_book_stock()
        order.order_line.product_uom_qty = 20
        order.action_confirm()
        reservation = order.reservation_ids
        self.assertEqual(reservation.booking_status, "done")
        self.assertEqual((reservation.used_qty, reservation.released_qty), (20, 10))
        self.assertEqual(reservation.move_id.state, "cancel")
        self.assertEqual(order.picking_ids.move_ids.quantity, 20)
        self.assertEqual(self._free(), 80)

    def test_cancel_order_and_expiry_release(self):
        order = self._order(30)
        order.action_book_stock()
        order._action_cancel()
        self.assertEqual(order.reservation_ids.booking_status, "released")
        self.assertEqual(self._free(), 100)

        expired = self._order(20)
        expired.action_book_stock()
        expired.reservation_ids.date_validity = fields.Date.today() - timedelta(days=1)
        self.env["stock.reservation"]._cron_release_expired()
        self.assertEqual(expired.reservation_ids.booking_status, "released")
        self.assertEqual(self._free(), 100)

    def _user(self, login, *groups):
        return self.env["res.users"].with_context(no_reset_password=True).create({
            "login": login, "name": login,
            "groups_id": [Command.set([self.env.ref(g).id for g in ("base.group_user",) + groups])]})

    def _release_as(self, user, reservation, qty):
        self.env["mst.stock.reservation.release"].with_user(user).create(
            {"reservation_id": reservation.id, "qty": qty}).action_release()

    def test_sales_release_only_own_reservation(self):
        order = self._order(30)
        order.user_id = self.sales
        order.with_user(self.sales).action_book_stock()
        reservation = order.reservation_ids
        self._release_as(self.sales, reservation, 5)
        self.assertEqual(reservation.remaining_qty, 25)
        for group in ("sales_team.group_sale_salesman", "sales_team.group_sale_salesman_all_leads",
                      "sales_team.group_sale_manager"):
            other = self._user("other_" + group, group)
            found = self.env["stock.reservation"].with_user(other).search([("id", "=", reservation.id)])
            self.assertEqual(found.product_uom_qty, 30)  # everyone reads
            with self.assertRaises(AccessError):
                self._release_as(other, reservation, 5)
            with self.assertRaises(AccessError):
                found.date_validity = fields.Date.today()
        for user in (self.sales, other):
            with self.assertRaises(AccessError):
                reservation.with_user(user).copy()
            with self.assertRaises(AccessError):
                reservation.with_user(user).unlink()
        self._release_as(self._user("booking_stock", "stock.group_stock_user"), reservation, 25)
        self.assertEqual(reservation.booking_status, "released")

    def test_colleague_books_confirms_and_cancels(self):
        """The order right decides on the order buttons, not the salesperson of the reservation."""
        colleague = self._user("colleague", "sales_team.group_sale_salesman_all_leads")
        for action, status in (("action_confirm", "done"), ("_action_cancel", "released")):
            order = self._order(10)
            order.user_id = self.sales
            order.with_user(colleague).action_book_stock()
            getattr(order.with_user(colleague), action)()
            self.assertEqual(order.reservation_ids.booking_status, status)
        order = self._order(10)
        order.user_id = colleague
        with self.assertRaises(AccessError):
            order.with_user(self.sales).action_book_stock()

    def test_validity_date_read_only_for_sales(self):
        view = self.env.ref("mst17_sales_booking.stock_reservation_form")
        stock = self._user("validity_stock", "stock.group_stock_user")
        for user, readonly in ((self.sales, "1"), (stock, "booking_status != 'booked'")):
            arch = etree.fromstring(self.env["stock.reservation"].with_user(user).get_view(view.id, "form")["arch"])
            nodes = arch.xpath("//field[@name='date_validity']")
            self.assertEqual([n.get("readonly") for n in nodes], [readonly])
        menu = self.env.ref("mst17_sales_booking.menu_stock_reservation_sales")
        self.assertIn(menu.id, self.env["ir.ui.menu"].with_user(self.sales)._visible_menu_ids())

    def _booked(self):
        self.product.invalidate_recordset(["reservation_count"])
        return self.product.reservation_count

    def test_stock_report_booked_column(self):
        """The Booked column counts the open bookings' qty, also what waits for goods, and drops when freed."""
        self.assertEqual(self._booked(), 0)
        order = self._order(30)
        order.action_book_stock()
        self.assertEqual(self._booked(), 30)
        order.reservation_ids._release(10)
        self.assertEqual(self._booked(), 20)
        short = self._order(150)
        short.action_book_stock()  # only 80 free: 80 held, the whole 150 still counts as booked
        self.assertEqual(self._booked(), 170)
        short.action_confirm()  # Done: the hold is cancelled, the delivery takes over
        self.assertEqual(self._booked(), 20)
        order._action_cancel()
        self.assertEqual(self._booked(), 0)

    def test_stock_report_booked_includes_booking_form(self):
        booking = self._booking(25)
        booking.action_confirm()
        self.assertEqual(self._booked(), 25)
        booking.action_release()
        self.assertEqual(self._booked(), 0)

    # ------------------------------------------------------------ Booking Form
    def _booking(self, qty, user=None):
        return self.env["mst.sale.booking"].with_user(user or self.env.user).create({
            "partner_id": self.partner.id,
            "warehouse_id": self.wh.id,
            "line_ids": [Command.create({"product_id": self.product.id, "product_uom_qty": qty})],
        })

    def test_booking_form_number(self):
        self.assertTrue(self._booking(1).name.startswith("RM/"))

    def test_booking_form_approval(self):
        booking = self._booking(10, user=self.sales)
        booking.action_confirm()
        self.assertEqual(booking.state, "to_approve")
        self.assertEqual(self._free(), 100)
        with self.assertRaises(UserError):
            booking.action_approve()
        booking.with_env(self.env).action_approve()
        self.assertEqual(booking.state, "booked")
        self.assertTrue(booking.booking_approval_date)
        self.assertEqual(self._free(), 90)

    def test_booking_form_used_by_orders(self):
        booking = self._booking(60)
        booking.action_confirm()
        first = self._order(50, booking=booking)
        first.action_confirm()
        line = booking.line_ids
        self.assertEqual((line.used_qty, line.remaining_qty), (50, 10))
        self.assertEqual(line.move_id.quantity, 10)
        self.assertEqual(first.picking_ids.move_ids.quantity, 50)
        self.assertEqual(booking.state, "booked")
        second = self._order(10, booking=booking)
        second.action_confirm()
        self.assertEqual(booking.state, "closed")
        self.assertEqual(booking.sale_count, 2)

    def test_booking_form_release_closes_and_clears_quotation(self):
        booking = self._booking(60)
        booking.action_confirm()
        quotation = self._order(10, booking=booking)
        booking.action_release()
        self.assertEqual((booking.state, booking.line_ids.released_qty), ("closed", 60))
        self.assertFalse(quotation.booking_id)
        self.assertEqual(self._free(), 100)

    def test_booking_form_expiry(self):
        booking = self._booking(20)
        booking.action_confirm()
        booking.expiry_date = fields.Date.today() - timedelta(days=1)
        self.env["mst.sale.booking"]._cron_release_expired()
        self.assertEqual(booking.state, "closed")
        self.assertEqual(self._free(), 100)

    def test_journey_greige_booking_adds_units(self):
        """Booking Form lines of one product in two units of the same kind are added in the first unit."""
        yd = self.env["uom.uom"].search([("name", "=", "yd")], limit=1)
        m = self.env["uom.uom"].search([("name", "=", "m")], limit=1)
        if not (yd and m) or not hasattr(self.env["sale.order.line"], "_journey_booking_step"):
            self.skipTest("needs the units m and yd and mst17_sales_journey")
        product = self.env["product.product"].create({
            "name": "Greige Fabric", "type": "product", "uom_id": yd.id, "uom_po_id": yd.id})
        self.env["stock.quant"]._update_available_quantity(product, self.wh.lot_stock_id, 300.0)
        booking = self.env["mst.sale.booking"].create({
            "partner_id": self.partner.id, "warehouse_id": self.wh.id,
            "line_ids": [Command.create({"product_id": product.id, "product_uom_qty": 10, "product_uom": m.id}),
                         Command.create({"product_id": product.id, "product_uom_qty": 10, "product_uom": yd.id})]})
        booking.action_confirm()
        order = self.env["sale.order"].create({
            "partner_id": self.partner.id, "booking_id": booking.id,
            "order_line": [Command.create({"product_id": product.id, "product_uom_qty": 5, "product_uom": yd.id})]})
        info = order.order_line._journey_booking_step()["info"]
        self.assertRegex(info, r"19,1[45] m")  # 10 m + 10 yd (9,14 m), rounded to 0,01 by the conversion

    def test_held_qty_ignores_one_rounding_unit(self):
        """A conversion can reserve 99,99 m for a booking of 100 m: that counts as fully held."""
        yd = self.env["uom.uom"].search([("name", "=", "yd")], limit=1)
        m = self.env["uom.uom"].search([("name", "=", "m")], limit=1)
        if not (yd and m):
            self.skipTest("needs the units m and yd")
        product = self.env["product.product"].create({
            "name": "Held Fabric", "type": "product", "uom_id": yd.id, "uom_po_id": yd.id})
        self.env["stock.quant"]._update_available_quantity(product, self.wh.lot_stock_id, 300.0)
        order = self.env["sale.order"].create({
            "partner_id": self.partner.id,
            "order_line": [Command.create({"product_id": product.id, "product_uom_qty": 100.0,
                                           "product_uom": m.id})]})
        self.assertFalse(order.action_book_stock())
        reservation = order.reservation_ids
        self.assertEqual(reservation.held_qty, reservation.remaining_qty)

    # ------------------------------------------------------------ Sales Journey
    def test_journey_shows_booking(self):
        Line = self.env["sale.order.line"]
        if not hasattr(Line, "_journey_booking_step"):
            self.skipTest("mst17_sales_journey is not installed")
        order = self._order(30)
        self.assertIsNone(order.order_line._journey_booking_step())
        order.action_book_stock()
        step = order.order_line._journey_booking_step()
        self.assertEqual((step["key"], step["title"]), ("booking_fg", "Booking barang jadi"))
        self.assertIn(order.reservation_ids.name, step["info"])
        keys = [s["key"] for s in order.order_line._journey_steps(
            self.env["purchase.order.line"], 30, 0, 0, order.order_line._journey_invoice())]
        self.assertEqual(keys[:3], ["quotation", "booking_fg", "confirm"])

        greige = self._booking(5)
        greige.action_confirm()
        with_form = self._order(5, booking=greige)
        step = with_form.order_line._journey_booking_step()
        self.assertEqual((step["key"], step["title"]), ("booking_rm", "Booking greige"))
