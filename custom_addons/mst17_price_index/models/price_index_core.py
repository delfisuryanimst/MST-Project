"""Price Index formula (Accounting Excel method). Plain functions, so the result can be checked outside Odoo."""
import re
from collections import Counter, defaultdict
from datetime import datetime, time, timedelta

KATS = ['Benang', 'Greige', 'PFP', 'Denim', 'FG', 'Makloon']
MAIN_SERVICES = ('Jasa Makloon Dyeing in KG', 'Jasa Makloon Dyeing', 'Jasa Makloon Printing')
PROCESSES = ('P/D', 'PRN', 'Y/D')
WIB = timedelta(hours=7)
YARD = 0.9144
NEW = 'New product (no 2025 price)'


def _chunks(ids, size=2000):
    ids = sorted(ids)
    return (ids[i:i + size] for i in range(0, len(ids), size))


def fetch(env, date_from, date_to):
    """Read POs and subcon fees whose LAST receipt (WIB) falls in the period."""
    start = datetime.combine(date_from, time.min) - WIB
    end = datetime.combine(date_to + timedelta(days=1), time.min) - WIB
    receipt = [('picking_type_code', '=', 'incoming'), ('state', '=', 'done')]
    Picking, POLine = env['stock.picking'].sudo(), env['purchase.order.line'].sudo()

    received = {p['purchase_id'][0] for p in Picking.search_read(
        receipt + [('purchase_id', '!=', False), ('date_done', '>=', start), ('date_done', '<', end)], ['purchase_id'])}
    fees = []
    if 'subcontracting.fee' in env:
        fees = env['subcontracting.fee'].sudo().search_read(
            [('order_date', '>=', (start - timedelta(days=550)).date())],
            ['subcon_id', 'vendor_id', 'product_id', 'fg_product_id', 'quantity', 'uom_id', 'price_unit', 'purchase_order_lines'])
    line_po = {}
    for ids in _chunks({i for f in fees for i in f['purchase_order_lines']}):
        line_po.update((l['id'], l['order_id'][0]) for l in POLine.search_read([('id', 'in', ids)], ['order_id']))

    last = {}
    for ids in _chunks(received | set(line_po.values())):
        for p in Picking.search_read(receipt + [('purchase_id', 'in', ids)], ['purchase_id', 'date_done']):
            po = p['purchase_id'][0]
            if p['date_done'] and (po not in last or p['date_done'] > last[po]):
                last[po] = p['date_done']
    po_ids = [po for po in received if po in last and start <= last[po] < end]

    lines, orders = [], {}
    for ids in _chunks(po_ids, 500):
        lines += POLine.search_read([('order_id', 'in', ids), ('display_type', '=', False)],
                                    ['order_id', 'partner_id', 'product_id', 'product_uom', 'product_qty', 'price_unit', 'currency_id'])
        orders.update((o['id'], o) for o in env['purchase.order'].sudo().search_read(
            [('id', 'in', ids)], ['name', 'partner_ref', 'origin']))

    subcon_last = {}
    for f in fees:
        for line in f['purchase_order_lines'] if f['subcon_id'] else ():
            done, sub = last.get(line_po.get(line)), f['subcon_id'][0]
            if done and (sub not in subcon_last or done > subcon_last[sub]):
                subcon_last[sub] = done
    fees = [f for f in fees if f['subcon_id'] and f['subcon_id'][0] in subcon_last
            and start <= subcon_last[f['subcon_id'][0]] < end]

    product_ids = {l['product_id'][0] for l in lines if l['product_id']} | {f['fg_product_id'][0] for f in fees if f['fg_product_id']}
    products = env['product.product'].sudo().with_context(active_test=False).search_read(
        [('id', 'in', sorted(product_ids))], ['name', 'categ_id', 'product_tag_ids'])
    return {
        'last': last, 'lines': lines, 'orders': orders, 'fees': fees, 'subcon_last': subcon_last,
        'products': {p['id']: p for p in products},
        'tags': {t['id']: t['name'] for t in env['product.tag'].sudo().search_read([], ['name'])},
        'base': env['x_pi_base'].sudo().search_read(
            [], ['x_tipe', 'x_kategori', 'x_kunci', 'x_vendor', 'x_uom', 'x_jasa', 'x_proses', 'x_harga', 'x_n', 'x_urutan',
                 'x_sumber', 'x_konv'], order='x_urutan, id'),
        'conv': env['x_pi_conv'].sudo().search_read([], ['x_kunci', 'x_faktor']),
        'exclude': env['x_pi_exclude'].sudo().search_read([], ['x_ref', 'x_harga', 'x_alasan']),
    }


def _name(name):
    """Product name without a leading [code]."""
    name = name or ''
    if name.startswith('[') and ']' in name:
        return name.split(']', 1)[1].lstrip()
    return name


def _process(name):
    return next((p for p in PROCESSES if name.startswith(p)), '')


