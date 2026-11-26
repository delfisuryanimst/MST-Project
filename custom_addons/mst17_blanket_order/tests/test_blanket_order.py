from lxml import etree

from odoo import fields
from odoo.tests import tagged
from odoo.tests.common import TransactionCase


@tagged("post_install", "-at_install")
class TestBlanketOrder(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.salesman = cls.env["res.users"].create({
            "name": "BO Sales", "login": "bo.sales.test",
            "groups_id": [(6, 0, [cls.env.ref("sales_team.group_sale_salesman").id])],
        })
        cls.customer = cls.env["res.partner"].create({"name": "BO Customer", "customer_rank": 1})
        cls.product = cls.env["product.product"].create({"name": "BO Yarn", "type": "product"})
        cls.pricelist = cls.env["product.pricelist"].create({"name": "BO Pricelist"})
        cls.wh = cls.env.ref("stock.warehouse0")

    def test_form_customer_domain_and_no_tags(self):
        arch = etree.fromstring(self.env["sale.blanket.order"].get_views([(False, "form")])["views"]["form"]["arch"])
        partner = arch.xpath("//group[@name='group_left']/field[@name='partner_id']")[0]
        self.assertIn("customer_rank", partner.get("domain"))
        self.assertTrue(all(f.get("invisible") in ("1", "True") for f in arch.xpath("//field[@name='tag_ids']")))

    def test_menu_open_to_sales_user(self):
        menu = self.env.ref("sale_blanket_order.menu_blanket_order_config")
        self.assertIn(self.env.ref("sales_team.group_sale_salesman"), menu.groups_id)
        self.assertIn(menu.id, self.env["ir.ui.menu"].with_user(self.salesman)._visible_menu_ids())

    def test_sales_user_flow(self):
        bo = self.env["sale.blanket.order"].with_user(self.salesman).create({
            "partner_id": self.customer.id,
            "pricelist_id": self.pricelist.id,
            "validity_date": fields.Date.add(fields.Date.today(), days=30),
            "line_ids": [(0, 0, {"product_id": self.product.id, "original_uom_qty": 12, "price_unit": 10,
                                     "product_uom": self.product.uom_id.id})],
        })
        bo.action_confirm()
        self.assertEqual(bo.state, "open")
        wizard = self.env["sale.blanket.order.wizard"].with_user(self.salesman).with_context(
            active_model="sale.blanket.order", active_id=bo.id).create({})
        wizard.line_ids.qty = 5
        so = self.env["sale.order"].search(wizard.create_sale_order()["domain"])
        self.assertEqual(so.blanket_order_id, bo)
        self.assertEqual(bo.line_ids.remaining_uom_qty, 7)
        self.assertEqual(bo.state, "open")

    # ------------------------------------------------------------ Book Stock on the blanket order
    def _stock(self, qty):
        self.env["stock.quant"]._update_available_quantity(self.product, self.wh.lot_stock_id, qty)

    def _free(self):
        return self.product.with_context(location=self.wh.lot_stock_id.id).free_qty

    def _blanket(self, qty=3000, book=True):
        bo = self.env["sale.blanket.order"].create({
            "partner_id": self.customer.id,
            "pricelist_id": self.pricelist.id,
            "validity_date": fields.Date.add(fields.Date.today(), days=30),
            "line_ids": [(0, 0, {"product_id": self.product.id, "original_uom_qty": qty, "price_unit": 10,
                                 "product_uom": self.product.uom_id.id})],
        })
        bo.action_confirm()
        if book:
            bo.action_book_stock()
        return bo

    def _so(self, bo, qty):
        wizard = self.env["sale.blanket.order.wizard"].with_context(
            active_model="sale.blanket.order", active_id=bo.id).create({})
        wizard.line_ids.qty = qty
        return self.env["sale.order"].search(wizard.create_sale_order()["domain"])

    def test_split_into_orders_without_double_booking(self):
        self._stock(3500)
        bo = self._blanket()
        parent = bo.reservation_ids
        self.assertTrue(parent.name.startswith("BOOK/"))
        self.assertEqual((parent.held_qty, parent.date_validity, parent.partner_id), (3000, bo.validity_date, self.customer))
        self.assertFalse(bo.can_book_stock)
        self.assertEqual(self._free(), 500)

        so = self._so(bo, 1000)
        child = so.reservation_ids
        self.assertEqual((child.parent_id, child.held_qty), (parent, 1000))
        self.assertEqual((parent.description, child.description), (bo.name, so.name))
        self.assertEqual((parent.remaining_qty, parent.held_qty, parent.allocated_qty), (2000, 2000, 1000))
        # Booked Qty of the blanket booking goes down: the list total stays 3000, not 4000.
        self.assertEqual((parent.product_uom_qty, parent.initial_qty), (2000, 3000))
        self.assertEqual(sum(bo.reservation_ids.mapped("product_uom_qty")), 3000)
        self.assertEqual(self._free(), 500)
        self.assertFalse(so.can_book_stock)

        so.order_line.product_uom_qty = 800
        self.assertEqual((child.held_qty, parent.held_qty), (800, 2200))
        self.assertEqual(self._free(), 500)

        so.action_confirm()
        self.assertEqual((child.booking_status, child.used_qty), ("done", 800))
        self.assertEqual(so.picking_ids.move_ids.quantity, 800)
        self.assertEqual((parent.booking_status, parent.held_qty), ("booked", 2200))
        self.assertEqual(self._free(), 500)

    def test_cancel_and_delete_give_qty_back(self):
        self._stock(3000)
        bo = self._blanket()
        parent = bo.reservation_ids
        so = self._so(bo, 1000)
        so._action_cancel()
        self.assertEqual(so.reservation_ids.booking_status, "released")
        self.assertEqual((parent.remaining_qty, parent.held_qty), (3000, 3000))

        so = self._so(bo, 3000)
        self.assertEqual((parent.remaining_qty, parent.move_id.state, parent.booking_status), (0, "cancel", "done"))
        self.assertFalse(bo.can_book_stock)
        so.order_line.unlink()
        self.assertEqual((parent.remaining_qty, parent.held_qty, parent.booking_status), (3000, 3000, "booked"))
        self.assertEqual(self._free(), 0)

    def test_more_than_blanket_booking_and_direct_order(self):
        self._stock(3000)
        bo = self._blanket()
        parent = bo.reservation_ids
        parent._release(2500)
        so = self._so(bo, 1000)
        self.assertEqual(so.reservation_ids.product_uom_qty, 500)
        self.assertTrue(so.can_book_stock)
        so.action_book_stock()
        own = so.reservation_ids - so.reservation_ids.filtered("parent_id")
        self.assertEqual((own.product_uom_qty, own.held_qty), (500, 500))
        self.assertFalse(so.can_book_stock)
        # An order without blanket keeps the normal Book Stock.
        direct = self.env["sale.order"].create({
            "partner_id": self.customer.id,
            "order_line": [(0, 0, {"product_id": self.product.id, "product_uom_qty": 300})],
        })
        self.assertFalse(direct.reservation_ids)
        direct.action_book_stock()
        self.assertEqual((direct.reservation_ids.held_qty, direct.reservation_ids.parent_id.id), (300, False))

    def test_quotation_booked_first_then_blanket(self):
        """Quotation from the blanket booked on its own first: the blanket books only the rest, never twice."""
        self._stock(1000)
        bo = self._blanket(qty=100, book=False)
        so = self._so(bo, 60)
        so.action_book_stock()
        bo.action_book_stock()
        parent = bo.reservation_ids.filtered(lambda r: not r.sale_order_id)
        self.assertEqual(parent.product_uom_qty, 40)
        so.order_line.product_uom_qty = 61
        self.assertEqual(sorted(so.reservation_ids.mapped("product_uom_qty")), [1, 60])
        self.assertEqual(parent.product_uom_qty, 39)
        self.assertEqual(self._free(), 900)

    def test_short_stock_waits_like_order_booking(self):
        self._stock(1000)
        bo = self._blanket(book=False)
        warning = bo.action_book_stock()
        self.assertEqual(warning["params"]["type"], "warning")
        self.assertEqual((bo.reservation_ids.booking_status, bo.reservation_ids.held_qty), ("booked", 1000))

    def test_expired_blanket_releases_rest(self):
        self._stock(3000)
        bo = self._blanket()
        parent = bo.reservation_ids
        self._so(bo, 1000)
        bo.validity_date = fields.Date.today()
        bo.expire_orders()
        self.assertEqual(bo.state, "expired")
        self.assertEqual((parent.booking_status, parent.released_qty, parent.held_qty), ("done", 2000, 0))
        self.assertEqual(self._free(), 2000)

    # ------------------------------------------------------------ Stock report: Blanket PO
    def _po(self, vendor, product, qty, blanket=None, confirm=True):
        order = self.env["purchase.order"].create({
            "partner_id": vendor.id,
            "requisition_id": blanket and blanket.id,
            "order_line": [(0, 0, {"product_id": product.id, "product_qty": qty, "price_unit": 10.0})],
        })
        if confirm:
            order.button_confirm()
        return order

    def _report(self, product):
        product.invalidate_recordset(["blanket_po_qty", "incoming_qty"])
        return product.blanket_po_qty, product.incoming_qty

    def test_blanket_po_then_incoming(self):
        """Blanket PO = agreed but no confirmed PO (no WH/IN); a confirmed PO moves the qty to Incoming."""
        vendor = self.env["res.partner"].create({"name": "BO Vendor"})
        product = self.env["product.product"].create({"name": "BO Greige", "type": "product", "purchase_ok": True})
        blanket = self.env["purchase.requisition"].create({
            "vendor_id": vendor.id,
            "type_id": self.env.ref("purchase_requisition.type_single").id,
            "line_ids": [(0, 0, {"product_id": product.id, "product_qty": 1000, "price_unit": 10.0,
                                 "product_uom_id": product.uom_id.id})],
        })
        self.assertEqual(self._report(product), (0, 0))  # a draft blanket is not agreed yet
        blanket.action_in_progress()
        self.assertEqual(self._report(product), (1000, 0))
        from_blanket = self._po(vendor, product, 400, blanket)
        self.assertEqual(self._report(product), (600, 400))  # no qty counted twice
        rfq = self._po(vendor, product, 300, blanket, confirm=False)  # an RFQ has no WH/IN: still Blanket PO
        self._po(vendor, product, 200)  # a normal PO only adds to Incoming
        self.assertEqual(self._report(product), (600, 600))
        receipt = from_blanket.picking_ids
        receipt.move_ids.quantity = 150
        receipt.move_ids.picked = True
        receipt.with_context(skip_backorder=True, picking_ids_not_to_backorder=[]).button_validate()
        self.assertEqual(self._report(product), (600, 450))  # received goods leave Incoming
        rfq.button_cancel()  # Odoo closes a blanket only without open RFQs
        blanket.action_done()
        self.assertEqual(self._report(product)[0], 0)  # a closed blanket promises nothing more

    # ------------------------------------------------------------ other units of measure (m and yd)
    def _length_units(self):
        yd = self.env["uom.uom"].search([("name", "=", "yd")], limit=1)
        m = self.env["uom.uom"].search([("name", "=", "m")], limit=1)
        if not (yd and m):
            self.skipTest("the units m and yd are not in this database")
        return yd, m

    def test_blanket_booking_in_other_unit(self):
        """A blanket in meters and a quotation in yards: qty moves between them with the unit converted."""
        yd, m = self._length_units()
        product = self.env["product.product"].create({
            "name": "UoM Fabric", "type": "product", "uom_id": yd.id, "uom_po_id": yd.id})
        self.env["stock.quant"]._update_available_quantity(product, self.wh.lot_stock_id, 300.0)
        bo = self.env["sale.blanket.order"].create({
            "partner_id": self.customer.id, "pricelist_id": self.pricelist.id,
            "validity_date": fields.Date.add(fields.Date.today(), days=30),
            "line_ids": [(0, 0, {"product_id": product.id, "original_uom_qty": 100.0, "price_unit": 10.0,
                                 "product_uom": m.id})]})
        bo.action_confirm()
        self.assertFalse(bo.action_book_stock())  # 100 m held in full: no "not all held" warning
        parent = bo.reservation_ids
        self.assertEqual((parent.product_uom, parent.product_uom_qty), (m, 100.0))
        self.assertAlmostEqual(parent.held_qty, 100.0, places=1)
        product.invalidate_recordset(["reservation_count"])
        self.assertAlmostEqual(product.reservation_count, 109.36, places=1)  # Booked column, in yards
        so = self.env["sale.order"].create({
            "partner_id": self.customer.id,
            "order_line": [(0, 0, {"product_id": product.id, "product_uom_qty": 54.68, "product_uom": yd.id,
                                   "blanket_order_line": bo.line_ids.id})]})
        child = so.reservation_ids
        self.assertEqual(child.product_uom, m)
        self.assertAlmostEqual(child.product_uom_qty, 50.0, places=1)
        self.assertAlmostEqual(parent.product_uom_qty, 50.0, places=1)
        product.invalidate_recordset(["reservation_count"])
        self.assertAlmostEqual(product.reservation_count, 109.36, places=1)  # moved, not held twice
        so.order_line.product_uom_qty = 109.36
        self.assertAlmostEqual(child.product_uom_qty, 100.0, places=1)
        self.assertEqual(parent.booking_status, "done")
        so._action_cancel()
        self.assertAlmostEqual(parent.product_uom_qty, 100.0, places=1)
        self.assertEqual(parent.booking_status, "booked")

    def test_blanket_po_in_other_unit(self):
        """Blanket PO column: a purchase blanket in meters is shown in the unit of the product (yards)."""
        yd, m = self._length_units()
        vendor = self.env["res.partner"].create({"name": "UoM Vendor"})
        product = self.env["product.product"].create({
            "name": "UoM Greige", "type": "product", "purchase_ok": True, "uom_id": yd.id, "uom_po_id": yd.id})
        blanket = self.env["purchase.requisition"].create({
            "vendor_id": vendor.id,
            "type_id": self.env.ref("purchase_requisition.type_single").id,
            "line_ids": [(0, 0, {"product_id": product.id, "product_qty": 100.0, "price_unit": 10.0,
                                 "product_uom_id": m.id})]})
        blanket.action_in_progress()
        self.assertAlmostEqual(self._report(product)[0], 109.36, delta=0.02)  # the conversion rounds to 0,01
