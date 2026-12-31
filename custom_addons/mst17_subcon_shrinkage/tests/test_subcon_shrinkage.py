from odoo.exceptions import AccessError, ValidationError
from odoo.tests import new_test_user, tagged
from odoo.tests.common import TransactionCase

from ..models.subcon_calc import MSU_REF, share_raw_material, subcon_totals
from ..models.subcon_input import NANO_REF


@tagged("post_install", "-at_install")
class TestSubconShrinkage(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Report = cls.env["mst.subcon.shrinkage"]
        cls.yard, cls.meter = cls.env.ref("uom.product_uom_yard"), cls.env.ref("uom.product_uom_meter")
        cls.warehouse = cls.env["stock.warehouse"].search([], limit=1)
        cls.stock = cls.warehouse.lot_stock_id
        cls.supplier = cls.env.ref("stock.stock_location_suppliers")
        cls.vendor, cls.msu, cls.nano = cls.env["res.partner"].create([
            {"name": "Subcon Test", "ref": "T-SUB"}, {"name": "MSU Proses Test", "ref": MSU_REF}, {"name": "NANO Test", "ref": NANO_REF}])
        cls.red, cls.blue, cls.greige = cls.env["product.product"].create([
            {"name": name, "type": "product", "uom_id": cls.yard.id, "uom_po_id": cls.yard.id} for name in ("FG Red", "FG Blue", "Greige")])
        cls.dyeing, cls.heat_cut = cls.env["product.product"].create([
            {"name": name, "type": "service"} for name in ("Jasa Makloon Dyeing", "Jasa Heat Cut")])
        cls.closed = cls.env["subcontracting.state"].create({"name": "Closed"})

    def _subcon(self, *lines, vendor=None):
        """lines: (product, raw material used[, raw material uom[, line uom]])"""
        subcon = self.env["subcontracting"].create({"vendor_id": (vendor or self.vendor).id})
        for product, used, *uoms in lines:
            line = self.env["subcontracting.line"].create({
                "subcon_id": subcon.id, "product_id": product.id, "quantity": used, "uom_id": (uoms[1] if len(uoms) > 1 else self.yard).id})
            self.env["subcontracting.raw.material"].create({
                "subcon_line_id": line.id, "product_id": self.greige.id, "quantity": used, "quantity_used": used,
                "uom_id": (uoms[0] if uoms else self.yard).id})
            self.env["subcontracting.fee"].create({"subcon_line_id": line.id, "product_id": self.dyeing.id})
        return subcon

    def _po(self, partner, product, subcon_line=None):
        po = self.env["purchase.order"].create({"partner_id": partner.id, "order_line": [(0, 0, {
            "product_id": product.id, "product_qty": 1, "price_unit": 1, "product_uom": self.yard.id,
            "subcontracting_line_id": subcon_line and subcon_line.id})]})
        po.button_confirm()
        po.picking_ids.action_cancel()
        return po

    def _move(self, name, product, qty, src, dst, picking_type, **vals):
        picking = self.env["stock.picking"].create({
            "name": name, "picking_type_id": picking_type.id, "location_id": src.id, "location_dest_id": dst.id,
            "origin": vals.pop("origin", False), "note": vals.pop("note", False)})
        move = self.env["stock.move"].create({
            "name": name, "picking_id": picking.id, "product_id": product.id, "product_uom_qty": qty, "product_uom": self.yard.id,
            "location_id": src.id, "location_dest_id": dst.id, **vals})
        move.quantity = qty
        move.picked = True
        picking._action_done()
        return move

    def _receive(self, line, qty, name="WH/IN/SUBT1", **vals):
        """Receipt on a new PO, like every receipt of a subcon on live."""
        po = self._po(line.subcon_id.vendor_id, line.product_id, line)
        line.quantity_produced += qty
        self._move(name, line.product_id, qty, self.supplier, self.stock, self.warehouse.in_type_id,
                   purchase_line_id=po.order_line.id, origin=po.name, **vals)
        return po

    def _return(self, product, qty, origin, name="WH/RTN/SUBT1", **vals):
        return self._move(name, product, qty, self.stock, self.supplier, self.warehouse.out_type_id, origin=origin, **vals)

    def _qc(self, po, name="WH/QCP/SUBT1", lot=False, origin=False, **qty):
        product = po.order_line.product_id
        link = {"purchase_line_id": po.order_line.id} if "QCP" in name else {}
        move = self._move(name, product, 1, self.stock, self.stock, self.warehouse.int_type_id, origin=origin, **link)
        self.env["sh.quality.check.line"].create({"product_id": product.id, "picking_id": move.picking_id.id, "lot_name": lot, **qty})

    def _rows(self, subcon):
        self.Report.sudo()._refresh()
        return self.Report.search([("source", "=", subcon.name)], order="line_no, id")

    def test_formula(self):
        a, total = subcon_totals({"a": 280, "b": 20, "bs": 0}, {"a": 30, "b": 0, "bs": 0},
                                 {"test": 100, "pass": 95, "down": 3, "bs": 2}, 5)
        self.assertEqual((a, total), (245, {"a": 245, "b": 18, "bs": 2, "finish": 270}))
        used = {("x", 1): 60, ("x", 2): 40, ("y", 3): 100}
        finish = {("x", 1): 150, ("x", 2): 150, ("y", 3): 50}
        self.assertEqual(share_raw_material(used, finish), {("x", 1): 90, ("x", 2): 60, ("y", 3): 50})
        self.assertEqual(share_raw_material(used, dict.fromkeys(finish, 0)), used, "nothing received: as in Odoo")

    def test_row_with_qc(self):
        subcon = self._subcon((self.red, 280, self.meter))
        po = self._receive(subcon.subcon_line_ids, 300, qty_a0=280, qty_b0=20)
        self._qc(po, qty_to_test=100, yard_counter_qty=100, pass_qty=95, down_qty=3)  # 2 = BS
        self.env["mst.subcon.greige.bgrade"].create({"subcon_id": subcon.id, "product_id": self.red.id, "qty": 5})
        row = self._rows(subcon)
        self.assertEqual((row.total_a, row.total_b_greige, row.total_b_finish, row.total_bs, row.total_finish), (275, 5, 18, 2, 300))
        self.assertAlmostEqual(row.rm_qty_fg, 306.21, 2)
        self.assertAlmostEqual(row.loss_pct, 2.03, 2)
        self.assertAlmostEqual(row.b_bs_makloon_pct, 6.67, 2)
        self.assertAlmostEqual(row.b_bs_mst_pct, 8.33, 2)
        self.assertEqual((row.grade_check, row.purchase_names, row.check_note), ("valid", po.name, False))

    def test_line_in_meters(self):
        """SUB0023: the line and its raw material are in m, the receipt is in y."""
        subcon = self._subcon((self.red, 2209, self.meter, self.meter))
        self._receive(subcon.subcon_line_ids, 2415.79, qty_a0=2415.79)
        row = self._rows(subcon)
        self.assertAlmostEqual(row.rm_qty_fg, 2209, 1)
        self.assertAlmostEqual(row.loss_pct, 0, 1)

    def test_counter_in_meters_is_noted(self):
        subcon = self._subcon((self.red, 100))
        po = self._receive(subcon.subcon_line_ids, 100, qty_a0=100)
        self._qc(po, qty_to_test=100, yard_counter_qty=91.5, pass_qty=91.5)
        self.assertEqual(self._rows(subcon).check_note, "Yard Counter looks like meters")

    def test_return_follows_origin_grades(self):
        """SUB0679: grade A went back whole, B and BS stay."""
        subcon = self._subcon((self.red, 1200))
        line = subcon.subcon_line_ids
        self._receive(line, 1000, qty_a0=1000)
        self._receive(line, 100, name="WH/IN/SUBT2", qty_b0=80, qty_bs=20)
        self._return(self.red, 1000, "WH/IN/SUBT1 (%s)" % subcon.name)
        row = self._rows(subcon)
        self.assertEqual((row.total_a, row.total_b_finish, row.total_bs, row.qty_return), (0, 80, 20, 1000))
        self.assertEqual((row.receipt_qty, row.grade_check), (1100, "valid"), "the receipt itself is still valid")
        # the repaired roll comes back on 'Return of WH/RTN/...', without a PO line
        self._move("WH/IN/SUBT3", self.red, 990, self.supplier, self.stock, self.warehouse.in_type_id,
                   origin="Return of WH/RTN/SUBT1", qty_a0=990)
        row = self._rows(subcon)
        self.assertEqual((row.total_a, row.receipt_qty, row.purchase_names.count(",")), (990, 2090, 1))

    def test_return_without_receipt_number(self):
        subcon = self._subcon((self.red, 100), (self.blue, 100))
        self._receive(subcon.subcon_line_ids[0], 100, qty_a0=60, qty_b0=40)
        self._return(self.red, 10, "%s ; P99999" % subcon.name)
        self._return(self.greige, 10, subcon.name, name="WH/RTN/SUBT2")  # not a product of this subcon
        first, second = self._rows(subcon)
        self.assertEqual((first.total_a, first.total_b_finish, first.qty_return), (50, 40, 10))
        self.assertIn("Return without origin WH/IN: 10", first.check_note)
        self.assertEqual((second.line_no, second.grade_check, second.qty_return), (2, "no_receipt", 0))

    def test_admin_returns(self):
        subcon = self._subcon((self.red, 1000))
        line = subcon.subcon_line_ids
        self._receive(line, 500, qty_a0=500)
        self._receive(line, 300, name="WH/IN/SUBT2", qty_a0=200, qty_b0=100, note="<p>DIRETUR ADMIN LEBIH 30 (WH/RTN/SUBT2)</p>")
        self._return(self.red, 500, "WH/IN/SUBT1", note="<p>RETUR&nbsp;ADMIN salah lot</p>")
        self._return(self.red, 30, subcon.name, name="WH/RTN/SUBT2", note="<p>RETUR ADMIN</p>")
        row = self._rows(subcon)
        self.assertEqual((row.receipt_qty, row.total_a, row.total_b_finish), (300, 180, 90), "whole receipt out, part cut")
        self.assertEqual((row.qty_return, row.qty_admin_return, row.check_note), (0, 530, False))

    def test_not_valid_grades(self):
        subcon = self._subcon((self.red, 100))
        self._receive(subcon.subcon_line_ids, 100, qty_b0=10)
        row = self._rows(subcon)
        self.assertEqual((row.grade_check, row.total_a, row.total_b_finish), ("not_valid", 90, 10))

    def test_qc_of_internal_transfers(self):
        """A lot without WH/QCP uses its INT row, found through the PO in the lot name."""
        subcon = self._subcon((self.red, 200))
        po = self._receive(subcon.subcon_line_ids, 200, qty_a0=200)
        self._qc(po, lot=po.name + ".1.001", qty_to_test=50, yard_counter_qty=50, pass_qty=45, down_qty=5)
        self._qc(po, name="INT/SUBT1", lot=po.name + ".1.001", qty_to_test=50, yard_counter_qty=50, pass_qty=0, down_qty=50)
        self._qc(po, name="INT/SUBT2", lot=po.name + ".1.002", qty_to_test=50, yard_counter_qty=50, pass_qty=47, down_qty=3)
        self._qc(po, name="INT/SUBT3", lot="OLD.1.003", origin=subcon.name, qty_to_test=50, yard_counter_qty=50, pass_qty=49, down_qty=1)
        self._qc(po, name="INT/SUBT4", lot="OLD.1.004", qty_to_test=50, yard_counter_qty=50, pass_qty=50)
        row = self._rows(subcon)
        self.assertEqual((row.inspected, row.qty_pass, row.qty_down), (150, 141, 9))

    def test_closed_shares_raw_material(self):
        subcon = self._subcon((self.red, 100), (self.blue, 300))
        first, second = subcon.subcon_line_ids
        self._receive(first, 180, qty_a0=180)
        self._receive(second, 180, name="WH/IN/SUBT2", qty_a0=180)
        first.vendor_state = self.closed
        self.assertEqual(self._rows(subcon).mapped("rm_qty_fg"), [100, 300], "one line is still open")
        second.vendor_state = self.closed
        rows = self._rows(subcon)
        self.assertEqual(rows.mapped("rm_qty_fg"), [200, 200])
        self.assertEqual(rows.mapped("loss_pct"), [10, 10])

    def test_heat_cut_and_second_raw_material(self):
        subcon = self._subcon((self.red, 100))
        line = subcon.subcon_line_ids
        self.env["subcontracting.fee"].create({"subcon_line_id": line.id, "product_id": self.heat_cut.id})
        self._receive(line, 200, qty_a0=200)
        row = self._rows(subcon)
        self.assertEqual((row.rm_qty, row.rm_qty_fg, row.loss_pct), (100, 200, 0))
        self.assertEqual(row.services, "Jasa Makloon Dyeing, Jasa Heat Cut")
        self.env["subcontracting.raw.material"].create({
            "subcon_line_id": line.id, "product_id": self.greige.id, "quantity_used": 25, "uom_id": self.yard.id})
        rows = self._rows(subcon)
        self.assertEqual((rows.mapped("total_finish"), rows.mapped("rm_qty_fg")), ([200, 0], [200, 50]), "finish is counted once")
        self.assertEqual(rows.mapped("loss_pct"), [20, 0])

    def test_raw_material_in_bales(self):
        unit = self.env.ref("uom.product_uom_unit")
        subcon = self._subcon((self.red, 7, unit))
        self._receive(subcon.subcon_line_ids, 100, qty_a0=100)
        row = self._rows(subcon)
        self.assertEqual((row.rm_qty, row.loss_pct), (7, 0))
        self.assertIn("no % loss", row.check_note)

    def test_msu_services(self):
        subcon = self._subcon((self.red, 100), vendor=self.msu)
        self._receive(subcon.subcon_line_ids, 100, qty_a0=80, qty_b0=20)
        row = self._rows(subcon)
        self.assertEqual((row.b_bs_makloon_pct, row.b_bs_mst_pct), (20, 0))
        self.env["mst.subcon.service"].create({"product_id": self.dyeing.id})
        row = self._rows(subcon)
        self.assertEqual((row.b_bs_makloon_pct, row.b_bs_mst_pct), (0, 20))

    def test_nano(self):
        po = self._po(self.nano, self.red)
        self._move("WH/IN/SUBT1", self.red, 190, self.supplier, self.stock, self.warehouse.in_type_id,
                   purchase_line_id=po.order_line.id, qty_a0=190)
        nano = self.env["mst.subcon.nano"].create({
            "order_id": po.id, "product_id": self.red.id, "fg_qty": 200, "rm_product_id": self.greige.id, "rm_qty": 182.88, "buyer": "Budi"})
        self.Report._refresh()
        row = self.Report.search([("nano_id", "=", nano.id)])
        self.assertEqual((row.source, row.remarks, row.total_finish), (po.name, "Buyer: Budi", 190))
        self.assertAlmostEqual(row.rm_qty_fg, 200, 2)
        self.assertAlmostEqual(row.loss_pct, 5, 2)
        with self.assertRaises(ValidationError):
            self.env["mst.subcon.nano"].create({"order_id": po.id, "product_id": self.blue.id, "rm_qty": 1})
        with self.assertRaises(ValidationError):
            other = self._po(self.vendor, self.red)
            self.env["mst.subcon.nano"].create({"order_id": other.id, "product_id": self.red.id, "rm_qty": 1})

    def test_refresh_and_cancel(self):
        subcon = self._subcon((self.red, 100))
        self.assertEqual(self._rows(subcon), self._rows(subcon), "rows keep their id")
        subcon.action_cancel()
        self.assertFalse(self._rows(subcon))

    def test_access(self):
        subcon = self._subcon((self.red, 100))
        stock = new_test_user(self.env, "subcon_stock", groups="stock.group_stock_user")
        ppic = new_test_user(self.env, "subcon_ppic", groups="stock.group_stock_user,mst17_subcon_shrinkage.group_subcon_input")
        buyer = new_test_user(self.env, "subcon_buyer", groups="purchase.group_purchase_user")
        vals = {"subcon_id": subcon.id, "product_id": self.red.id, "qty": 5}
        menu = self.env.ref("mst17_subcon_shrinkage.action_open_subcon_shrinkage")
        for user in (stock, ppic, buyer):
            self.assertEqual(self.Report.with_user(user).action_open()["res_model"], "mst.subcon.shrinkage")
            self.assertEqual(menu.with_user(user).run()["res_model"], "mst.subcon.shrinkage")
        with self.assertRaises(AccessError):
            menu.with_user(new_test_user(self.env, "subcon_none", groups="base.group_user")).run()
            self.Report.with_user(user).search_read([("source", "=", subcon.name)], ["product_id", "total_finish", "odoo_loss"])
        for user in (ppic, buyer):
            self.env["mst.subcon.greige.bgrade"].with_user(user).create(vals)
        with self.assertRaises(AccessError):
            self.env["mst.subcon.greige.bgrade"].with_user(stock).create(vals)
        with self.assertRaises(AccessError):
            self.Report.with_user(buyer).create({"source": "x"})
        with self.assertRaises(ValidationError):
            self.env["mst.subcon.greige.bgrade"].create({**vals, "product_id": self.blue.id})