def _category(product):
    name = _name(product['name'])
    categ = product['categ_id'][1] if product['categ_id'] else ''
    if 'Benang' in categ or name.upper().startswith('BENANG'):
        return 'Benang'
    if categ == 'All / Greige' or name.startswith('Grg '):
        return 'Greige'
    if name.startswith(('Denim', 'BBSF')):
        return 'Denim'
    if name.startswith(('PFP', 'PFD')):
        return 'PFP'
    return 'FG' if _process(name) else ''


def _article(product, tags):
    """First product tag, else the name up to the first ';'."""
    tag = next((tags[t] for t in product['product_tag_ids'] if t in tags), '')
    return tag or _name(product['name']).split(';')[0]


def _key(product, kat, tags):
    if kat == 'Benang':
        return _name(product['name'])
    article = _article(product, tags)
    if kat == 'Greige':
        return article.replace('Grg ', '')
    if kat == 'Denim':
        return ' '.join(article.split()[:2])
    return article


def _norm(text):
    return re.sub(r'[ \t\n\r\-._]', '', str(text).lower())


def _low(text):
    return str(text or '').strip().lower()


def _kg_factor(key, product_name, conv):
    """kg per unit: Accounting table, else gsm x width from the product name 'article;gsm;width"'."""
    if key.lower() in conv:
        return conv[key.lower()], 'tabel Accounting'
    parts = _name(product_name).split(';')
    try:
        gsm = float(re.sub(r'\([^)]*\)', '', parts[1]).replace(',', '.'))
        width = re.search(r'[\d.,]+', parts[2]).group().replace(',', '.')
        return gsm * float(width) * 0.0254 / 1000, 'SKU Odoo (%s gsm x %s")' % (gsm, width)
    except (IndexError, ValueError, AttributeError):
        return None, None


def _average(rows, uom):
    """(price, # PO lines) from {uom: ...}: same UoM first, else yard <-> meter."""
    if uom in rows:
        return rows[uom]
    other = {'y': 'm', 'm': 'y'}.get(uom)
    if other in rows:
        price, n = rows[other]
        return price * (YARD if uom == 'y' else 1 / YARD), n
    return None, 0


class BasePrices:
    """The 2025 base price of a line: 1) already used, 2) Pareto Accounting, 3) average PO 2025 GP."""

    def __init__(self, base, conv):
        self.used, self.pareto = {}, {}
        self.item, self.makloon, self.makloon_uom = defaultdict(dict), defaultdict(dict), {}
        self.conv = {_low(c['x_kunci']): c['x_faktor'] for c in conv}
        for b in base:  # sorted by x_urutan
            tipe, proc = b['x_tipe'], b['x_proses'] or ''
            if tipe == 'used':
                self.used.setdefault((b['x_kategori'], b['x_kunci'], b['x_vendor'], b['x_uom'], b['x_jasa'] or None, proc),
                                     (b['x_harga'], b['x_sumber'], b['x_konv']))
            elif tipe == 'pareto':
                self.pareto[b['x_kategori'], _low(b['x_kunci']), _low(b['x_vendor'])] = b['x_harga']
            elif tipe == 'gp_item':
                self.item[b['x_kategori'], b['x_kunci'], b['x_vendor'], proc][b['x_uom']] = (b['x_harga'], b['x_n'])
            elif tipe == 'gp_makloon':
                key = (b['x_kunci'], b['x_vendor'])
                self.makloon[key][b['x_uom']] = (b['x_harga'], b['x_n'])
                if b['x_uom'] in ('m', 'y'):
                    self.makloon_uom.setdefault(key, b['x_uom'])

    def find(self, x):
        """Return (base price, source, kg factor, kg factor source)."""
        kat, key, vendor, proc = x['kat'], x['kunci'], _low(x['vendor']), x['proc']
        fg_proc = proc if kat == 'FG' else ''
        makloon_kg = kat == 'Makloon' and x['uom'] == 'kg'
        factor = lambda: _kg_factor(key, x['prod'], self.conv)

        used = self.used.get((kat, key, x['vendor'], x['uom'], x['jasa'], fg_proc))
        if used:
            price, source, convert = used
            return (price, source) + (factor() if makloon_kg and convert else (None, None))

        alt = _name(x['prod']).split(';')[0]
        if proc and alt.startswith(proc):
            alt = alt[len(proc):].strip() + (' ' + proc if kat == 'Makloon' else '')
        price = self.pareto.get((kat, key.lower(), vendor)) or self.pareto.get((kat, alt.lower(), vendor))
        if price:
            return (price, 'Pareto Accounting') + (factor() if makloon_kg else (None, None))

        if kat != 'Makloon':
            rows = self.item.get((kat, _norm(key), vendor, fg_proc)) or self.item.get((kat, _norm(alt), vendor, fg_proc), {})
            price, n = _average(rows, x['uom'])
            source = 'PO 2025 GP, satuan & proses sama (%d baris PO)' if kat == 'FG' else 'PO 2025 GP (%d baris PO)'
            return (price, source % n, None, None) if price else (None, None, None, None)

        cut = lambda text: _norm(text[:-len(proc)] if proc else text) + proc.lower()
        gp_key = (cut(key), vendor)
        if gp_key not in self.makloon and proc:
            gp_key = (cut(alt), vendor)
        rows, fk, fk_source = self.makloon.get(gp_key, {}), None, None
        if makloon_kg and ('m' in rows or 'y' in rows):
            fk, fk_source = factor()
            price, n = _average(rows, self.makloon_uom[gp_key]) if fk else (None, 0)
        else:
            price, n = _average(rows, x['uom'])
        return (price, 'PO 2025 GP (%d baris PO)' % n, fk, fk_source) if price else (None, None, fk, fk_source)


