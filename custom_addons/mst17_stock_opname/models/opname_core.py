"""Stock at cut-off, label quantities and EPC reading. Plain Python on dicts, so it can be tested without stock moves."""
from datetime import timedelta

WIB = timedelta(hours=7)
YARD = 0.9144


class Snapshot:
    """Lot stock at the cut-off time: the stock of today with the later moves (newest first) turned back."""

    def __init__(self, quants, moves, internal):
        quantities = {}
        self.lot_name, self.lot_product, self.location_name = {}, {}, {}
        self.last_move = {}  # lot -> text of its latest move after cut-off
        for quant in quants:
            (lot, name), (location, location_name) = quant['lot_id'], quant['location_id']
            quantities[lot, location] = quantities.get((lot, location), 0.0) + quant['quantity']
            self.lot_name[lot] = name
            self.lot_product[lot] = quant['product_id'][0]
            self.location_name[location] = location_name
        for move in moves:
            lot, name = move['lot_id']
            self.lot_name.setdefault(lot, name)
            self.lot_product.setdefault(lot, move['product_id'][0])
            for (location, location_name), sign in ((move['location_id'], 1), (move['location_dest_id'], -1)):
                if location in internal:
                    quantities[lot, location] = quantities.get((lot, location), 0.0) + sign * move['quantity_product_uom']
                    self.location_name[location] = location_name
            self.last_move.setdefault(lot, '%s to %s (%s WIB)' % (
                move['reference'] or '', move['location_dest_id'][1], (move['date'] + WIB).strftime('%d/%m %H:%M')))
        self.stock = {}  # lot -> {location: qty}, only what is really there
        for (lot, location), qty in quantities.items():
            if qty > 0.005:
                self.stock.setdefault(lot, {})[location] = qty
        self.replaced = self._replaced_lots(moves, internal)

    def _replaced_lots(self, moves, internal):
        """Lots renamed by a Stock Conversion (SMO) after cut-off: new lot -> (old lot, SMO)."""
        taken, made = {}, {}
        for move in moves:
            smo = move['reference'] or ''
            if not smo.startswith('SMO'):
                continue
            source, dest = move['location_id'][0] in internal, move['location_dest_id'][0] in internal
            if source != dest:
                (taken if source else made).setdefault(smo, []).append(move['lot_id'][0])
        result = {}
        for smo, new_lots in made.items():
            old_lots = taken.get(smo, [])
            for new in new_lots:
                same = [old for old in old_lots if old != new and self._roll(old) == self._roll(new)]
                if len(same) != 1 and len(new_lots) == len(old_lots) == 1 and old_lots[0] != new:
                    same = old_lots
                if len(same) == 1:
                    result[new] = (same[0], smo)
        return result

    def _roll(self, lot):
        return (self.lot_name.get(lot) or '').rsplit('.', 1)[0]

    def origin(self, lot):
        """The lot as it was called at cut-off."""
        for _step in range(5):
            if not lot or lot in self.stock or lot not in self.replaced:
                break
            lot = self.replaced[lot][0]
        return lot

    def main_location(self, lot):
        stock = self.stock[lot]
        return max(stock, key=stock.get)


def compare_qty(label, odoo):
    """Label against Odoo quantity: equal, equal after yard <-> meter, or different. Tolerance 0.5%."""
    if not label or not odoo:
        return False
    tolerance = 0.005 * odoo
    if abs(label - odoo) <= tolerance:
        return 'sesuai'
    if abs(label * YARD - odoo) <= tolerance or abs(label / YARD - odoo) <= tolerance:
        return 'beda_satuan'
    return 'beda'


def normalize(code):
    """EPC and lot name in one form: letters and digits only, without leading zeros and the A / P prefix."""
    code = ''.join(c for c in (code or '').upper() if c.isalnum()).lstrip('0')
    return (code[1:] if code[:1] in ('A', 'P') else code).lstrip('0')


class OldLabels:
    """Finds the current lot of an old label: same roll with another quantity or another No.pcs format. Only a single match counts."""

    def __init__(self, stock, lot_name):
        self.by_roll = {}   # PO + item + colour lot + No.pcs -> lots
        self.by_piece = {}  # PO + item + colour lot -> {No.pcs: {lot: qty}}
        for lot, locations in stock.items():
            name = lot_name.get(lot) or ''
            if '.' not in name:
                continue
            key = normalize(name.rsplit('.', 1)[0])
            if len(key) >= 12:
                self.by_roll.setdefault(key, set()).add(lot)
            parts = name.split('.')
            if len(parts) >= 5 and parts[3].isdigit():
                key = normalize('.'.join(parts[:3]))
                if len(key) >= 10:
                    self.by_piece.setdefault(key, {}).setdefault(int(parts[3]), {})[lot] = sum(locations.values())
        self.roll_sizes = sorted({len(k) for k in self.by_roll}, reverse=True)
        self.piece_sizes = sorted({len(k) for k in self.by_piece}, reverse=True)

    def same_roll(self, epc):
        """(lot, quantity digits on the label) or None."""
        epc = normalize(epc)
        for size in self.roll_sizes:
            if len(epc) > size + 2 and epc[size:].isdigit() and epc[:size] in self.by_roll:
                lots = self.by_roll[epc[:size]]
                return (next(iter(lots)), epc[size:size + 5]) if len(lots) == 1 else None
        return None

    def other_piece_format(self, epc):
        """(lot, No.pcs, quantity digits) or None. The label quantity must be 0.5 to 2 times the stock."""
        epc = normalize(epc)
        found = {}
        for size in self.piece_sizes:
            pieces, rest = self.by_piece.get(epc[:size]), epc[size:]
            if not pieces:
                continue
            for digits in (4, 3):
                piece, qty = rest[:digits], rest[digits:digits + 5]
                if len(rest) >= digits + 5 and piece.isdigit() and qty.isdigit():
                    for lot, stock in pieces.get(int(piece), {}).items():
                        if stock > 0 and 0.5 <= int(qty) / 100.0 / stock <= 2.0:
                            found[lot] = (piece, qty)
        if len(found) != 1:
            return None
        (lot, (piece, qty)), = found.items()
        return lot, piece, qty


def lot_prefixes(epc):
    """Lot names without quantity an EPC can stand for: PO of 5, 7 or 6 digits, item, colour lot, No.pcs."""
    code = (epc or '').upper().lstrip('0')
    has_a = code.startswith('A')
    if has_a:
        code = code[1:]
    result = []
    for size in (5, 7, 6):
        for text in ([code] if has_a else ['0' + code, code]):
            if len(text) < size + 17:
                continue
            po, item = text[:size], text[size:size + 8]
            colour, piece = text[size + 8:size + 10], text[size + 10:size + 14]
            if po.isdigit() and item.isalnum() and piece.isdigit():
                result.append('P%s.%s.%s.%s.' % (po, item, colour, piece))
    return result
