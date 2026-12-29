"""FIF & OTD per sales order line (FDD / PPIC rules). Plain Python on dicts, so it can be tested without orders.

First = delivered up to the customer request date, BO 1 = the next 7 days, BO 2 = 7 days after that, Last = the rest.
Deliveries (WH/OUT) with note RETUR ADMIN are left out.
"""
from datetime import datetime, time, timedelta

WIB = timedelta(hours=7)
WEEK = timedelta(days=7)
TEAMS = {'sl': 'SL', 'mls': 'MLS'}


def fetch(env, date_from, kelompok):
    env = env(su=True)
    domain = [('state', 'in', ['sale', 'done']), ('delivery_status', '=', 'full'),
              ('picking_ids.date_done', '>=', datetime.combine(date_from, time()) - WIB)]
    if kelompok in TEAMS:
        domain += [('team_id.name', '=', TEAMS[kelompok])]
    else:
        domain += ['|', ('team_id', '=', False), ('team_id.name', 'not in', list(TEAMS.values()))]
    orders = env['sale.order'].search_read(
        domain, ['name', 'partner_id', 'team_id', 'user_id', 'tag_ids', 'date_order', 'commitment_date'])
    order_ids = [o['id'] for o in orders]
    pickings = env['stock.picking'].search_read(
        [('sale_id', 'in', order_ids), ('picking_type_code', '=', 'outgoing'), ('state', '=', 'done')], ['sale_id', 'date_done', 'note'])
    return {
        'orders': orders,
        'pickings': pickings,
        'moves': env['stock.move'].search_read(
            [('picking_id', 'in', [p['id'] for p in pickings])], ['picking_id', 'sale_line_id', 'product_id', 'quantity', 'product_uom']),
        'lines': env['sale.order.line'].search_read(
            [('order_id', 'in', order_ids)], ['order_id', 'product_id', 'product_uom_qty', 'qty_delivered', 'display_type', 'product_uom']),
        'uoms': env['uom.uom'].with_context(active_test=False).search_read([], ['factor']),
        'tags': env['crm.tag'].search_read([('id', 'in', list({t for o in orders for t in o['tag_ids']}))], ['name']),
    }


def m2o(value):
    return value[0] if value else False


def is_admin_return(note):
    return 'RETUR ADMIN' in str(note or '').upper().replace('&NBSP;', ' ').replace('\xa0', ' ')


def stages(deliveries, req_date):
    """Split [(day, qty)], sorted by date, into first / BO 1 / BO 2 / last."""
    first = [d for d in deliveries if d[0] <= req_date]
    base = first[-1][0] if first else req_date
    rest = deliveries[len(first):]
    bo1 = base + WEEK if rest else False
    second = [d for d in rest if d[0] <= bo1]
    rest = rest[len(second):]
    bo2 = (second[-1][0] if second else bo1) + WEEK if rest else False
    third = [d for d in rest if d[0] <= bo2]
    return first, bo1, second, bo2, third, rest[len(third):]


def compute(data, date_from, date_to):
    """One dict of x_fif_line values per order line whose order was last delivered in the period."""
    pickings = {p['id']: p for p in data['pickings'] if p['date_done']}
    admin = {p_id for p_id, p in pickings.items() if is_admin_return(p['note'])}
    last_done = {}
    for p_id, p in pickings.items():
        if p_id not in admin:
            order_id, day = m2o(p['sale_id']), (p['date_done'] + WIB).date()
            last_done[order_id] = max(day, last_done.get(order_id, day))

    factor = {u['id']: u['factor'] for u in data['uoms']}
    line_uom = {l['id']: m2o(l['product_uom']) for l in data['lines']}
    delivered, admin_lines = {}, set()
    for move in data['moves']:
        picking, line_id = pickings.get(m2o(move['picking_id'])), m2o(move['sale_line_id'])
        if not picking or not line_id:
            continue
        qty = move['quantity'] or 0.0
        f_move, f_line = factor.get(m2o(move['product_uom'])), factor.get(line_uom.get(line_id))
        if f_move and f_line and f_move != f_line:
            qty = qty * f_line / f_move
        if picking['id'] in admin:
            if qty:
                admin_lines.add(line_id)
            continue
        key = (m2o(picking['sale_id']), m2o(move['product_id']), line_id)
        delivered.setdefault(key, []).append((picking['date_done'], qty))

    lines = {}
    for line in sorted(data['lines'], key=lambda l: l['id']):
        if not line['display_type']:
            lines.setdefault(m2o(line['order_id']), []).append(line)
    tags = {t['id']: t['name'] for t in data['tags']}
    rows = []
    for order in data['orders']:
        last_day = last_done.get(order['id'])
        if not last_day or not date_from <= last_day <= date_to:
            continue
        po_date = (order['date_order'] + WIB).date()
        req_date = (order['commitment_date'] + WIB).date() if order['commitment_date'] else po_date
        common = {
            'x_name': order['name'], 'x_order_id': order['id'], 'x_partner_id': m2o(order['partner_id']),
            'x_team_id': m2o(order['team_id']), 'x_user_id': m2o(order['user_id']),
            'x_mto': ', '.join(tags.get(t, '') for t in order['tag_ids']),
            'x_po_date': po_date, 'x_req_date': req_date, 'x_lt': (req_date - po_date).days,
            'x_last_date': last_day, 'x_last_month': last_day.strftime('%Y-%m')}
        for line in lines.get(order['id'], []):
            moves = sorted(delivered.get((order['id'], m2o(line['product_id']), line['id']), []), key=lambda d: d[0])
            deliveries = [((done + WIB).date(), qty) for done, qty in moves]
            rows.append({**common, **line_values(line, deliveries, req_date, line['id'] in admin_lines)})
    return rows


