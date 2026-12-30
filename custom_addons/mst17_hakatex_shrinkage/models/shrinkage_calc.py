"""Hakatex shrinkage: one row per PO + product. Rules: FDD Susut Hakatex v4, 10 Dec 2026."""
import re
from collections import defaultdict

YARD = 0.9144
TOLERANCE = 0.005
GRADES = ('qty_a1', 'qty_a0', 'qty_as', 'qty_a2', 'qty_b0', 'qty_bs')
RECEIPT_STATUS = {'pending': 'Not Received', 'partial': 'Partially Received', 'full': 'Fully Received'}


def refs(text, *prefixes):
    """Transfer numbers in a text, e.g. WH/IN/00012."""
    text = (text or '').upper()
    return list(dict.fromkeys(ref for prefix in prefixes for ref in re.findall(re.escape(prefix) + r'[\w\-/]+', text)))


def is_admin_note(picking):
    # str(): on Markup, replace() escapes '&nbsp;' and never finds it
    text = re.sub(r'<[^>]*(>|$)', '', str(picking.note or '').replace('&nbsp;', ''))
    return 'RETURADMIN' in re.sub(r'\s', '', text).upper()


def is_receipt(picking):
    return 'WH/IN' in (picking.name or '').upper()


def move_lots(move):
    names = (ml.lot_id.name or ml.lot_name for ml in move.move_line_ids)
    return {name.strip().upper() for name in names if name}


def product_info(product):
    return {'id': product.id, 'name': (product.display_name or '').strip().lower(),
            'tags': [t for t in ((tag.name or '').strip().lower() for tag in product.product_tag_ids) if t]}


def is_match(a, b):
    """Same product, or one name / tag contained in the other."""
    if a['id'] == b['id'] or (a['name'] and b['name'] and (a['name'] in b['name'] or b['name'] in a['name'])):
        return True
    return any(s in t or t in s for s in a['tags'] for t in b['tags']) \
        or any(t in a['name'] for t in b['tags']) or any(t in b['name'] for t in a['tags'])


def move_grades(move):
    """Grades of a receipt; when they do not add up to the quantity, A = quantity - other grades."""
    grades = {g: move[g] or 0.0 for g in GRADES}
    if abs(move.quantity - sum(grades.values())) > TOLERANCE:
        grades['qty_a0'] = move.quantity - sum(v for g, v in grades.items() if g != 'qty_a0')
    return grades