def _collect(data):
    """Purchase lines and main makloon services that take part, plus a count of what is skipped."""
    rows, skip = [], Counter()
    products, tags = data['products'], data['tags']
    for l in data['lines']:
        product = products.get(l['product_id'][0]) if l['product_id'] else None
        if not product:
            continue
        kat = _category(product)
        if not kat:
            skip['not a category: ' + (product['categ_id'][1] if product['categ_id'] else '-')] += 1
        elif l['price_unit'] <= 0 or l['product_qty'] <= 0:
            skip['price/qty 0'] += 1
        elif l['currency_id'] and l['currency_id'][1] != 'IDR':
            skip['not IDR'] += 1
        else:
            po = data['orders'][l['order_id'][0]]
            ref = po['partner_ref'] or po['origin']
            rows.append({
                'kat': kat, 'po': po['name'] + (' (%s)' % ref if ref else ''), 'po_id': po['id'],
                'vendor': l['partner_id'][1], 'vendor_id': l['partner_id'][0], 'kunci': _key(product, kat, tags),
                'prod': product['name'], 'pid': product['id'], 'jasa': None, 'tgl': data['last'][po['id']],
                'uom': l['product_uom'][1], 'qty': l['product_qty'], 'harga': l['price_unit'], 'proc': _process(_name(product['name']))})
    for f in data['fees']:
        service = f['product_id'][1] if f['product_id'] else ''
        if service not in MAIN_SERVICES:
            skip['additional service: ' + service] += 1
            continue
        if f['price_unit'] <= 0 or f['quantity'] <= 0 or not f['fg_product_id']:
            skip['fee 0 / no FG'] += 1
            continue
        product = products.get(f['fg_product_id'][0])
        if not product:
            continue
        proc = _process(_name(product['name']))
        vendor = f['vendor_id'] or (False, '')
        rows.append({
            'kat': 'Makloon', 'po': f['subcon_id'][1], 'po_id': False, 'vendor': vendor[1], 'vendor_id': vendor[0],
            'kunci': _article(product, tags) + ' ' + proc, 'prod': product['name'], 'pid': product['id'], 'jasa': service,
            'tgl': data['subcon_last'][f['subcon_id'][0]], 'uom': f['uom_id'][1], 'qty': f['quantity'], 'harga': f['price_unit'],
            'proc': proc})
    return rows, skip


def compute(data):
    """Return (lines, skip): lines carry base price, price used, index and why a line is not counted."""
    rows, skip = _collect(data)
    prices = BasePrices(data['base'], data['conv'])
    for x in rows:
        base, source, factor, factor_source = prices.find(x)
        use = x['harga'] * factor if factor else x['harga']
        grade = None
        if x['kat'] == 'Denim':
            word = (_name(x['prod']).split() or [''])[-1]
            grade = word if word in ('A', 'B', 'All') else None
        reason = ''
        if not base:
            reason = NEW
        elif grade == 'B':
            reason = 'Denim B grade (2025 base price is grade A)'
        else:
            for e in data['exclude']:
                if e['x_ref'] and x['po'].startswith(e['x_ref']) and (not e['x_harga'] or abs(e['x_harga'] - x['harga']) < 0.005):
                    reason = 'Excluded: ' + (e['x_alasan'] or e['x_ref'])
        day = (x['tgl'] + WIB).date()
        x.update(base=base, source=source or NEW, factor=factor_source, use=use, pi=use / base if base else None, grade=grade,
                 hit=not reason, reason=reason, bulan=day.strftime('%Y-%m'), tgl_wib=day)
    return rows, skip


def average(values):
    return sum(values) / len(values) if values else 0.0


def months(rows):
    """{month: {category: [index, ...]}} of the counted lines."""
    result = defaultdict(lambda: defaultdict(list))
    for x in rows:
        if x['hit']:
            result[x['bulan']][x['kat']].append(x['pi'])
    return dict(sorted(result.items()))