def line_values(line, deliveries, req_date, has_admin_return):
    first, bo1, second, bo2, third, last = stages(deliveries, req_date)
    q_first, q_second, q_third, q_last = (sum(d[1] for d in part) for part in (first, second, third, last))
    req_qty = line['product_uom_qty'] or 0.0
    qty_delivered = line['qty_delivered'] or 0.0
    # qty_delivered also counts RETUR ADMIN deliveries, so those lines use the counted deliveries instead.
    total = sum(d[1] for d in deliveries) if has_admin_return else qty_delivered
    fif_qty = total / req_qty if req_qty else 0.0
    fif_first = q_first / req_qty if req_qty else 0.0
    fif_final = fif_first if bo1 else fif_qty

    # The last stage with a delivery is the one that completed the line.
    done_in = 'last' if q_last > 0 else 'otd2' if q_third > 0 else 'otd1' if q_second > 0 else ''
    otd1 = float(done_in == 'otd1') if bo1 else None
    otd2 = float(done_in == 'otd2') if bo2 else None
    otd_last = 1.0 if done_in == 'last' else None
    scores = [s for s in (otd1, otd2, otd_last) if s is not None]

    # Rounded: 33.3 + 66.7 must count as 100%. OTD counts only lines below 100% with a back order, as the % OTD base does.
    full = round(fif_final, 6) >= 1
    late = not full and bool(bo1)
    if full:
        hasil = 'fif100'
    elif not bo1:
        hasil = 'selesai'
    else:
        hasil = {'otd1': 'otd1', 'otd2': 'otd2', 'last': 'otdlast'}.get(done_in, 'bo0')
    return {
        'x_sale_line_id': line['id'], 'x_product_id': m2o(line['product_id']), 'x_req_qty': req_qty, 'x_qty_delivered': qty_delivered,
        'x_fif_qty': fif_qty, 'x_fif_pct': fif_first, 'x_fif_final': fif_final,
        'x_first_date': first[-1][0] if q_first else False, 'x_first_qty': q_first, 'x_first_status': 'On-Time' if q_first else '',
        'x_sisa': req_qty - q_first,
        'x_bo1_date': bo1, 'x_second_date': second[-1][0] if second else False, 'x_second_qty': q_second,
        'x_second_status': 'On-Time' if second else '', 'x_sisa_bo1': req_qty - q_first - q_second if bo1 else 0.0,
        'x_bo2_date': bo2, 'x_third_date': third[-1][0] if third else False, 'x_third_qty': q_third,
        'x_third_status': 'On-Time' if third else '', 'x_sisa_bo2': req_qty - q_first - q_second - q_third if bo2 else 0.0,
        'x_total_actual': q_last, 'x_last_line_date': deliveries[-1][0] if deliveries else False,
        'x_otd1_txt': percent(otd1), 'x_otd2_txt': percent(otd2), 'x_otdlast_txt': percent(otd_last),
        'x_otd_final_txt': percent(sum(scores) / len(scores) if scores else None),
        'x_hasil': hasil, 'x_n': 1, 'x_n_fif100': int(full), 'x_n_fiflt100': int(not full), 'x_n_selesai': int(hasil == 'selesai'),
        'x_n_otd1': int(late and done_in == 'otd1'), 'x_n_otd2': int(late and done_in == 'otd2'),
        'x_n_otdlast': int(late and done_in == 'last')}


def percent(value):
    return '' if value is None else '%d%%' % round(value * 100)


def totals(rows):
    def add(name):
        return sum(r[name] for r in rows)

    def pct(part, whole):
        return part * 100.0 / whole if whole else 0.0

    n = len(rows)
    vals = {'x_total': n, 'x_fif100': add('x_n_fif100'), 'x_fiflt100': add('x_n_fiflt100'), 'x_selesai': add('x_n_selesai'),
            'x_otd1': add('x_n_otd1'), 'x_otd2': add('x_n_otd2'), 'x_otdlast': add('x_n_otdlast'),
            'x_qty_req': add('x_req_qty'), 'x_qty_first': add('x_first_qty'), 'x_qty_bo1': add('x_second_qty'),
            'x_qty_bo2': add('x_third_qty'), 'x_qty_last': add('x_total_actual')}
    vals['x_bo'] = vals['x_fiflt100'] - vals['x_selesai']
    for key in ('x_fif100', 'x_fiflt100', 'x_selesai'):
        vals[key + '_pct'] = pct(vals[key], n)
    for key in ('x_otd1', 'x_otd2', 'x_otdlast'):
        vals[key + '_pct'] = pct(vals[key], vals['x_bo'])
    vals['x_fif_qty_pct'] = pct(vals['x_qty_first'], vals['x_qty_req'])
    return vals