class ShrinkageCalc:

    def __init__(self, env, orders):
        self.env = env(su=True)
        self.orders = orders.sudo()

    def rows(self):
        self._load_lines()
        self._load_moves()
        self._load_qc()
        self._load_manual_input()
        self._load_greige()
        self._load_returns()
        number, shown, rows = defaultdict(int), set(), []
        for line in self.lines:
            number[line.order_id.id] += 1
            # Greige sent and invoices belong to the group: only on its first line, so the column can be added up.
            group = self.group_of[line.id]
            rows.append(self._row(line, number[line.order_id.id], group not in shown))
            shown.add(group)
        return rows

    # ---- loading

    def _load_lines(self):
        """Lines with the same PO + product count as one: the first line, with its own demand."""
        self.all_lines = self.env['purchase.order.line'].search(
            [('order_id', 'in', self.orders.ids), ('display_type', '=', False), ('product_id', '!=', False), ('state', '!=', 'cancel')],
            order='order_id, sequence, id')
        first = {}
        for line in self.all_lines.sorted('id'):
            first.setdefault((line.order_id.id, line.product_id.id), line.id)
        self.line_of = {l.id: first[l.order_id.id, l.product_id.id] for l in self.all_lines}
        self.lines = self.all_lines.filtered(lambda l: self.line_of[l.id] == l.id)
        self.order_demand = defaultdict(float)
        for line in self.lines:
            self.order_demand[line.order_id.id] += line.product_qty

    def _load_moves(self):
        self.moves = self.env['stock.move'].search(
            [('purchase_line_id', 'in', self.all_lines.ids), ('state', '!=', 'cancel')], order='id')
        self._load_admin_returns()
        self.line_moves, self.received, self.returned = defaultdict(list), defaultdict(list), defaultdict(list)
        for move in self.moves:
            incoming = move.picking_code == 'incoming' and move.location_id.usage == 'supplier'
            outgoing = move.location_dest_id.usage == 'supplier'
            if not (incoming or outgoing) or self._is_admin_move(move):
                continue
            line = self.line_of[move.purchase_line_id.id]
            self.line_moves[line].append(move)
            if incoming and move.picking_id.state == 'done':
                self.received[line].append(move)
            elif outgoing and move.state == 'done':
                self.returned[line].append(move)

    def _load_admin_returns(self):
        """'RETUR ADMIN' in the note: paper returns. The return, its receipt and the other returns of that receipt are left out.
        When only some rolls of a product went back, those rolls are cut and the rest of the receipt stays."""
        pickings = self.moves.picking_id
        receipts, self.admin = set(), set()
        for p in pickings.filtered(is_admin_note):
            self.admin.add(p.id)
            receipts.update(refs(p.origin, 'WH/IN/'))
            if is_receipt(p):
                receipts.add(p.name.upper())
        for p in pickings:
            if (p.name or '').upper() in receipts or receipts.intersection(refs(p.origin, 'WH/IN/')):
                self.admin.add(p.id)
        admin_moves = self.moves.filtered(lambda m: m.picking_id.id in self.admin)
        self.admin_products, received, back = defaultdict(set), defaultdict(float), defaultdict(float)
        for move in admin_moves:
            p, product = move.picking_id, move.product_id.id
            if is_receipt(p):
                received[p.name.upper(), product] += move.quantity
                continue
            for name in refs(p.origin, 'WH/IN/'):
                self.admin_products[name].add(product)
                if is_admin_note(p):
                    back[name, product] += move.quantity if move.state == 'done' else move.product_uom_qty
        self.partial = {key for key, qty in back.items() if TOLERANCE < qty < received[key] - TOLERANCE}
        self.admin_qty, self.admin_lots = defaultdict(float), set()
        for move in admin_moves:
            if is_receipt(move.picking_id):
                if self._is_admin_move(move):
                    self.admin_lots |= move_lots(move)
            elif is_admin_note(move.picking_id) or not self._is_partial(move):
                if move.state == 'done':
                    self.admin_qty[self.line_of[move.purchase_line_id.id]] += move.quantity
                if self._is_partial(move):
                    self.admin_lots |= move_lots(move)

    def _is_partial(self, move):
        p = move.picking_id
        names = [p.name.upper()] if is_receipt(p) else refs(p.origin, 'WH/IN/')
        return any((name, move.product_id.id) in self.partial for name in names)

    def _is_admin_move(self, move):
        p = move.picking_id
        if p.id not in self.admin or self._is_partial(move):
            return False
        products = is_receipt(p) and self.admin_products.get(p.name.upper())
        return not products or move.product_id.id in products

    def _load_went_back(self):
        self.went_back = {}  # (product, lot): last date the roll went back to the vendor
        for move in self.moves:
            if move.state == 'done' and move.location_dest_id.usage == 'supplier':
                for lot in move_lots(move):
                    key, date = (move.product_id.id, lot), move.picking_id.date_done or move.date
                    self.went_back[key] = max(date, self.went_back.get(key, date))

    def _is_returned_qc(self, q):
        """QC done before the roll went back to the vendor is left out; QC after it came in again counts."""
        lot = (q.lot_name or '').strip().upper()
        back = self.went_back.get((q.product_id.id, lot))
        return (q.picking_id.date_done or q.create_date) <= back if back else lot in self.admin_lots

    def _load_qc(self):
        """QC per product, only from WH/QCP and with a yard counter. Shared by all PO lines of the product."""
        self._load_went_back()
        self.qc = defaultdict(lambda: dict.fromkeys(('test', 'counter', 'pass', 'down', 'bs', 'difference'), 0.0))
        Check = self.env['sh.quality.check.line']
        for q in Check.search([('product_id', 'in', self.lines.product_id.ids), ('picking_id.name', 'ilike', 'WH/QCP'),
                               ('yard_counter_qty', '!=', 0)]):
            if self._is_returned_qc(q):
                continue
            total = self.qc[q.product_id.id]
            total['test'] += q.qty_to_test
            total['counter'] += q.yard_counter_qty
            total['pass'] += q.pass_qty
            total['down'] += q.down_qty
            total['bs'] += q.x_bs_qty if 'x_bs_qty' in Check._fields else max(0.0, q.yard_counter_qty - q.pass_qty - q.down_qty)
            total['difference'] += q.difference_qty
        self.qc_shared = defaultdict(int)
        for line in self.lines:
            self.qc_shared[line.product_id.id] += 1

    def _load_manual_input(self):
        order_id = {po.name.strip().upper(): po.id for po in self.orders}
        self.b_grade, self.manual_greige = defaultdict(float), defaultdict(float)
        for rec in self.env['x_greige_bgrade'].search([]):
            self.b_grade[order_id.get(rec._x_po_number().upper()), rec.x_product_id.id] += rec.x_qty
        for rec in self.env['x_greige_manual'].search([]):
            self.manual_greige[order_id.get(rec._x_po_number().upper())] += rec.x_qty

    def _load_greige(self):
        """Lines with the same incoterm location (greige transfer numbers) and a matching product share the greige sent."""
        info = {p.id: product_info(p) for p in self.lines.product_id}
        groups = []  # [incoterm, [line, ...]]
        for line in self.lines:
            place = (line.order_id.incoterm_location or '').strip().lower()
            linked = [g for g in groups if g[0] == place
                      and any(is_match(info[line.product_id.id], info[other.product_id.id]) for other in g[1])]
            groups = [g for g in groups if g not in linked]
            groups.append([place, [other for g in linked for other in g[1]] + [line]])

        names = {po.id: refs(po.incoterm_location, 'WH/OUT/', 'WH/IN/') for po in self.orders}
        Picking = self.env['stock.picking']
        pickings = Picking.union(*(Picking.search([('name', 'ilike', n)]) for n in {n for found in names.values() for n in found}))
        moves = self.env['stock.move'].search([('picking_id', 'in', pickings.ids), ('state', '!=', 'cancel')], order='id')
        info.update((p.id, product_info(p)) for p in moves.product_id if p.id not in info)

        self.group_of, self.greige = {}, {}
        for index, (_place, lines) in enumerate(groups):
            self.group_of.update((line.id, index) for line in lines)
            wanted = {n.lower() for line in lines for n in names[line.order_id.id]}
            found = moves.filtered(lambda m: any(n in m.picking_id.name.lower() or m.picking_id.name.lower() in n for n in wanted))
            products = [info[line.product_id.id] for line in lines]
            found = found.filtered(lambda m: any(is_match(p, info[m.product_id.id]) for p in products)) or found
            invoices = found.picking_id.sale_id.order_line.invoice_lines.move_id
            self.greige[index] = {
                'demand': sum(line.product_qty for line in lines),
                'qty': sum(m.quantity * (YARD if (m.product_uom.name or '').lower() in ('y', 'yd', 'yds', 'yard', 'yards') else 1) for m in found),
                'uom': found[:1].product_uom.name,
                'invoices': invoices.filtered(lambda i: i.move_type == 'out_invoice' and i.state != 'cancel').mapped('name')}

    def _load_returns(self):
        """Done returns (WH/RTN or 'Return of ...'), linked to a PO through the PO or receipt number in the origin."""
        names = set(self.orders.mapped('name'))
        receipt_orders = defaultdict(set)
        for move in self.moves:
            if is_receipt(move.picking_id):
                receipt_orders[move.picking_id.name.upper()].add(move.purchase_line_id.order_id.name)
        self.return_qty = defaultdict(float)
        products = self.lines.product_id
        for p in self.env['stock.picking'].search([('state', '=', 'done'), '|', ('name', 'ilike', '/RTN/'), ('origin', 'ilike', 'Return of')]):
            if is_admin_note(p):
                continue
            found = names.intersection(re.findall(r'[^\W_]+', (p.origin or '').upper()))
            for name in refs(p.origin, 'WH/IN/'):
                found |= receipt_orders.get(name, set())
            for move in p.move_ids if found else ():
                if move.state == 'done' and move.product_id in products:
                    for name in found:
                        self.return_qty[name, move.product_id.id] += move.quantity

    # ---- one row

    def _grades(self, line):
        """Received per grade minus returns. A return without grades follows the grades of its receipt, else grade A."""
        total, by_receipt, no_origin = dict.fromkeys(GRADES, 0.0), {}, 0.0
        for move in self.received[line.id]:
            receipt = by_receipt.setdefault((move.picking_id.name or '').upper(), dict.fromkeys(GRADES, 0.0))
            for grade, qty in move_grades(move).items():
                total[grade] += move[grade] or 0.0
                receipt[grade] += qty
        for move in self.returned[line.id]:
            own = {g: move[g] or 0.0 for g in GRADES}
            if sum(own.values()):
                share = own
            else:
                origin = [by_receipt[n] for n in refs(move.picking_id.origin, 'WH/IN/') if n in by_receipt]
                source = {g: sum(r[g] for r in origin) for g in GRADES}
                received = sum(source.values())
                if received > 0:
                    share = {g: move.quantity * qty / received for g, qty in source.items()}
                else:
                    share = {'qty_a0': move.quantity}
                    no_origin += move.quantity
            for grade, qty in share.items():
                total[grade] -= qty
        return total, no_origin

    def _row(self, line, number, first_of_group):
        po, product = line.order_id, line.product_id
        greige, qc = self.greige[self.group_of[line.id]], self.qc[product.id]
        demand = line.product_qty
        if po.id in self.manual_greige:
            source, base, total = 'Manual', self.manual_greige[po.id], self.order_demand[po.id]
        else:
            source, base, total = 'Odoo', greige['qty'], greige['demand']
        greige_qty = demand * base / total if total else 0.0

        received, returned = self.received[line.id], self.returned[line.id]
        finish = sum(m.quantity for m in received) - sum(m.quantity for m in returned)
        grades, no_origin = self._grades(line)
        check = 'no_receipt'
        if received:
            check = 'valid' if abs(finish - sum(grades.values())) <= TOLERANCE else 'not_valid'
        if check == 'not_valid':
            grades['qty_a0'] = finish - sum(v for g, v in grades.items() if g != 'qty_a0')

        b_greige = self.b_grade.get((po.id, product.id), 0.0)
        after_qc = finish - qc['test'] + qc['counter']
        first = self.line_moves[line.id][0].picking_id if self.line_moves[line.id] else self.env['stock.picking']
        remarks = (greige['invoices'] if first_of_group else []) + (
            ['Return without origin WH/IN: %s' % round(no_origin, 2)] if no_origin else [])
        return {
            'x_name': po.name, 'x_po_id': po.id, 'x_po_line_id': line.id, 'x_vendor_id': po.partner_id.id,
            'x_contact_ref': po.partner_id.ref, 'x_line_no': number, 'x_product_id': product.id,
            'x_tags': ', '.join(product.product_tag_ids.mapped('name')), 'x_uom': line.product_uom.name,
            'x_po_date': po.date_order and po.date_order.date(), 'x_demand': demand,
            'x_qty_greige': round(greige_qty, 2), 'x_greige_src': source,
            'x_out_greige': first_of_group and po.incoterm_location, 'x_out_greige_qty': greige['qty'] if first_of_group else 0.0,
            'x_out_greige_uom': greige['uom'] or line.product_uom.name,
            'x_reference': ', '.join(dict.fromkeys(m.picking_id.name for m in received)),
            'x_source_loc': first.location_id.complete_name, 'x_status': first.state, 'x_last_updated': first.date_done,
            'x_qty_a1': grades['qty_a1'], 'x_qty_a0': grades['qty_a0'], 'x_qty_as': grades['qty_as'], 'x_qty_a2': grades['qty_a2'],
            'x_qty_b_recv': grades['qty_b0'], 'x_qty_bs': grades['qty_bs'], 'x_qty_b': max(0.0, grades['qty_b0'] - b_greige),
            'x_bgrade_greige': b_greige, 'x_bgrade_greige_pct': b_greige / finish * 100 if finish > 0 and b_greige > 0 else 0.0,
            'x_finish': finish, 'x_qty_to_test': qc['test'], 'x_yard_counter': qc['counter'], 'x_pass': qc['pass'],
            'x_down': qc['down'], 'x_qc_bs': qc['bs'], 'x_difference': qc['difference'], 'x_qc_shared': self.qc_shared[product.id],
            'x_qty_return': self.return_qty.get((po.name, product.id), 0.0), 'x_qty_admin_return': self.admin_qty.get(line.id, 0.0),
            'x_shrinkage_pct': (greige_qty - after_qc * YARD) / greige_qty * 100 if greige_qty > 0 else 0.0,
            'x_b_bs_finish': max(0.0, qc['down'] - b_greige) + qc['bs'],
            'x_b_bs_finish_pct': max(0.0, qc['down'] + qc['bs'] - b_greige) / finish * 100 if finish > 0 else 0.0,
            'x_remarks': ', '.join(remarks), 'x_grade_check': check,
            'x_po_receipt': RECEIPT_STATUS.get(po.receipt_status, po.receipt_status)}
