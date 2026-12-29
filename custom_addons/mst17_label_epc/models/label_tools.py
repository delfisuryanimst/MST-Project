"""Roll names and EPC codes. A roll name holds all its data:
Non-Denim  PO.item.lot.pcs.qty                    P03912.13021019.01.0001.10000
B Grade    PO.9999xxxx.item A.lot.pcs.qty         P03912.99990001.13021019.01.001.05000
Denim      PO.item.lot.set-beam-cut-pcs.qty       P04118.79003017.10.KA40-11-08-01.13500
The qty is in yards x100, 5 digits. An EPC is 32 hex characters."""
HEX = '0123456789ABCDEF'
B_GRADE = '9999'


def hexify(text):
    """Letters after F become their number: A=10 ... Z=35."""
    return ''.join(c if c in HEX else str(ord(c) - 55) for c in (text or '').upper() if c in HEX or 'G' <= c <= 'Z')


def po6(po):
    """P03912 -> A03912, O03912 -> B03912; anything else is not a PO number."""
    po = (po or '').strip().upper()
    if len(po) == 6 and po[0] in 'PO' and po[1:].isdigit():
        return ('A' if po[0] == 'P' else 'B') + po[1:]
    return None


def denim_set(text):
    """K146 -> 20146, A146 -> 0A146."""
    text = (text or '').upper()
    if len(text) != 4 or not 'A' <= text[0] <= 'Z':
        return None
    return ('0' + text[0] if text[0] in HEX else str(ord(text[0]) - 55)) + text[1:]


def parse_lot(name):
    segs = (name or '').strip().split('.')
    data = dict.fromkeys(('item', 'item_a', 'lot', 'pcs', 'qty', 'set', 'beam', 'cut'), '')
    data.update(kind='other', po=segs[0])
    if len(segs) == 5 and segs[3].count('-') == 3:
        data.update(zip(('set', 'beam', 'cut', 'pcs'), segs[3].split('-')), kind='denim', item=segs[1], lot=segs[2], qty=segs[4])
    elif len(segs) == 6 and segs[1].startswith(B_GRADE):
        data.update(kind='bgrade', item=segs[1], item_a=segs[2], lot=segs[3], pcs=segs[4], qty=segs[5])
    elif len(segs) == 5:
        data.update(kind='nondenim', item=segs[1], lot=segs[2], pcs=segs[3], qty=segs[4])
    return data


def label_type(data):
    return data['kind'] if data['kind'] in ('denim', 'bgrade') else 'nondenim'


def label_qty(data):
    return int(data['qty']) / 100.0 if data['qty'].isdigit() else 0.0


def qty5(qty):
    return str(int(round(qty * 100))).zfill(5)


def old_epc(name, data):
    """EPC of the first labels, also what ASI writes on Denim: the roll name without dots."""
    if data['kind'] == 'denim' and po6(data['po']) and denim_set(data['set']):
        return ''.join((po6(data['po']), data['item'], data['lot'], denim_set(data['set']), data['beam'], data['cut'],
                        data['pcs'], data['qty']))
    text = (name or '').strip().upper().replace('.', '').replace('-', '')
    first = {'P': 'A', 'O': 'B'}.get(text[:1])
    if first:
        return first + ''.join(c if c in HEX else '%02d' % (ord(c) - 55) for c in text[1:] if c in HEX or c.isalpha())
    return ''.join(c if c in HEX else '%02d' % (ord(c) - 55) for c in text if c in HEX or c.isalpha())


def epc_key(epc):
    """Readers and files do not agree on the zeros around an EPC."""
    return (epc or '').upper().strip('0')


def new_epc(data, counter, next_number):
    """1 + PO + item + lot + pcs + number (Non-Denim), 2 + PO + item + item A + lot + pcs + print counter (B Grade).
    None when the roll does not fit; Denim has no new format."""
    po, lot, item, pcs = po6(data['po']), hexify(data['lot']).rjust(2, '0'), data['item'], data['pcs']
    if not po or len(lot) != 2 or len(item) != 8 or not item.isdigit() or not pcs.isdigit():
        return None
    epc = None
    if data['kind'] == 'nondenim' and len(pcs) <= 4:
        epc = '1' + po + item + lot + pcs.zfill(4) + next_number()
    elif data['kind'] == 'bgrade' and len(pcs) <= 3 and len(data['item_a']) == 8 and data['item_a'].isdigit():
        epc = '2' + po + item + data['item_a'] + lot + pcs.zfill(3) + str(counter % 10000).zfill(4)
    return epc if epc and len(epc) == 32 and all(c in HEX for c in epc) else None
