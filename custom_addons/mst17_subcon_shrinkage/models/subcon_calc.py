"""Subcon shrinkage: one row per raw material of a subcontracting line, plus the old NANO POs. Rules: FDD Susut Subcon v2, 10 Dec 2026."""
import re
from collections import defaultdict

from odoo.addons.mst17_hakatex_shrinkage.models.shrinkage_calc import (
    GRADES, TOLERANCE, YARD, is_admin_note, is_receipt, move_grades, refs)

MSU_REF = "V00572"  # MSU as subcontractor: B+BS counts as MST fabric only for the listed services
HEAT_CUT = "heat cut"  # the roll is cut in two, so the raw material counts twice
QC_KEYS = ("test", "counter", "pass", "down", "scrap", "bs")


def part_of(grade):
    return {"qty_b0": "b", "qty_bs": "bs"}.get(grade, "a")


def subcon_totals(gross, back, qc, b_greige):
    """gross = received, back = returned; both split in a, b, bs. The first value is A before it is cut off at zero."""
    a = gross["a"] - back["a"] - qc["test"] + qc["pass"]
    b = max(0.0, gross["b"] - back["b"]) + qc["down"] - b_greige
    bs = max(0.0, gross["bs"] - back["bs"]) + qc["bs"]
    return a, {"a": max(0.0, a), "b": b, "bs": bs, "finish": round(max(0.0, a) + b_greige + b + bs, 2)}


def share_raw_material(used, finish):
    """Closed subcon: the total raw material stays, divided by finish. used = {row: qty}, finish = {row: line finish}.
    Rows of one line divide the part of their line in proportion to their own use."""
    lines, line_used, line_rows = {}, defaultdict(float), defaultdict(int)
    for row, qty in used.items():
        lines[row[0]] = finish[row]
        line_used[row[0]] += qty
        line_rows[row[0]] += 1
    total, total_finish = sum(used.values()), sum(lines.values())
    if total_finish <= 0:
        return used
    return {row: total * finish[row] / total_finish
            * (qty / line_used[row[0]] if line_used[row[0]] else 1 / line_rows[row[0]]) for row, qty in used.items()}


def pct(part, total):
    return part / total * 100 if total > 0 else 0.0


