"""MSU shrinkage: one row per PO + product, in yards. Rules: FDD Susut MSU, 10 Dec 2026."""
from collections import defaultdict

from odoo.addons.mst17_hakatex_shrinkage.models.shrinkage_calc import (
    GRADES, RECEIPT_STATUS, TOLERANCE, YARD, ShrinkageCalc, is_admin_note, is_receipt, move_grades, refs)

VENDOR_REF = "V00619"  # MSU, on the contact
A_GRADES = ("qty_a1", "qty_a0", "qty_as", "qty_a2")


def msu_greige(demand, total_demand, finish, total_finish, usage, fully_received):
    """Greige of one PO line in meters. usage = greige used for the whole PO."""
    if fully_received and total_finish:
        return finish / total_finish * usage
    return demand / total_demand * usage if total_demand else 0.0


def pct(part, total):
    return part / total * 100 if total > 0 else 0.0


class MsuCalc(ShrinkageCalc):

    def rows(self):
        self._load_lines()
        self._load_moves()
        self._load_demand()
        self._load_qc()
        self._load_manual_input()
        self.totals = {line.id: self._totals(line) for line in self.lines}
        self.order_demand, self.order_finish = defaultdict(float), defaultdict(float)
        for line in self.lines:
            self.order_demand[line.order_id.id] += self.demand[line.id]
            self.order_finish[line.order_id.id] += self.totals[line.id]["finish"]
        number, rows = defaultdict(int), []
        for line in self.lines:
            number[line.order_id.id] += 1
            rows.append(self._row(line, number[line.order_id.id]))
        return rows

    def _load_admin_returns(self):
        """An admin return of only some rolls cuts those rolls; the rest of the receipt stays."""
        super()._load_admin_returns()
        received, back = defaultdict(float), defaultdict(float)
        for move in self.moves:
            p = move.picking_id
            if is_receipt(p):
                received[p.name.upper(), move.product_id.id] += move.quantity
            elif is_admin_note(p):
                for name in refs(p.origin, "WH/IN/"):
                    back[name, move.product_id.id] += move.quantity if move.state == "done" else move.product_uom_qty
        self.partial = {key for key, qty in back.items() if TOLERANCE < qty < received[key] - TOLERANCE}
        if not self.partial:
            return
        self.admin_qty = defaultdict(float)
        for move in self.moves.filtered(lambda m: m.picking_id.id in self.admin):
            p, partial = move.picking_id, self._is_partial(move)
            if is_receipt(p):
                if partial:
                    self.admin_lots -= self._lots(move)
            elif is_admin_note(p) or not partial:
                if move.state == "done":
                    self.admin_qty[self.line_of[move.purchase_line_id.id]] += move.quantity
        for move in self.moves.filtered(lambda m: not is_receipt(m.picking_id) and is_admin_note(m.picking_id)):
            self.admin_lots |= self._lots(move)

    def _is_partial(self, move):
        p = move.picking_id
        names = [p.name.upper()] if is_receipt(p) else refs(p.origin, "WH/IN/")
        return any((name, move.product_id.id) in self.partial for name in names)

    def _lots(self, move):
        names = (ml.lot_id.name or ml.lot_name for ml in move.move_line_ids)
        return {name.strip().upper() for name in names if name}

    def _is_admin_move(self, move):
        return not self._is_partial(move) and super()._is_admin_move(move)

    def _yards(self, uom):
        """Yards in one unit; 1 for a unit that is not a length."""
        yard = self.env.ref("uom.product_uom_yard")
        return uom._compute_quantity(1.0, yard, round=False) if uom.category_id == yard.category_id else 1.0

    def _load_demand(self):
        """Demand of all lines of the product. A line added after goods went back repeats their demand: left out."""
        returned = {m.purchase_line_id.id for m in self.moves if m.state == "done" and m.location_dest_id.usage == "supplier"}
        self.demand, went_back = defaultdict(float), set()
        for line in self.all_lines.sorted("id"):
            first = self.line_of[line.id]
            if first not in went_back:
                self.demand[first] += line.product_qty * self._yards(line.product_uom)
            if line.id in returned:
                went_back.add(first)

    def _load_qc(self):
        """QC with a yard counter, from the WH/QCP transfer of the PO line itself."""
        line_of = {(m.picking_id.id, m.product_id.id): self.line_of[m.purchase_line_id.id]
                   for m in self.moves if "WH/QCP" in (m.picking_id.name or "")}
        self.qc = defaultdict(lambda: dict.fromkeys(("test", "counter", "pass", "down", "bs", "difference"), 0.0))
        Check = self.env["sh.quality.check.line"]
        domain = [("picking_id", "in", [picking for picking, _product in line_of]), ("yard_counter_qty", "!=", 0)]
        if "x_cancelled" in Check._fields:
            domain.append(("x_cancelled", "=", False))
        for q in Check.search(domain):
            line = line_of.get((q.picking_id.id, q.product_id.id))
            if not line or (q.lot_name or "").strip().upper() in self.admin_lots:
                continue
            total = self.qc[line]
            total["test"] += q.qty_to_test
            total["counter"] += q.yard_counter_qty
            total["pass"] += q.pass_qty
            total["down"] += q.down_qty
            total["bs"] += q.x_bs_qty if "x_bs_qty" in Check._fields else max(0.0, q.yard_counter_qty - q.pass_qty - q.down_qty)
            total["difference"] += q.difference_qty

    def _load_manual_input(self):
        self.usage, self.b_grade = defaultdict(float), defaultdict(float)
        for rec in self.env["mst.msu.greige.usage"].search([]):
            self.usage[rec.order_id.id] += rec.qty * (YARD if rec.uom == "y" else 1)
        for rec in self.env["mst.msu.greige.bgrade"].search([]):
            self.b_grade[rec.order_id.id, rec.product_id.id] += rec.qty

    def _totals(self, line):
        """Total A loses all returns, B and BS stay as received (R-05). Finish follows the returns and the QC result.
        A partial admin return is cut like the others, but is not a Qty Return."""
        received, returned, qc = self.received[line.id], self.returned[line.id], self.qc[line.id]
        factor = self._yards(received[0].product_uom if received else line.product_id.uom_id)
        qty = sum(m.quantity for m in received) - sum(m.quantity for m in returned)
        grades, no_origin = self._grades(line)
        check = "no_receipt"
        if received:
            check = "valid" if abs(qty - sum(grades.values())) <= TOLERANCE else "not_valid"
        if check == "not_valid":
            grades["qty_a0"] = qty - sum(v for g, v in grades.items() if g != "qty_a0")
        gross = dict.fromkeys(GRADES, 0.0)
        for move in received:
            for grade, value in move_grades(move).items():
                gross[grade] += value
        gross = {g: v * factor for g, v in gross.items()}
        qty_back = sum(m.quantity for m in returned) * factor
        qty_return = sum(m.quantity for m in returned if not is_admin_note(m.picking_id)) * factor
        b_greige = self.b_grade.get((line.order_id.id, line.product_id.id), 0.0)
        qc = {k: v * factor for k, v in qc.items()}
        return {
            "grades": {g: v * factor for g, v in grades.items()}, "qc": qc, "check": check, "received": qty * factor,
            "return": qty_return, "admin_return": self.admin_qty.get(line.id, 0.0) * factor, "no_origin": no_origin * factor,
            "a": sum(gross[g] for g in A_GRADES) - qty_back - b_greige, "b_greige": b_greige,
            "b": gross["qty_b0"], "bs": gross["qty_bs"],
            "finish": qty * factor - qc["test"] + qc["pass"] + qc["down"] + qc["bs"]}

    def _row(self, line, number):
        po, product, t = line.order_id, line.product_id, self.totals[line.id]
        usage = self.usage.get(po.id, 0.0)
        greige = msu_greige(self.demand[line.id], self.order_demand[po.id], t["finish"], self.order_finish[po.id],
                            usage, po.receipt_status == "full")
        moves = self.line_moves[line.id]
        first = moves[0].picking_id if moves else self.env["stock.picking"]
        remarks = []
        if not usage:
            remarks.append("Greige usage not filled in")
        if t["no_origin"]:
            remarks.append("Return without origin WH/IN: %s" % round(t["no_origin"], 2))
        return {
            "order_id": po.id, "date_order": po.date_order and po.date_order.date(), "partner_id": po.partner_id.id,
            "partner_ref": po.partner_id.ref, "line_no": number, "product_id": product.id,
            "tags": ", ".join(product.product_tag_ids.mapped("name")), "demand": self.demand[line.id],
            "greige_qty": greige, "greige_usage": usage,
            "reference": ", ".join(dict.fromkeys(m.picking_id.name for m in self.received[line.id])),
            "source_location": first.location_id.complete_name, "status": first.state, "date_done": first.date_done,
            "qty_a1": t["grades"]["qty_a1"], "qty_a": t["grades"]["qty_a0"] + t["grades"]["qty_as"],
            "qty_a2": t["grades"]["qty_a2"], "qty_b": t["grades"]["qty_b0"], "qty_bs": t["grades"]["qty_bs"],
            "qty_finish": t["received"], "qty_to_test": t["qc"]["test"], "yard_counter": t["qc"]["counter"],
            "qty_pass": t["qc"]["pass"], "qty_down": t["qc"]["down"], "qc_bs": t["qc"]["bs"],
            "difference": t["qc"]["difference"], "total_a": t["a"], "total_b_greige": t["b_greige"],
            "total_b_finish": t["b"], "total_bs": t["bs"], "total_finish": t["finish"],
            "loss_pct": pct(greige - t["finish"] * YARD, greige),
            "b_bs_makloon_pct": pct(t["b"] + t["bs"], t["finish"]),
            "b_bs_mst_pct": pct(t["b_greige"] + t["b"] + t["bs"], t["finish"]),
            "b_greige_pct": pct(t["b_greige"], t["finish"]),
            "remarks": ", ".join(remarks) or False, "qty_return": t["return"], "qty_admin_return": t["admin_return"],
            "grade_check": t["check"], "receipt_status": RECEIPT_STATUS.get(po.receipt_status, po.receipt_status)}
