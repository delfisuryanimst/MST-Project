"""Ageing of open journal items as of a date. Plain Python on dicts, so it can be tested without entries."""

# Last day of each age, as on the screen: "0-30 (up to 31 days)".
BUCKETS = [('not_due', 0), ('0_30', 31), ('31_60', 61), ('61_90', 91), ('91_120', 121), ('121_180', 181), ('180', float('inf'))]
KEYS = [key for key, _last in BUCKETS]


def fetch(env, as_of, receivable):
    env = env(su=True)
    lines = env['account.move.line'].search_read(
        [('account_id.account_type', '=', 'asset_receivable' if receivable else 'liability_payable'),
         ('parent_state', '=', 'posted'), ('date', '<=', as_of), ('partner_id', '!=', False)],
        ['move_id', 'ref', 'date', 'date_maturity', 'partner_id', 'balance'], order='id')
    ids = [line['id'] for line in lines]
    partials = env['account.partial.reconcile'].search_read(
        [('max_date', '<=', as_of), '|', ('debit_move_id', 'in', ids), ('credit_move_id', 'in', ids)],
        ['debit_move_id', 'credit_move_id', 'amount'], load=None)
    Partner = env['res.partner']
    names = [f for f in ('user_id', 'team_id', 'group_credit_limit_id', 'ref') if f in Partner._fields]
    partners = Partner.browse({line['partner_id'][0] for line in lines}).read(names)
    return lines, partials, {p['id']: p for p in partners}


def bucket(days):
    return next(key for key, last in BUCKETS if days <= last)


def document_name(move, ref):
    # The name of a journal entry usually shows the reference already.
    return move if not ref or '(%s)' % ref in move else '%s (%s)' % (move, ref)


def compute(lines, partials, partners, as_of, receivable):
    """x_partner_ageing_line values of every item still open on the date."""
    paid = {}
    for partial in partials:
        debit, credit, amount = partial['debit_move_id'], partial['credit_move_id'], partial['amount']
        paid[debit] = paid.get(debit, 0.0) - amount
        paid[credit] = paid.get(credit, 0.0) + amount
    rows = []
    for line in lines:
        amount = (line['balance'] + paid.get(line['id'], 0.0)) * (1 if receivable else -1)
        if abs(amount) < 0.005:
            continue
        due = line['date_maturity'] or line['date']
        days = (as_of - due).days
        key = bucket(days)
        partner = partners[line['partner_id'][0]]
        row = {
            'x_partner_id': partner['id'], 'x_contact_ref': partner['ref'],
            'x_name': document_name(line['move_id'][1], line['ref']),
            'x_move_line_id': line['id'], 'x_move_id': line['move_id'][0], 'x_doc_date': line['date'], 'x_due_date': due,
            'x_hari': days, 'x_bucket': key, 'x_amount': amount, **{'x_b_' + k: amount if k == key else 0.0 for k in KEYS}}
        if receivable:
            row.update({
                'x_group_name': (partner.get('group_credit_limit_id') or (0, False))[1],
                'x_user_id': (partner['user_id'] or [False])[0], 'x_team_id': (partner['team_id'] or [False])[0]})
        rows.append(row)
    return rows


def summary(rows, names):
    """x_partner_ageing_rekap values: one row per partner, sorted by name."""
    amounts = ['x_amount'] + ['x_b_' + key for key in KEYS]
    result = {}
    for row in rows:
        partner_id = row['x_partner_id']
        total = result.setdefault(partner_id, {
            'x_partner_id': partner_id, 'x_name': names[partner_id], 'x_jumlah_dok': 0,
            **{f: row.get(f, False) for f in ('x_group_name', 'x_contact_ref', 'x_user_id', 'x_team_id')},
            **dict.fromkeys(amounts, 0.0)})
        total['x_jumlah_dok'] += 1
        for field in amounts:
            total[field] += row[field]
    for total in result.values():
        total['x_overdue'] = total['x_amount'] - total['x_b_not_due']
    return sorted(result.values(), key=lambda r: (r['x_name'] or '').upper())