class SubconCalc:
    """An item is a subcontracting.line or a mst.subcon.nano record. All quantities are in yards."""

    def __init__(self, env):
        self.env = env(su=True)
        self.yard = self.env.ref("uom.product_uom_yard")

    def rows(self):
        self._load_items()
        self._load_receipts()
        self._load_returns()
        self._load_qc()
        self._load_manual_input()
        self.totals = {item: self._totals(item) for item in self.items}
        self._load_raw_material()
        rows, number = [], defaultdict(int)
        for line in self.lines:
            number[line.subcon_id] += 1
            for index, rm in enumerate(self.raw[line]):
                rows.append(self._subcon_row(line, rm, number[line.subcon_id], index == 0))
        return rows + [self._nano_row(nano) for nano in self.nanos]

    def _yards(self, uom):
        """Yards in one unit, 0 for a unit that is not a length."""
        return uom._compute_quantity(1.0, self.yard, round=False) if uom.category_id == self.yard.category_id else 0.0

    def _factor(self, uom):
        return self._yards(uom) or 1.0

    # ---- loading

    def _load_items(self):
        self.lines = self.env["subcontracting.line"].search([("subcon_id.state", "!=", "cancel")], order="subcon_id, id").filtered(
            lambda l: "cancel" not in (l.vendor_state.name or "").lower())
        self.nanos = self.env["mst.subcon.nano"].search([])
        self.items = [*self.lines, *self.nanos]
        self.raw = defaultdict(list)
        for rm in self.env["subcontracting.raw.material"].search([("subcon_line_id", "in", self.lines.ids)], order="id"):
            self.raw[rm.subcon_line_id].append(rm)

        PurchaseLine = self.env["purchase.order.line"]
        self.item_of, self.by_name = {}, defaultdict(dict)  # by_name: SUB or PO number -> {product: item}
        for line in self.lines:
            self.by_name[(line.subcon_id.name or "").upper()].setdefault(line.product_id, line)
        found = PurchaseLine.search([("subcontracting_line_id", "in", self.lines.ids), ("state", "!=", "cancel")])
        for pol in found.filtered(lambda l: l.product_id == l.subcontracting_line_id.product_id):
            self._link(pol, pol.subcontracting_line_id)
        for nano in self.nanos:
            for pol in nano.order_id.order_line.filtered(lambda l: l.product_id == nano.product_id):
                self._link(pol, nano)

    def _link(self, pol, item):
        self.item_of[pol.id] = item
        words = (pol.order_id.name or "").upper().split()  # "P04379 (PP10573)"
        if words:
            self.by_name[words[0]].setdefault(pol.product_id, item)

    def _load_receipts(self):
        moves = self.env["stock.move"].search([("purchase_line_id", "in", list(self.item_of)), ("state", "!=", "cancel")], order="id")
        self.received, self.receipts, self.qc_item = defaultdict(list), defaultdict(list), {}
        for move in moves:
            item, picking = self.item_of[move.purchase_line_id.id], move.picking_id
            if "WH/QCP" in (picking.name or ""):
                self.qc_item[picking.id, move.product_id.id] = item
            elif is_receipt(picking) and move.state == "done" and move.location_id.usage == "supplier":
                self.received[item].append(move)
                self.receipts[picking.name.upper(), move.product_id].append(move)

    def _load_returns(self):
        """Returns to a subcontractor have no PO line: they are found through the numbers in the origin, then in the note."""
        pickings = self.env["stock.picking"].search(
            [("state", "!=", "cancel"), "|", ("name", "ilike", "/RTN/"), ("origin", "ilike", "Return of")], order="id")
        noted = defaultdict(list)  # return number -> receipts that name it in their note
        for name, _product in self.receipts:
            for ref in refs(str(self.receipts[name, _product][0].picking_id.note or ""), "WH/RTN/", "WH/OUT/"):
                noted[ref].append(name)
        self.returned, self.paper, went_back = defaultdict(list), defaultdict(list), {}
        for p in pickings:
            names = refs(p.origin, "WH/IN/") or refs(str(p.note or ""), "WH/IN/") or noted[(p.name or "").upper()]
            words = re.findall(r"\w+", (p.origin or "").upper())
            for move in p.move_ids.filtered(lambda m: m.state != "cancel" and m.location_dest_id.usage == "supplier"):
                product = move.product_id
                origin = [n for n in names if (n, product) in self.receipts]
                if origin:
                    item = self.item_of[self.receipts[origin[0], product][0].purchase_line_id.id]
                else:
                    item = next((self.by_name[w][product] for w in words if product in self.by_name.get(w, ())), None)
                if not item:
                    continue
                went_back[p.name.upper(), product] = item
                if is_admin_note(p):
                    self.paper[item].append((move, origin))
                elif move.state == "done":
                    self.returned[item].append((move, origin))
        for p in pickings.filtered(lambda p: is_receipt(p) and p.state == "done"):  # came back on 'Return of WH/RTN/...'
            for move in p.move_ids.filtered(lambda m: m.state == "done" and m.location_id.usage == "supplier"):
                item = next((went_back[n, move.product_id] for n in refs(p.origin, "WH/RTN/", "WH/OUT/")
                             if (n, move.product_id) in went_back), None)
                if item and move.purchase_line_id.id not in self.item_of:
                    self.received[item].append(move)
                    self.receipts[p.name.upper(), move.product_id].append(move)
        self._load_admin_returns()

    def _load_admin_returns(self):
        """'RETUR ADMIN' is only on paper. A receipt that went back whole is left out, also before the return is done.
        A return of a part cuts that part."""
        self.admin_qty, self.admin_lots, dropped = defaultdict(float), set(), set()
        self.cuts = defaultdict(list)
        for item, papers in self.paper.items():
            back = defaultdict(float)
            for move, origin in papers:
                for name in origin:
                    back[name, move.product_id] += move.quantity if move.state == "done" else move.product_uom_qty
            whole = {key for key, qty in back.items() if qty >= sum(m.quantity for m in self.receipts[key]) - TOLERANCE}
            dropped |= whole
            for move, origin in papers:
                if move.state == "done":
                    self.admin_qty[item] += move.quantity * self._factor(move.product_uom)
                    if not any((name, move.product_id) in whole for name in origin):
                        self.cuts[item].append((move, origin))
        papers = {(name, move.product_id) for moves in self.paper.values() for move, origin in moves for name in origin}
        dropped |= {key for key, moves in self.receipts.items() if key not in papers and is_admin_note(moves[0].picking_id)}
        for key in dropped:
            for move in self.receipts.pop(key):
                item = next(i for i, moves in self.received.items() if move in moves)
                self.received[item].remove(move)
                self.admin_lots |= {(ml.lot_id.name or ml.lot_name or "").strip().upper() for ml in move.move_line_ids}
        self.admin_lots.discard("")
        for item, moves in self.returned.items():
            self.returned[item] = [(m, origin) for m, origin in moves if not any((n, m.product_id) in dropped for n in origin)]

    def _load_qc(self):
        """QC with a yard counter: WH/QCP of the PO line. A lot without WH/QCP uses its other transfers (INT),
        found through the PO number at the start of the lot name, then the origin of the transfer."""
        self.qc = defaultdict(lambda: dict.fromkeys(QC_KEYS, 0.0))
        Check = self.env["sh.quality.check.line"]
        base = [("yard_counter_qty", "!=", 0)] + ([("x_cancelled", "=", False)] if "x_cancelled" in Check._fields else [])
        lots, qcp = set(), Check.search(base + [("picking_id", "in", [picking for picking, _product in self.qc_item])])
        for q in qcp:
            lot = (q.lot_name or "").strip().upper()
            lots.add(lot)
            self._add_qc(self.qc_item.get((q.picking_id.id, q.product_id.id)), lot, q)
        products = {item.product_id.id for item in self.items}
        for q in Check.search(base + [("product_id", "in", list(products)), ("picking_id.name", "not ilike", "WH/QCP")]):
            lot = (q.lot_name or "").strip().upper()
            if lot and lot in lots:
                continue
            words = [lot.split(".")[0]] + re.findall(r"\w+", (q.picking_id.origin or "").upper())
            self._add_qc(next((self.by_name[w][q.product_id] for w in words if q.product_id in self.by_name.get(w, ())), None), lot, q)

    def _add_qc(self, item, lot, q):
        if not item or lot in self.admin_lots:
            return
        total, factor = self.qc[item], self._factor(self._uom(item))
        bs = q.x_bs_qty if "x_bs_qty" in q._fields else max(0.0, q.yard_counter_qty - q.pass_qty - q.down_qty)
        scrap = q.scrap_qty if "scrap_qty" in q._fields else 0.0
        for key, qty in zip(QC_KEYS, (q.qty_to_test, q.yard_counter_qty, q.pass_qty, q.down_qty, scrap, bs)):
            total[key] += qty * factor

    def _uom(self, item):
        moves = self.received[item]
        return moves[0].product_uom if moves else item.product_id.uom_id

    def _load_manual_input(self):
        self.b_grade = defaultdict(float)
        for rec in self.env["mst.subcon.greige.bgrade"].search([]):
            line = self.by_name[(rec.subcon_id.name or "").upper()].get(rec.product_id)
            self.b_grade[line] += rec.qty
        self.fees = defaultdict(lambda: self.env["product.product"])
        for fee in self.env["subcontracting.fee"].search([("subcon_line_id", "in", self.lines.ids)], order="id"):
            self.fees[fee.subcon_line_id] |= fee.product_id
        self.mst_services = self.env["mst.subcon.service"].search([]).product_id

    # ---- one item

    def _totals(self, item):
        gross, raw, by_receipt, receipt = dict.fromkeys(GRADES, 0.0), 0.0, {}, 0.0
        for move in self.received[item]:
            factor = self._factor(move.product_uom)
            receipt += move.quantity * factor
            raw += sum(move[g] or 0.0 for g in GRADES) * factor
            origin = by_receipt.setdefault(move.picking_id.name.upper(), dict.fromkeys(("a", "b", "bs"), 0.0))
            for grade, qty in move_grades(move).items():
                gross[grade] += qty * factor
                origin[part_of(grade)] += qty * factor
        back, no_origin = dict.fromkeys(("a", "b", "bs"), 0.0), 0.0
        for move, names in self.returned[item] + self.cuts[item]:
            qty = move.quantity * self._factor(move.product_uom)
            source = {part: sum(by_receipt[n][part] for n in names if n in by_receipt) for part in back}
            total = sum(source.values())
            if total > 0:
                for part in back:
                    back[part] += qty * source[part] / total
            else:
                back["a"] += qty
                no_origin += qty
        parts = dict.fromkeys(("a", "b", "bs"), 0.0)
        for grade, qty in gross.items():
            parts[part_of(grade)] += qty
        qc, b_greige = self.qc[item], self.b_grade.get(item, 0.0)
        a, total = subcon_totals(parts, back, qc, b_greige)
        inspected = qc["pass"] + qc["down"] + qc["bs"]
        notes = []
        if a < -TOLERANCE:
            notes.append("A is negative: %s" % round(a, 2))
        if inspected > receipt + 1:
            notes.append("QC is more than the receipt")
        if qc["test"] and abs(qc["counter"] / qc["test"] - YARD) < 0.012:  # SUB0023
            notes.append("Yard Counter looks like meters")
        if no_origin:
            notes.append("Return without origin WH/IN: %s" % round(no_origin, 2))
        return {
            **total, "b_greige": b_greige, "gross": gross, "receipt": receipt, "notes": notes, "inspected": inspected,
            "return": sum(m.quantity * self._factor(m.product_uom) for m, _names in self.returned[item]),
            "check": "no_receipt" if not self.received[item] else "valid" if abs(receipt - raw) <= TOLERANCE else "not_valid"}

    def _load_raw_material(self):
        """Raw material in yards per row. Not a length (bale): no conversion, so no % loss."""
        self.heat = {line: 2 if any(HEAT_CUT in (p.name or "").lower() for p in self.fees[line]) else 1 for line in self.lines}
        self.used, self.scale = {}, {}
        by_subcon = defaultdict(list)
        for line in self.lines:
            by_subcon[line.subcon_id].append(line)
        for lines in by_subcon.values():
            rows = {(line, rm): rm.quantity_used * self._yards(rm.uom_id) * self.heat[line] for line in lines for rm in self.raw[line]}
            closed = all((line.vendor_state.name or "").strip().lower() == "closed" for line in lines)
            shared = rows
            if closed and all(self._yards(rm.uom_id) for _line, rm in rows):
                shared = share_raw_material(rows, {row: self.totals[row[0]]["finish"] for row in rows})
            self.used.update(shared)

    # ---- one row

    def _common(self, item):
        t, qc = self.totals[item], self.qc[item]
        receipts = self.received[item]
        orders = [m.purchase_line_id.order_id for m in receipts if m.purchase_line_id]
        dates = [m.picking_id.date_done for m in receipts if m.picking_id.date_done]
        g = t["gross"]
        return {
            "last_receipt_date": max(dates) if dates else False, "receipt_qty": t["receipt"],
            "difference": qc["test"] - qc["counter"], "inspected": t["inspected"], "qty_pass": qc["pass"], "qty_down": qc["down"],
            "qty_scrap": qc["scrap"], "qc_bs": qc["bs"], "qty_a1": g["qty_a1"], "qty_a0": g["qty_a0"], "qty_as": g["qty_as"],
            "qty_a2": g["qty_a2"], "qty_b": g["qty_b0"], "qty_bs": g["qty_bs"], "total_a": t["a"], "total_b_greige": t["b_greige"],
            "total_b_finish": t["b"], "total_bs": t["bs"], "total_finish": t["finish"],
            "b_greige_pct": pct(t["b_greige"], t["finish"]), "qty_return": t["return"], "qty_admin_return": self.admin_qty[item],
            "partner_ref": ", ".join(dict.fromkeys(o.partner_ref for o in orders if o.partner_ref)) or False,
            "purchase_names": ", ".join(dict.fromkeys(o.name for o in orders)) or False}

    def _subcon_row(self, line, rm, number, first):
        """The figures of the line are on its first raw material only, so the totals of the list are right."""
        t, subcon, fees = self.totals[line], line.subcon_id, self.fees[line]
        fg, rm_yard = self._factor(line.uom_id), self._yards(rm.uom_id)
        used, heat = self.used[line, rm], self.heat[line]
        rm_qty = used / rm_yard / heat if rm_yard else rm.quantity_used
        ordered = sum(m.quantity for m in self.received[line] if m.purchase_line_id)
        vals = {
            "raw_material_id": rm.id, "nano_id": False, "source": subcon.name, "partner_id": subcon.vendor_id.id,
            "order_date": subcon.order_date, "line_no": number, "product_id": line.product_id.id, "fg_uom_id": line.uom_id.id,
            "status": line.vendor_state.name, "rm_product_id": rm.product_id.id, "quantity": rm.quantity, "rm_uom_id": rm.uom_id.id,
            "rm_qty": rm_qty, "rm_qty_fg": used / fg, "services": ", ".join(fees.mapped("name")) or False,
            "released_qty": rm_qty * ordered / line.quantity_produced if line.quantity_produced else 0.0,
            "remarks": line.remarks, "grade_check": t["check"]}
        if not first:
            return {**dict.fromkeys(LINE_VALUES, 0.0), **vals, "last_receipt_date": False, "partner_ref": False,
                    "purchase_names": False, "check_note": "Next raw material of the same line"}
        is_msu, mst = subcon.vendor_id.ref == MSU_REF, bool(fees & self.mst_services)
        line_used, notes = sum(self.used[line, other] for other in self.raw[line]), list(t["notes"])
        convertible = all(self._yards(other.uom_id) for other in self.raw[line])
        if not convertible:
            notes.append("Raw material is not in m or y: no % loss")
        b_bs = t["b"] + t["bs"]
        return {
            **vals, **self._common(line), "fg_qty": line.quantity, "produced_qty": line.quantity_produced,
            "loss_pct": pct(line_used - t["finish"], line_used) if convertible else 0.0,
            "b_bs_makloon_pct": 0.0 if is_msu and mst else pct(b_bs, t["finish"]),
            "b_bs_mst_pct": 0.0 if is_msu and not mst else pct(t["b_greige"] + b_bs, t["finish"]),
            "check_note": ", ".join(notes) or False}

    def _nano_row(self, nano):
        t, order = self.totals[nano], nano.order_id
        used, b_bs = nano.rm_qty / YARD, t["b"] + t["bs"]
        meter = self.env.ref("uom.product_uom_meter")
        return {
            "raw_material_id": False, "nano_id": nano.id, "source": order.name, "partner_id": order.partner_id.id,
            "order_date": order.date_order and order.date_order.date(), "line_no": 1, "product_id": nano.product_id.id,
            "fg_uom_id": self.yard.id, "status": False, "rm_product_id": nano.rm_product_id.id, "quantity": nano.rm_qty,
            "rm_uom_id": meter.id, "rm_qty": nano.rm_qty, "rm_qty_fg": used, "released_qty": 0.0, "services": False,
            "remarks": nano.buyer and "Buyer: %s" % nano.buyer, "grade_check": t["check"], **self._common(nano),
            "fg_qty": nano.fg_qty, "produced_qty": t["receipt"], "loss_pct": pct(used - t["finish"], used),
            "b_bs_makloon_pct": pct(b_bs, t["finish"]), "b_bs_mst_pct": pct(t["b_greige"] + b_bs, t["finish"]),
            "check_note": ", ".join(t["notes"]) or False}


LINE_VALUES = (
    "fg_qty", "produced_qty", "receipt_qty", "difference", "inspected", "qty_pass", "qty_down", "qty_scrap", "qc_bs", "qty_a1",
    "qty_a0", "qty_as", "qty_a2", "qty_b", "qty_bs", "total_a", "total_b_greige", "total_b_finish", "total_bs", "total_finish",
    "loss_pct", "b_bs_makloon_pct", "b_bs_mst_pct", "b_greige_pct", "qty_return", "qty_admin_return")
