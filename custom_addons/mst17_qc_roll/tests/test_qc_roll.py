from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, tagged

from odoo.addons.mst17_qc_roll.models.stock_lot import ROLL_ID, epc_v4


@tagged("post_install", "-at_install")
class TestQcRoll(TransactionCase):
    """FDD QC ID Roll R-01..R-16, with the rolls of mockup boards 7-9."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        env.user.groups_id |= env.ref("mst17_qc_roll.group_qc_koordinator")
        cls.wh = env.ref("stock.warehouse0")
        Location = env["stock.location"]
        cls.qc = Location.create({"name": "QC0500", "location_id": cls.wh.lot_stock_id.id})
        cls.l0500 = Location.create({"name": "L0500", "location_id": cls.wh.lot_stock_id.id})
        env.company.write({"mst_qc_location_id": cls.qc.id, "mst_qc_qty_tolerance": 5})
        Product = env["product.product"]
        cls.product = Product.create({"name": "83013022", "default_code": "83013022", "type": "product", "tracking": "lot"})
        cls.product_a2 = Product.create({"name": "83013025", "default_code": "83013025", "type": "product", "tracking": "lot"})
        cls.product_b = Product.create({"name": "99999002", "default_code": "99999002", "type": "product", "tracking": "lot"})
        cls.qcp = env["stock.picking"].create({
            "picking_type_id": cls.wh.int_type_id.id, "location_id": cls.l0500.id, "location_dest_id": cls.qc.id})
        cls.has_epc = "x_epc" in env["stock.lot"]._fields

    def _roll(self, qty, **lot_vals):
        lot = self.env["stock.lot"].create(dict(
            name=self.env["ir.sequence"].next_by_code("mst.roll.id"), product_id=self.product.id, **lot_vals))
        self.env["stock.quant"]._update_available_quantity(self.product, self.qc, qty, lot_id=lot)
        return lot

    def _inspection(self, lot, qty, **vals):
        return self.env["mst.qc.inspection"].create(dict(
            picking_id=self.qcp.id, lot_id=lot.id, location_id=self.qc.id, qty_result=qty, **vals))

    def _qty(self, lot):
        lot.invalidate_recordset(["product_qty"])
        return lot.product_qty

    def _events(self, lot):
        return lot.mst_history_ids.mapped("event")

    def test_roll_id_and_epc(self):
        """R-01: an ID Roll lot is marked and gets its EPC v4."""
        self.assertEqual(epc_v4("R26-000123"), "40000000000000000000000026000123")
        lot = self._roll(10)
        self.assertTrue(ROLL_ID.match(lot.name))
        self.assertTrue(lot.mst_is_roll_id)
        if self.has_epc:
            self.assertEqual(lot.x_epc, epc_v4(lot.name))

    def test_lot_warna_only(self):
        """R-06, board 7 row 1: only the field and the history change, no Simplified MO."""
        lot = self._roll(59.60, mst_lot_warna="01")
        ins = self._inspection(lot, 59.60, lot_warna_result="19")
        self.assertEqual((ins.result_type, ins.result_preview), ("data", "Lot Warna"))
        ins.action_validate_result()
        self.assertFalse(ins.conversion_ids)
        self.assertEqual(lot.mst_lot_warna, "19")
        self.assertAlmostEqual(self._qty(lot), 59.60)
        history = lot.mst_history_ids.filtered(lambda h: h.event == "lot_warna")
        self.assertEqual((history.old_value, history.new_value), ("01", "19"))

    def test_qty_correction_same_lot(self):
        """R-07, appendix D: 59,60 -> 51,00 on the same lot; above the tolerance a reason is needed."""
        lot = self._roll(59.60)
        ins = self._inspection(lot, 51.0)
        with self.assertRaises(UserError):
            ins.action_validate_result()
        ins.reason = "Short roll"
        ins.action_validate_result()
        self.assertEqual(ins.conversion_ids.conversion_type, "qty_adjust")
        self.assertEqual(ins.conversion_ids.produce_line_ids.lot_id, lot)
        self.assertAlmostEqual(self._qty(lot), 51.0)
        self.assertTrue(ins.alert_id)

    def test_product_change(self):
        """R-09, board 9: same lot name in the other product, the tag moves, a reason is needed."""
        lot = self._roll(88.0, mst_lot_warna="01", mst_k3l="K3L:21-D-000736")
        epc = self.has_epc and lot.x_epc
        ins = self._inspection(lot, 88.0, product_result_id=self.product_a2.id)
        self.assertEqual(ins.result_type, "product_change")
        with self.assertRaises(UserError):
            ins.action_validate_result()
        ins.reason = "Colour is 83013025"
        ins.action_validate_result()
        new_lot = ins.conversion_ids.produce_line_ids.lot_id
        self.assertEqual(ins.conversion_ids.conversion_type, "product_change")
        self.assertEqual((new_lot.name, new_lot.product_id), (lot.name, self.product_a2))
        self.assertEqual((new_lot.mst_k3l, new_lot.mst_lot_warna), ("K3L:21-D-000736", "01"))
        self.assertAlmostEqual(self._qty(new_lot), 88.0)
        self.assertAlmostEqual(self._qty(lot), 0.0)
        self.assertIn("ganti_produk", self._events(new_lot))
        self.assertEqual(ins.alert_id.result_type, "product_change")
        if self.has_epc:
            self.assertEqual((lot.x_epc, new_lot.x_epc), (False, epc))

    def test_downgrade_whole_roll_moves_tag(self):
        """R-10, board 7 row 5: 95,10 -> 40,00 B Grade; the A lot is empty, so the tag goes to the B lot."""
        lot = self._roll(95.10)
        epc = self.has_epc and lot.x_epc
        ins = self._inspection(lot, 0.0, qty_down=40.0, product_result_id=self.product_b.id, reason="Defects")
        ins.action_validate_result()
        lot_b = self.env["stock.lot"].search([("name", "=", lot.name), ("product_id", "=", self.product_b.id)])
        self.assertEqual(lot_b.mst_item_a_id, self.product)
        self.assertAlmostEqual(self._qty(lot_b), 40.0)
        self.assertEqual(set(ins.conversion_ids.mapped("conversion_type")), {"downgrade", "qty_adjust"})
        if self.has_epc:
            self.assertEqual((lot.x_epc, lot_b.x_epc), (False, epc))

    def test_partial_downgrade_keeps_tag(self):
        """R-10: while the A roll still has stock, its tag stays on it."""
        lot = self._roll(100.0)
        ins = self._inspection(lot, 70.0, qty_down=30.0, product_result_id=self.product_b.id)
        ins.action_validate_result()
        self.assertAlmostEqual(self._qty(lot), 70.0)
        if self.has_epc:
            self.assertEqual(lot.x_epc, epc_v4(lot.name))

    def test_split_new_piece(self):
        """R-08, board 8: 97,20 -> 60,00 + 37,20; the new piece gets a new ID, EPC and the roll data."""
        lot = self._roll(97.20, mst_lot_warna="02", mst_pcs_vendor="0007", mst_k3l="K3L:21")
        ins = self._inspection(lot, 0.0, piece_ids=[(0, 0, {"qty": 60.0, "lot_warna": "19"}),
                                                    (0, 0, {"qty": 37.20, "lot_warna": "20"})])
        ins.action_validate_result()
        self.assertEqual((ins.result_type_done, ins.conversion_ids.conversion_type), ("split", "split"))
        piece = ins.piece_ids.new_lot_id
        self.assertTrue(piece.mst_is_roll_id)
        self.assertEqual(piece.mst_origin_lot_id, lot)
        self.assertEqual((piece.mst_pcs_vendor, piece.mst_k3l, piece.mst_lot_warna), ("0007", "K3L:21", "20"))
        self.assertEqual((self._qty(lot), lot.mst_lot_warna), (60.0, "19"))
        if self.has_epc:
            self.assertEqual(piece.x_epc, epc_v4(piece.name))

    def test_split_with_product_change_refused(self):
        """Board 9: to change part of a roll, split first."""
        lot = self._roll(90.0)
        ins = self._inspection(lot, 0.0, product_result_id=self.product_a2.id, reason="x",
                               piece_ids=[(0, 0, {"qty": 50.0}), (0, 0, {"qty": 40.0})])
        with self.assertRaises(UserError):
            ins.action_validate_result()

    def test_validate_rights(self):
        """R-05: only QC Koordinator and Group Leader validate."""
        user = self.env["res.users"].create({
            "name": "Inspector", "login": "qc_inspector_test",
            "groups_id": [(6, 0, [self.env.ref("stock.group_stock_user").id,
                                  self.env.ref("mst17_qc_roll.group_qc_inspector").id])]})
        ins = self._inspection(self._roll(10.0), 10.0)
        with self.assertRaises(AccessError):
            ins.with_user(user).action_validate_result()
        user.groups_id |= self.env.ref("mst17_qc_roll.group_qc_group_leader")
        self.assertTrue(user.has_group("mst17_qc_roll.group_qc_koordinator"))

    def test_receipt_roll_id_and_history(self):
        """R-01/R-02: after the start date a receipt lot is an ID Roll; receiving and sending to QC are logged."""
        self.env.company.mst_roll_id_start = "2020-01-01"
        receipt = self.env["stock.picking"].create({
            "picking_type_id": self.wh.in_type_id.id, "partner_id": self.env.user.partner_id.id,
            "location_id": self.env.ref("stock.stock_location_suppliers").id,
            "location_dest_id": self.wh.lot_stock_id.id,
            "move_ids": [(0, 0, {"name": "roll", "product_id": self.product.id, "product_uom_qty": 59.60,
                                 "product_uom": self.product.uom_id.id,
                                 "location_id": self.env.ref("stock.stock_location_suppliers").id,
                                 "location_dest_id": self.wh.lot_stock_id.id})]})
        receipt.action_confirm()
        receipt.move_ids.quantity = 59.60
        self.assertTrue(ROLL_ID.match(receipt.move_line_ids.lot_name or ""))
        receipt.move_ids.picked = True
        receipt.button_validate()
        lot = receipt.move_line_ids.lot_id
        self.assertTrue(lot.mst_is_roll_id)
        self.assertEqual(self._events(lot), ["masuk"])

        move = self.env["stock.move"].create({
            "name": "to QC", "product_id": self.product.id, "product_uom_qty": 59.60,
            "product_uom": self.product.uom_id.id,
            "location_id": self.wh.lot_stock_id.id, "location_dest_id": self.qc.id})
        move._action_confirm()
        move._action_assign()
        move.picked = True
        move._action_done()
        self.assertEqual(sorted(self._events(lot)), ["kirim_qc", "masuk"])

    def test_preview(self):
        """Board 7, last column: what Odoo will make."""
        lot = self._roll(108.54, mst_lot_warna="01")
        ins = self._inspection(lot, 105.0, lot_warna_result="19")
        self.assertEqual(ins.result_type, "mixed")
        self.assertEqual(ins.result_preview, "Lot Warna + Qty Correction MO, same lot")

    # ------------------------------------------------------------------ phase 2 and 3

    # ------------------------------------------------------------------ reserved rolls (FDD appendix C)
    def _reserve(self, lot, qty, dest=None):
        """Open transfer out of the QC location that has reserved this roll."""
        picking = self.env["stock.picking"].create({
            "picking_type_id": self.wh.int_type_id.id, "location_id": self.qc.id,
            "location_dest_id": (dest or self.l0500).id, "move_ids": [(0, 0, {
                "name": "back", "product_id": lot.product_id.id, "product_uom_qty": qty,
                "product_uom": lot.product_id.uom_id.id, "location_id": self.qc.id,
                "location_dest_id": (dest or self.l0500).id})]})
        picking.action_confirm()
        picking.action_assign()
        self.assertEqual(self._reserved(picking), {lot.name: qty})
        return picking

    def _reserved(self, picking):
        """{lot name: qty} of the transfer; also checks that the stock says the same."""
        lines = picking.move_line_ids
        for lot in lines.lot_id:
            quants = self.env["stock.quant"].search([("lot_id", "=", lot.id), ("location_id", "=", self.qc.id)])
            self.assertAlmostEqual(sum(quants.mapped("reserved_quantity")),
                                   sum(lines.filtered(lambda l: l.lot_id == lot).mapped("quantity")))
        return {line.lot_id.name: round(line.quantity, 2) for line in lines}

    def test_reserved_roll_qty_scrap_downgrade(self):
        """The transfer keeps what is left of the roll, and gets a note."""
        for vals in ({"reason": "Short"}, {"qty_scrap": 10}, {"qty_down": 10, "product_result_id": self.product_b.id}):
            lot = self._roll(50)
            picking = self._reserve(lot, 50)
            self._inspection(lot, 40, **vals).action_validate_result()
            self.assertEqual(self._reserved(picking), {lot.name: 40}, vals)
            self.assertEqual(picking.move_ids.state, "partially_available")
            self.assertIn("reserved 50", picking.message_ids[0].body)

    def test_reserved_roll_split(self):
        """The pieces take over the reservation: the roll first, then the new piece."""
        lot = self._roll(50)
        picking = self._reserve(lot, 50)
        ins = self._inspection(lot, 0, piece_ids=[(0, 0, {"qty": 20}), (0, 0, {"qty": 30})])
        ins.action_validate_result()
        piece = ins.piece_ids.new_lot_id
        self.assertEqual(self._reserved(picking), {lot.name: 30, piece.name: 20})
        self.assertEqual(picking.move_ids.state, "assigned")
        ins.action_cancel_result()
        self.assertEqual((self._reserved(picking), self._qty(lot), self._qty(piece)), ({lot.name: 50}, 50, 0))
        self.assertEqual((len(picking.move_line_ids), picking.move_ids.state), (1, "assigned"))

    def test_reserved_roll_partly(self):
        """Only what was reserved comes back, not the whole roll."""
        lot = self._roll(50)
        picking = self._reserve(lot, 20)
        self._inspection(lot, 40, qty_scrap=10).action_validate_result()
        self.assertEqual(self._reserved(picking), {lot.name: 20})
        self.assertFalse(picking.message_ids.filtered(lambda m: "QC changed" in (m.body or "")))

    def test_reserved_roll_product_change(self):
        """The transfer asks for the old product, so nothing can be reserved for it anymore."""
        lot = self._roll(50)
        picking = self._reserve(lot, 50)
        ins = self._inspection(lot, 50, product_result_id=self.product_a2.id, reason="Colour")
        ins.action_validate_result()
        self.assertFalse(picking.move_line_ids)
        self.assertEqual(picking.move_ids.state, "confirmed")
        self.assertIn("nothing", picking.message_ids[0].body)
        self.assertEqual(sum(self.env["stock.quant"].search([("lot_id", "=", lot.id)]).mapped("reserved_quantity")), 0)

    def test_reserved_old_roll(self):
        """An old roll goes on under its new lot name, also in the transfer."""
        lot = self._old_roll(80.93)
        picking = self._reserve(lot, 80.93)
        ins = self._inspection(lot, 80, lot_warna_result="04")
        ins.action_validate_result()
        self.assertEqual(self._reserved(picking), {"P02470.83013022.04.0001.08000": 80})
        ins.action_cancel_result()
        self.assertEqual(self._reserved(picking), {lot.name: 80})

    def test_reserved_roll_not_touched(self):
        """Pass and Lot Warna of an ID Roll make no document: the transfer line stays as it is."""
        lot = self._roll(50)
        picking = self._reserve(lot, 50)
        line = picking.move_line_ids
        self._inspection(lot, 50, lot_warna_result="19").action_validate_result()
        self.assertEqual((picking.move_line_ids, self._reserved(picking)), (line, {lot.name: 50}))

    def test_reserved_roll_refused_result(self):
        """A refused Validate leaves the reservation alone."""
        lot = self._roll(50)
        picking = self._reserve(lot, 50)
        with self.assertRaises(UserError):
            self._inspection(lot, 40).action_validate_result()  # reason missing
        self.assertEqual(self._reserved(picking), {lot.name: 50})

    def test_reserved_roll_koordinator_without_sales(self):
        """The Koordinator needs no rights on the customer delivery that reserved the roll."""
        lot = self._roll(50)
        picking = self._reserve(lot, 50)
        user = self._user("stock.group_stock_user", "mst17_qc_roll.group_qc_koordinator")
        self._inspection(lot, 40, qty_scrap=10).with_user(user).action_validate_result()
        self.assertEqual(self._reserved(picking), {lot.name: 40})

    def _user(self, *groups):
        return self.env["res.users"].create({
            "name": "QC test user", "login": "qc_test_%s" % len(self.env["res.users"].search([])),
            "groups_id": [(6, 0, [self.env.ref(g).id for g in groups])]})

    def _avco_roll(self, qty, price=10.0):
        """A roll of its own average cost product with real stock value (an adjustment is valued at the
        current average cost, so every roll gets a new product to keep the price per unit exact)."""
        categ = self.env["product.category"].create({"name": "AVCO QC", "property_cost_method": "average"})
        product = self.env["product.product"].create({
            "name": "AVCO fabric", "type": "product", "tracking": "lot", "categ_id": categ.id,
            "standard_price": price})
        lot = self.env["stock.lot"].create({
            "name": self.env["ir.sequence"].next_by_code("mst.roll.id"), "product_id": product.id})
        quant = self.env["stock.quant"].with_context(inventory_mode=True).create({
            "product_id": product.id, "location_id": self.qc.id, "lot_id": lot.id, "inventory_quantity": qty})
        quant.action_apply_inventory()
        return lot

    def _value(self, product):
        product.invalidate_recordset(["value_svl", "quantity_svl"])
        return round(product.value_svl, 2)

    def test_mass_lot_warna(self):
        """R-04 / T-01: one Lot Warna for many rolls; a roll waiting in QC takes it as result."""
        lot_a = self._roll(10.0, mst_lot_warna="01")
        lot_b = self._roll(20.0, mst_lot_warna="01")
        lot_c = self._roll(5.0)
        waiting = self._inspection(lot_b, 20.0)
        count = self.env["stock.lot"].mst_set_lot_warna([lot_a.name, lot_b.name, lot_c.name, lot_a.name], " 19 ")
        self.assertEqual(count, 3)
        self.assertEqual((lot_a.mst_lot_warna, lot_c.mst_lot_warna), ("19", "19"))
        history = lot_a.mst_history_ids.filtered(lambda h: h.event == "lot_warna")
        self.assertEqual((history.old_value, history.new_value), ("01", "19"))
        # The roll in QC changes only when the result is validated.
        self.assertEqual((lot_b.mst_lot_warna, waiting.lot_warna_result), ("01", "19"))
        waiting.action_validate_result()
        self.assertEqual(lot_b.mst_lot_warna, "19")
        self.assertFalse(waiting.conversion_ids)
        with self.assertRaises(UserError):
            self.env["stock.lot"].mst_set_lot_warna(["R99-999999"], "19")
        with self.assertRaises(UserError):
            self.env["stock.lot"].mst_set_lot_warna([lot_a.name], "  ")

    def test_mass_lot_warna_wizard_and_rights(self):
        lot_a, lot_b = self._roll(1.0), self._roll(2.0)
        wizard = self.env["mst.qc.lot.warna"].create({
            "lot_warna": "20", "roll_names": "%s\n%s;" % (lot_a.name, lot_b.name)})
        wizard.action_apply()
        self.assertEqual((lot_a.mst_lot_warna, lot_b.mst_lot_warna), ("20", "20"))
        stock_user = self._user("stock.group_stock_user")
        with self.assertRaises(AccessError):
            self.env["stock.lot"].with_user(stock_user).mst_set_lot_warna([lot_a.name], "21")

    def test_reprint_flag_and_labels(self):
        """R-13 / T-08: a label is out of date when qty, Lot Warna or product changed since it was printed."""
        lot_a = self._roll(30.0, mst_lot_warna="01")
        lot_b = self._roll(40.0, mst_lot_warna="01")
        self.assertTrue(lot_a.mst_need_reprint)  # no label yet
        (lot_a | lot_b).action_mst_mark_printed()
        self.assertFalse(lot_a.mst_need_reprint or lot_b.mst_need_reprint)
        self.assertIn("label", self._events(lot_a))
        # Lot Warna of one roll changes after the label was printed.
        self.env["stock.lot"].mst_set_lot_warna([lot_a.name], "19")
        self.assertTrue(lot_a.mst_need_reprint)
        self.assertFalse(lot_b.mst_need_reprint)
        transfer = self.env["stock.picking"].create({
            "picking_type_id": self.wh.int_type_id.id, "location_id": self.qc.id,
            "location_dest_id": self.l0500.id,
            "move_ids": [(0, 0, {"name": "to L0500", "product_id": self.product.id, "product_uom_qty": 70.0,
                                 "product_uom": self.product.uom_id.id, "location_id": self.qc.id,
                                 "location_dest_id": self.l0500.id})]})
        transfer.action_confirm()
        transfer.action_assign()
        self.assertEqual(transfer.move_line_ids.lot_id, lot_a | lot_b)
        shown = self.env["stock.lot"].search(transfer.action_mst_roll_labels()["domain"])
        self.assertEqual(shown, lot_a)  # only the roll that changed
        # A qty correction also asks for a new label, and printing clears it again.
        self._inspection(lot_b, 36.0, reason="Short").action_validate_result()
        self.assertTrue(lot_b.mst_need_reprint)
        lot_b.action_mst_mark_printed()
        self.assertFalse(lot_b.mst_need_reprint)

    def test_qty_correction_carry(self):
        """R-07 / T-02, Carry: the roll keeps its whole value, the price per unit changes."""
        lot = self._avco_roll(100.0, price=10.0)
        self.assertEqual(self._value(lot.product_id), 1000.0)
        self.env.company.mst_qty_adjust_valuation = "carry"
        self._inspection(lot, 80.0, reason="Short roll").action_validate_result()
        self.assertAlmostEqual(self._qty(lot), 80.0)
        self.assertEqual(self._value(lot.product_id), 1000.0)

    def test_qty_correction_tolerance(self):
        """R-07, Tolerance: within the tolerance the value carries; above it the difference is a loss."""
        self.env.company.mst_qty_adjust_valuation = "tolerance"
        small = self._avco_roll(100.0, price=10.0)
        self._inspection(small, 97.0).action_validate_result()  # 3% <= 5%
        self.assertEqual(self._value(small.product_id), 1000.0)
        big = self._avco_roll(100.0, price=10.0)
        self._inspection(big, 80.0, reason="Short roll").action_validate_result()  # 20% > 5%
        self.assertEqual(self._value(big.product_id), 800.0)  # 20 units lost at the old price (10)

    def test_cancel_result_data_and_qty(self):
        """R-16 / T-11: cancelling brings qty and Lot Warna back; the line can be validated again."""
        lot = self._roll(59.60, mst_lot_warna="01")
        ins = self._inspection(lot, 51.0, lot_warna_result="19", reason="Short roll")
        ins.action_validate_result()
        alert = ins.alert_id
        self.assertEqual((lot.mst_lot_warna, self._qty(lot)), ("19", 51.0))
        ins.action_cancel_result()
        self.assertEqual((ins.result_state, ins.result_type_done), ("draft", False))
        self.assertEqual((lot.mst_lot_warna, round(self._qty(lot), 2)), ("01", 59.60))
        self.assertFalse(ins.alert_id)
        self.assertEqual(alert.state, "cancelled")
        self.assertIn("batal", self._events(lot))
        ins.action_validate_result()
        self.assertEqual(ins.result_state, "validated")

    def test_cancel_result_scrap_and_rights(self):
        lot = self._roll(100.0)
        ins = self._inspection(lot, 70.0, qty_scrap=30.0)
        ins.action_validate_result()
        self.assertEqual(self._qty(lot), 70.0)
        user = self._user("stock.group_stock_user", "mst17_qc_roll.group_qc_inspector")
        with self.assertRaises(AccessError):
            ins.with_user(user).action_cancel_result()
        ins.action_cancel_result()
        self.assertEqual(self._qty(lot), 100.0)
        with self.assertRaises(UserError):
            ins.action_cancel_result()  # not validated anymore

    def test_cancel_split_returns_one_roll(self):
        lot = self._roll(97.20, mst_lot_warna="02")
        ins = self._inspection(lot, 0.0, piece_ids=[(0, 0, {"qty": 60.0, "lot_warna": "19"}),
                                                    (0, 0, {"qty": 37.20, "lot_warna": "20"})])
        ins.action_validate_result()
        piece = ins.piece_ids.new_lot_id
        ins.action_cancel_result()
        self.assertEqual((round(self._qty(lot), 2), self._qty(piece), lot.mst_lot_warna), (97.20, 0.0, "02"))
        self.assertFalse(ins.piece_ids.new_lot_id)

    def test_cancel_refused_when_roll_left_qc(self):
        lot = self._roll(50.0)
        ins = self._inspection(lot, 45.0, reason="Short")
        ins.action_validate_result()
        move = self.env["stock.move"].create({
            "name": "out of QC", "product_id": self.product.id, "product_uom_qty": 10.0,
            "product_uom": self.product.uom_id.id, "location_id": self.qc.id, "location_dest_id": self.l0500.id})
        move._action_confirm()
        move._action_assign()
        move.picked = True
        move._action_done()
        with self.assertRaises(UserError):
            ins.action_cancel_result()

    def test_difference_report(self):
        """R-15: one row per validated roll, the % of a group = total difference / total tested qty."""
        a, b = self._roll(100.0), self._roll(200.0)
        # No Qty Down given: the column stays empty (NULL) and the report must still show the difference.
        ins_a = self._inspection(a, 90.0, qty_scrap=5.0)  # difference 5 (5%, inside the tolerance)
        ins_b = self._inspection(b, 180.0, reason="Short")  # difference 20 (10%)
        draft_only = self._inspection(self._roll(10.0), 10.0)
        (ins_a | ins_b).action_validate_result()
        self.env.flush_all()
        Report = self.env["mst.qc.difference.report"]
        rows = Report.search([("inspection_id", "in", (ins_a | ins_b | draft_only).ids)], order="qty_test")
        self.assertEqual(len(rows), 2)  # a draft roll is not reported
        self.assertEqual((rows[0].qty_test, rows[0].qty_result, rows[0].qty_scrap, rows[0].qty_diff),
                         (100.0, 90.0, 5.0, 5.0))
        self.assertAlmostEqual(rows[1].diff_pct, 10.0)
        total = Report.read_group([("inspection_id", "in", (ins_a | ins_b).ids)],
                                  ["qty_test:sum", "qty_diff:sum", "diff_pct"], [])[0]
        self.assertEqual((total["qty_test"], total["qty_diff"]), (300.0, 25.0))
        self.assertAlmostEqual(total["diff_pct"], 25.0 / 300.0 * 100.0)
        finance = self._user("account.group_account_readonly")
        self.assertEqual(len(Report.with_user(finance).search([("inspection_id", "in", ins_a.ids)])), 1)
        with self.assertRaises(AccessError):
            Report.with_user(self._user("stock.group_stock_user")).search([])

    def test_defect_points_on_alert(self):
        lot = self._roll(50.0)
        ins = self._inspection(lot, 40.0, qty_scrap=10.0)
        ins.action_validate_result()
        self.assertTrue(ins.alert_id)
        self.assertEqual(ins.alert_id.defect_points, ins.akumulasi_poin)

    # ------------------------------------------------------------------ old lot names (before ID Roll)

    def _old_roll(self, qty, name="P02470.83013022.01.0001.08093", product=None):
        product = product or self.product
        lot = self.env["stock.lot"].create({"name": name, "product_id": product.id})
        self.env["stock.quant"]._update_available_quantity(product, self.qc, qty, lot_id=lot)
        return lot

    def _lot(self, name, product=None):
        return self.env["stock.lot"].search([("name", "=", name), ("product_id", "=", (product or self.product).id)])

    def test_old_name_rule(self):
        """Names as made by hand in the live Stock Conversions (SMO61207, SMO61212, SMO61045)."""
        lot = self._old_roll(80.93)
        self.assertEqual(lot._mst_new_name(56), "P02470.83013022.01.0001.05600")
        self.assertEqual(lot._mst_new_name(108.005, "19"), "P02470.83013022.19.0001.10801")
        self.assertEqual(lot._mst_new_name(40, product=self.product_b, downgrade=True),
                         "P02470.99999002.83013022.01.0001.04000")
        self.assertEqual(lot._mst_new_name(56, product=self.product_a2), "P02470.83013025.01.0001.05600")
        grade_b = self._old_roll(85, "P04464.99999002.83013022.01.0401.08500", self.product_b)
        self.assertEqual(grade_b._mst_new_name(85, product=self.product), "P04464.83013022.01.0401.08500")
        self.assertEqual(grade_b._mst_new_name(60, "02"), "P04464.99999002.83013022.02.0401.06000")
        for name in ("83013022.All", "P02470.083013022.01.0001.08093", "P02470.83013022.01.0001.80.93",
                     "P02470.83013022.01.588-B.03062"):
            self.assertIsNone(self.env["stock.lot"].new({"name": name, "product_id": self.product.id})._mst_new_name(10), name)
        self.assertIsNone(self._roll(10)._mst_new_name(5))

    def test_old_roll_data_from_name(self):
        lot = self._old_roll(80.93)
        order = self.env["purchase.order"].create({"partner_id": self.env.user.partner_id.id, "name": "P02470 (60.661)"})
        self._inspection(lot, 80.93)
        self.assertEqual((lot.mst_lot_warna, lot.mst_pcs_vendor, lot.mst_po_id), ("01", "0001", order))

    def test_old_roll_pass_keeps_lot(self):
        """Nothing changed: no new lot, also when the name shows another qty or the Lot Warna is typed as 1."""
        lot = self._old_roll(56)
        ins = self._inspection(lot, 56, lot_warna_result="1")
        self.assertEqual((ins.result_type, ins.result_preview), ("pass", "Nothing"))
        ins.action_validate_result()
        self.assertFalse(ins.conversion_ids)

    def test_old_roll_qty_and_lot_warna(self):
        lot = self._old_roll(80.93)
        if self.has_epc:
            lot.x_epc = "E" * 24
        ins = self._inspection(lot, 80.0, lot_warna_result="4")
        self.assertIn("P02470.83013022.04.0001.08000", ins.result_preview)
        ins.action_validate_result()
        new = self._lot("P02470.83013022.04.0001.08000")
        self.assertEqual((self._qty(lot), self._qty(new), new.mst_lot_warna, new.mst_origin_lot_id), (0, 80, "04", lot))
        self.assertEqual(lot.mst_lot_warna, "01")
        self.assertTrue({"nama_lot", "qty", "lot_warna"} <= set(self._events(new)))
        if self.has_epc:
            self.assertEqual((lot.x_epc, new.x_epc), (False, "E" * 24))
        ins.action_cancel_result()
        self.assertEqual((self._qty(lot), self._qty(new), ins.result_state), (80.93, 0, "draft"))
        ins.action_validate_result()  # the empty lot of the cancelled result is used again
        self.assertEqual(self._qty(new), 80)

    def test_old_roll_downgrade_and_scrap(self):
        lot = self._old_roll(100, "P02470.83013022.01.0001.10000")
        ins = self._inspection(lot, 60, qty_down=30, qty_scrap=10, product_result_id=self.product_b.id)
        ins.action_validate_result()
        lot_b = self._lot("P02470.99999002.83013022.01.0001.03000", self.product_b)
        self.assertEqual((self._qty(lot), self._qty(self._lot("P02470.83013022.01.0001.06000")), self._qty(lot_b)), (0, 60, 30))
        self.assertEqual(lot_b.mst_item_a_id, self.product)

    def test_old_roll_product_change(self):
        lot = self._old_roll(88, "P02470.83013022.01.0001.08800")
        self._inspection(lot, 88, product_result_id=self.product_a2.id, reason="Colour").action_validate_result()
        self.assertEqual(self._qty(self._lot("P02470.83013025.01.0001.08800", self.product_a2)), 88)

    def test_old_roll_split(self):
        lot = self._old_roll(152, "P03083.83013022.01.0015.15200")
        ins = self._inspection(lot, 0, piece_ids=[(0, 0, {"qty": 76}), (0, 0, {"qty": 76})])
        with self.assertRaises(UserError):  # both pieces would be .07600
            ins.action_validate_result()
        ins.piece_ids[0].qty = 50
        ins.piece_ids[1].write({"qty": 102, "lot_warna": "02"})
        ins.action_validate_result()
        self.assertEqual(set(ins.piece_ids.new_lot_id.mapped("name")),
                         {"P03083.83013022.01.0015.05000", "P03083.83013022.02.0015.10200"})
        self.assertEqual([self._qty(l) for l in (lot, *ins.piece_ids.new_lot_id)], [0, 50, 102])
        ins.action_cancel_result()
        self.assertEqual(self._qty(lot), 152)

    def test_old_roll_name_in_use(self):
        lot = self._old_roll(80.93)
        other = self._old_roll(56, "P02470.83013022.01.0001.05600")
        ins = self._inspection(lot, 56, reason="Short")
        with self.assertRaises(UserError):
            ins.action_validate_result()
        self.assertEqual(self._qty(other), 56)
        ins.lot_warna_result = "1.2"
        with self.assertRaises(UserError):
            ins.action_validate_result()

    def test_nonstandard_roll_keeps_name(self):
        lot = self._old_roll(170, "83013022.All")
        self._inspection(lot, 168, lot_warna_result="02").action_validate_result()
        self.assertEqual((self._qty(lot), lot.mst_lot_warna), (168, "02"))

    def test_mass_lot_warna_old_roll(self):
        """The Lot Warna is in the old name: only through a Roll Inspection."""
        lot = self._old_roll(80.93)
        with self.assertRaises(UserError):
            self.env["stock.lot"].mst_set_lot_warna([lot.name], "19")
        ins = self._inspection(lot, 80.93)
        self.env["stock.lot"].mst_set_lot_warna([lot.name], "19")
        self.assertEqual(ins.lot_warna_result, "19")
