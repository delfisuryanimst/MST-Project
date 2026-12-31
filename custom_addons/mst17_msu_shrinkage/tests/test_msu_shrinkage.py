from odoo.exceptions import AccessError, ValidationError
from odoo.tests import new_test_user, tagged
from odoo.tests.common import TransactionCase

from ..models.msu_calc import VENDOR_REF, msu_greige


@tagged("post_install", "-at_install")
class TestMsuShrinkage(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Report = cls.env["mst.msu.shrinkage"]
        cls.yard, cls.meter = cls.env.ref("uom.product_uom_yard"), cls.env.ref("uom.product_uom_meter")
        cls.warehouse = cls.env["stock.warehouse"].search([], limit=1)
        cls.stock = cls.warehouse.lot_stock_id
        cls.supplier = cls.env.ref("stock.stock_location_suppliers")
        cls.vendor = cls.env["res.partner"].create({"name": "MSU Test", "ref": VENDOR_REF})
        cls.red, cls.blue = cls.env["product.product"].create([
            {"name": name, "type": "product", "uom_id": cls.yard.id, "uom_po_id": cls.yard.id} for name in ("PRN Red", "PRN Blue")])

    def _po(self, *lines, partner=None):
        """lines: (product, qty[, uom]). The receipt made by Odoo is cancelled: the tests make their own."""
        po = self.env["purchase.order"].create({
            "partner_id": (partner or self.vendor).id,
            "order_line": [(0, 0, {"product_id": l[0].id, "product_qty": l[1], "price_unit": 1,
                                   "product_uom": (l[2] if len(l) > 2 else self.yard).id}) for l in lines]})
        po.button_confirm()
        po.picking_ids.action_cancel()
        return po

    def _move(self, name, line, qty, src, dst, picking_type, **vals):
        picking = self.env["stock.picking"].create({
            "name": name, "picking_type_id": picking_type.id, "location_id": src.id, "location_dest_id": dst.id,
            "origin": vals.pop("origin", line.order_id.name), "note": vals.pop("note", False)})
        move = self.env["stock.move"].create({
            "name": name, "picking_id": picking.id, "product_id": line.product_id.id, "product_uom_qty": qty,
            "product_uom": self.yard.id, "location_id": src.id, "location_dest_id": dst.id, "purchase_line_id": line.id, **vals})
        move.quantity = qty
        move.picked = True
        picking._action_done()
        return move

    def _receive(self, line, qty, name="WH/IN/MSU1", **vals):
        return self._move(name, line, qty, self.supplier, self.stock, self.warehouse.in_type_id, **vals)

    def _return(self, line, qty, name="WH/OUT/MSU1", **vals):
        return self._move(name, line, qty, self.stock, self.supplier, self.warehouse.out_type_id, **vals)

    def _qc(self, line, name="WH/QCP/MSU1", date=None, **qty):
        move = self._move(name, line, 1, self.stock, self.stock, self.warehouse.int_type_id)
        if date:
            move.picking_id.date_done = date
        self.env["sh.quality.check.line"].create({"product_id": line.product_id.id, "picking_id": move.picking_id.id, **qty})

    def _usage(self, po, qty, uom="m"):
        self.env["mst.msu.greige.usage"].create({"order_id": po.id, "qty": qty, "uom": uom})

    def _rows(self, po):
        self.Report.sudo()._refresh()
        return self.Report.search([("order_id", "=", po.id)], order="line_no")

    def test_greige_formula(self):
        self.assertEqual(msu_greige(300, 1000, 0, 0, 1000, False), 300, "by demand while the PO is open")
        self.assertEqual(msu_greige(300, 1000, 300, 600, 1000, True), 500, "by finish when fully received")
        self.assertEqual(msu_greige(300, 1000, 0, 0, 1000, True), 300, "nothing received: by demand")
        self.assertEqual(msu_greige(0, 0, 0, 0, 1000, False), 0)

    def test_totals_with_qc(self):
        po = self._po((self.red, 300), (self.blue, 700))
        self._receive(po.order_line[0], 300, qty_a0=280, qty_b0=20)
        self._qc(po.order_line[0], qty_to_test=100, yard_counter_qty=100, pass_qty=95, down_qty=3)  # 2 = BS
        self._qc(po.order_line[0], name="WH/QCP/MSU2", qty_to_test=50)  # no yard counter: not inspected yet
        self._usage(po, 1000)
        self.env["mst.msu.greige.bgrade"].create({"order_id": po.id, "product_id": self.red.id, "qty": 5})
        self._move("WH/IN/MSU2", po.order_line[1], 1, self.supplier, self.stock, self.warehouse.in_type_id, qty_a0=1)
        self.env["stock.picking"].create({
            "name": "WH/IN/MSU3", "picking_type_id": self.warehouse.in_type_id.id, "location_id": self.supplier.id,
            "location_dest_id": self.stock.id, "move_ids": [(0, 0, {
                "name": "open", "product_id": self.blue.id, "product_uom_qty": 5, "product_uom": self.yard.id,
                "location_id": self.supplier.id, "location_dest_id": self.stock.id, "purchase_line_id": po.order_line[1].id})]})
        row, other = self._rows(po)
        self.assertEqual(po.receipt_status, "partial")
        self.assertEqual((row.greige_qty, other.greige_qty), (300, 700))
        self.assertEqual((row.total_a, row.total_b_greige, row.total_b_finish, row.total_bs, row.total_finish), (275, 5, 20, 0, 300))
        self.assertEqual((row.qty_to_test, row.yard_counter, row.qty_pass, row.qty_down, row.qc_bs), (100, 100, 95, 3, 2))
        self.assertAlmostEqual(row.loss_pct, (300 - 300 * 0.9144) / 300 * 100, 4)
        self.assertAlmostEqual(row.b_bs_makloon_pct, 20 / 300 * 100, 4)
        self.assertAlmostEqual(row.b_bs_mst_pct, 25 / 300 * 100, 4)
        self.assertAlmostEqual(row.b_greige_pct, 5 / 300 * 100, 4)
        self.assertEqual((row.grade_check, row.remarks, row.qty_to_test and other.qty_to_test), ("valid", False, 0))

    def test_return_and_receipt_again(self):
        """Numbers of P01843, item 23363866: A + B + BS is exactly what stayed here."""
        po = self._po((self.red, 2300))
        line = po.order_line
        self._receive(line, 2702, name="WH/IN/MSU7215", qty_a0=2271, qty_b0=270, qty_bs=161)
        self._return(line, 300, origin="Return of WH/IN/MSU7215")
        self._receive(line, 292, name="WH/IN/MSU19052", note="<p>ex Return</p>", qty_a1=285, qty_bs=7)
        row = self._rows(po)
        self.assertEqual((row.total_a, row.total_b_finish, row.total_bs, row.qty_return), (2256, 270, 168, 300))
        self.assertEqual((row.qty_finish, row.total_finish, row.grade_check), (2694, 2694, "valid"))
        self.assertAlmostEqual(row.qty_b, 270 - 300 * 270 / 2702, 2, "the grade columns follow the receipt of the return")
        self.assertEqual(row.remarks, "Greige usage not filled in")
        self.assertEqual((row.greige_qty, row.loss_pct), (0, 0))

    def test_return_without_origin(self):
        po = self._po((self.red, 100))
        self._receive(po.order_line, 100, qty_a0=80, qty_b0=20)
        self._return(po.order_line, 10, origin="unknown")
        row = self._rows(po)
        self.assertEqual((row.qty_a, row.qty_b, row.total_a), (70, 20, 70))
        self.assertIn("Return without origin WH/IN: 10.0", row.remarks)

    def test_admin_return_is_left_out(self):
        po = self._po((self.red, 100))
        self._receive(po.order_line, 100, qty_a0=100)
        self._receive(po.order_line, 50, name="WH/IN/MSU2", qty_a0=50)
        self._return(po.order_line, 50, origin="Return of WH/IN/MSU2", note="<p>RETUR&nbsp;<b>Admin</b></p>")
        row = self._rows(po)
        self.assertEqual((row.total_a, row.total_finish, row.qty_return, row.qty_admin_return), (100, 100, 0, 50))
        self.assertEqual(row.reference, "WH/IN/MSU1")

    def test_partial_admin_return(self):
        """P02616: one roll went back on paper, the rest of the receipt stays."""
        po = self._po((self.red, 1000))
        self._receive(po.order_line, 1000, qty_a0=900, qty_b0=100)
        self._return(po.order_line, 100, origin="Return of WH/IN/MSU1", note="<p>1 ROLL RETUR ADMIN</p>")
        self._return(po.order_line, 50, name="WH/OUT/MSU2", origin="Return of WH/IN/MSU1")
        row = self._rows(po)
        self.assertEqual((row.total_finish, row.qty_return, row.qty_admin_return), (850, 50, 100))
        self.assertEqual((row.total_a, row.total_b_finish), (750, 100))
        self.assertAlmostEqual(row.qty_b, 85, 2, "grades go down in proportion")

    def _roll(self, move, lot, date):
        move.move_line_ids.lot_name = lot
        move.picking_id.date_done = date

    def test_returned_rolls_are_not_in_qc(self):
        po = self._po((self.red, 100))
        line = po.order_line
        self._roll(self._receive(line, 60, qty_a0=60), "R1", "2026-01-05")
        self._roll(self._receive(line, 40, name="WH/IN/MSU2", qty_a0=40), "R2", "2026-01-05")
        self._qc(line, date="2026-01-10", lot_name="r1 ", qty_to_test=60, yard_counter_qty=58, pass_qty=38, down_qty=20)
        self._qc(line, name="WH/QCP/MSU2", date="2026-01-10", lot_name="R2", qty_to_test=40, yard_counter_qty=39, pass_qty=39)
        row = self._rows(po)
        self.assertEqual((row.qty_to_test, row.qty_down, row.total_finish), (100, 20, 97))
        self._roll(self._return(line, 60, origin="Return of WH/IN/MSU1"), "R1", "2026-01-20")
        row = self._rows(po)
        self.assertEqual((row.qty_to_test, row.yard_counter, row.qty_down, row.total_finish), (40, 39, 0, 39))
        self._roll(self._receive(line, 55, name="WH/IN/MSU3", qty_a0=55), "R1", "2026-01-25")
        self._qc(line, name="WH/QCP/MSU3", date="2026-01-30", lot_name="R1", qty_to_test=55, yard_counter_qty=54, pass_qty=52, down_qty=2)
        row = self._rows(po)
        self.assertEqual((row.qty_to_test, row.qty_down, row.total_finish), (95, 2, 93), "only the new QC of the roll counts")

    def test_returned_admin_roll_is_not_in_qc(self):
        po = self._po((self.red, 100))
        line = po.order_line
        self._roll(self._receive(line, 100, qty_a0=100), "R1", "2026-01-05")
        self._qc(line, date="2026-01-10", lot_name="R1", qty_to_test=100, yard_counter_qty=90, pass_qty=90)
        self._roll(self._return(line, 100, origin="Return of WH/IN/MSU1", note="<p>RETUR ADMIN</p>"), "R1", "2026-01-20")
        self._roll(self._receive(line, 100, name="WH/IN/MSU2", qty_a0=100), "R1", "2026-01-20 10:00:00")
        self._qc(line, name="WH/QCP/MSU2", date="2026-01-21", lot_name="R1", qty_to_test=100, yard_counter_qty=95, pass_qty=95)
        row = self._rows(po)
        self.assertEqual((row.qty_to_test, row.yard_counter, row.total_finish), (100, 95, 95))

    def test_not_valid_grades(self):
        """P00870: A was filled with the whole receipt."""
        po = self._po((self.red, 1000))
        self._receive(po.order_line, 1029.09, qty_a0=1029.09, qty_a2=977.69, qty_b0=51.4)
        row = self._rows(po)
        self.assertEqual(row.grade_check, "not_valid")
        self.assertAlmostEqual(row.total_a, 977.69, 2)
        self.assertAlmostEqual(row.total_b_finish, 51.4, 2)

    def test_fully_received_shares_by_finish(self):
        po = self._po((self.red, 500), (self.blue, 500))
        self._receive(po.order_line[0], 600, qty_a0=600)
        self._receive(po.order_line[1], 200, name="WH/IN/MSU2", qty_a0=200)
        self._usage(po, 500)
        self._usage(po, 500, "y")
        self.assertEqual(po.receipt_status, "full")
        first, second = self._rows(po)
        self.assertAlmostEqual(first.greige_usage, 957.2, 2, "lines are added up, yards become meters")
        self.assertAlmostEqual(first.greige_qty, 717.9, 2)
        self.assertAlmostEqual(second.greige_qty, 239.3, 2)
        self.assertAlmostEqual(first.loss_pct, second.loss_pct, 4)

    def test_demand(self):
        po = self._po((self.red, 100, self.meter), (self.red, 50), (self.blue, 40), (self.blue, 30))
        self._receive(po.order_line[2], 40, qty_a0=40)
        self._return(po.order_line[2], 30, origin="Return of WH/IN/MSU1")
        red, blue = self._rows(po)
        self.assertAlmostEqual(red.demand, 100 / 0.9144 + 50, 2, "meters become yards, both lines count")
        self.assertEqual(blue.demand, 40, "the second line replaces the returned goods")

    def test_refresh_keeps_records(self):
        po, gone = self._po((self.red, 100)), self._po((self.blue, 100))
        row, old = self._rows(po), self._rows(gone)
        gone.button_cancel()
        self._usage(po, 90)
        self.assertEqual(self._rows(po), row)
        self.assertEqual((row.greige_qty, row.remarks), (90, False))
        self.assertFalse(old.exists())

    def test_input_checks(self):
        po = self._po((self.red, 1))
        other = self._po((self.red, 1), partner=self.env["res.partner"].create({"name": "Other"}))
        with self.assertRaises(ValidationError):
            self._usage(other, 1)
        with self.assertRaises(ValidationError):
            self.env["mst.msu.greige.bgrade"].create({"order_id": po.id, "product_id": self.blue.id, "qty": 1})

    def test_rights(self):
        po = self._po((self.red, 1))
        user = lambda login, groups: new_test_user(self.env, login, groups=groups)
        buyer = user("msu_buyer", "purchase.group_purchase_user")
        ppic = user("msu_ppic", "stock.group_stock_user,mst17_msu_shrinkage.group_msu_input")
        stock = user("msu_stock", "stock.group_stock_user")
        menu = self.env.ref("mst17_msu_shrinkage.action_open_msu_shrinkage")
        for reader in (buyer, ppic, stock):
            self.assertEqual(self.Report.with_user(reader).action_open()["res_model"], "mst.msu.shrinkage")
            self.assertEqual(menu.with_user(reader).run()["res_model"], "mst.msu.shrinkage")
            self.assertTrue(self.Report.with_user(reader).search_read([("order_id", "=", po.id)]))
        Usage = self.env["mst.msu.greige.usage"]
        for writer in (buyer, ppic):
            Usage.with_user(writer).create({"order_id": po.id, "qty": 1})
        with self.assertRaises(AccessError):
            Usage.with_user(stock).create({"order_id": po.id, "qty": 1})
        with self.assertRaises(AccessError):
            self.Report.with_user(buyer).search([], limit=1).write({"greige_qty": 1})
        nobody = user("msu_none", "base.group_user")
        with self.assertRaises(AccessError):
            self.Report.with_user(nobody).action_open()
        with self.assertRaises(AccessError):
            menu.with_user(nobody).run()
