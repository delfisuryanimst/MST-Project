from datetime import datetime, time, timedelta

from odoo import api, fields, models

from .qc_activity import TAHAP

WIB = timedelta(hours=7)
MAX_MIN = 600  # work longer than 10 hours is left out of KPI


def period_starts(d):
    """Start day of the daily, weekly (Monday) and monthly period that contains d."""
    return (('harian', d), ('mingguan', d - timedelta(days=d.weekday())), ('bulanan', d.replace(day=1)))


class QcRollKpi(models.Model):
    _name = 'x_qc_roll_kpi'
    _description = 'QC KPI'
    _rec_name = 'x_name'
    _order = 'x_tanggal desc, x_mph desc'

    x_name = fields.Char('Name', compute='_compute_x_name', store=True)
    x_periode = fields.Selection([('harian', 'Daily'), ('mingguan', 'Weekly'), ('bulanan', 'Monthly')], 'Period', required=True, index=True)
    x_tanggal = fields.Date('Period Start', required=True, index=True)
    x_tahap = fields.Selection(TAHAP, 'Stage', required=True)
    x_user_id = fields.Many2one('res.users', 'Operator', ondelete='set null', index=True)
    x_roll = fields.Integer('Jobs')
    x_qty = fields.Float('Qty (yd)')
    x_jam = fields.Float('Hours')
    x_mph = fields.Float('Yards per Hour', compute='_compute_x_mph', store=True)
    x_antre_total = fields.Float('Total Waiting (min)')
    x_antre_avg = fields.Float('Avg Waiting (min)', compute='_compute_x_antre_avg', store=True)
    x_fail = fields.Integer('Fail')
    x_reject_pct = fields.Float('Reject %', compute='_compute_x_reject_pct', store=True)

    @api.depends('x_periode', 'x_tanggal', 'x_tahap', 'x_user_id')
    def _compute_x_name(self):
        for rec in self:
            rec.x_name = '%s %s / %s / %s' % (rec.x_periode or '', rec.x_tanggal or '', rec.x_tahap or '', rec.x_user_id.name or '')

    @api.depends('x_qty', 'x_jam')
    def _compute_x_mph(self):
        for rec in self:
            rec.x_mph = rec.x_qty / rec.x_jam if rec.x_jam else 0.0

    @api.depends('x_antre_total', 'x_roll')
    def _compute_x_antre_avg(self):
        for rec in self:
            rec.x_antre_avg = rec.x_antre_total / rec.x_roll if rec.x_roll else 0.0

    @api.depends('x_fail', 'x_roll')
    def _compute_x_reject_pct(self):
        for rec in self:
            rec.x_reject_pct = rec.x_fail * 100.0 / rec.x_roll if rec.x_roll else 0.0

    @api.model
    def _x_local_date(self, dt):
        return (dt + WIB).date()

    @api.model
    def _x_utc(self, d):
        return datetime.combine(d, time.min) - WIB

    @api.model
    def _x_activities(self, domain):
        return self.env['x_qc_roll_activity'].sudo().search(domain + [
            ('x_state', '=', 'selesai'), ('x_end_paused', '=', False), ('x_qty', '>', 0), ('x_durasi', '<=', MAX_MIN)])

    @api.model
    def _x_add(self, agg, key, act):
        v = agg.setdefault(key, {'x_roll': 0, 'x_qty': 0.0, 'x_jam': 0.0, 'x_antre_total': 0.0, 'x_fail': 0})
        v['x_roll'] += 1
        v['x_qty'] += act.x_qty
        v['x_jam'] += act.x_jam
        v['x_antre_total'] += act.x_antre
        v['x_fail'] += act.x_hasil == 'fail'

    @api.model
    def _x_save(self, rows, agg):
        """rows: existing KPI rows in scope; agg: {(periode, tanggal, tahap, user): values}. Writes, creates, removes."""
        for row in rows:
            key = (row.x_periode, row.x_tanggal, row.x_tahap, row.x_user_id.id)
            if key in agg:
                row.write(agg.pop(key))
            else:
                row.unlink()
        self.create([dict(v, x_periode=k[0], x_tanggal=k[1], x_tahap=k[2], x_user_id=k[3]) for k, v in agg.items()])

    @api.model
    def _x_refresh_user(self, uid, day):
        """Instant update after Finish/Validate: only this operator's day, week and month."""
        for per, start in period_starts(day):
            end = {'harian': start + timedelta(days=1), 'mingguan': start + timedelta(days=7),
                   'bulanan': (start + timedelta(days=32)).replace(day=1)}[per]
            agg = {}
            for a in self._x_activities([('x_user_id', '=', uid), ('x_tgl_selesai', '>=', self._x_utc(start)),
                                         ('x_tgl_selesai', '<', self._x_utc(end))]):
                self._x_add(agg, (per, start, a.x_tahap, uid), a)
            self._x_save(self.search([('x_user_id', '=', uid), ('x_periode', '=', per), ('x_tanggal', '=', start)]), agg)

    @api.model
    def _x_recalculate(self, days=3):
        """Cron (3 days, backup of the instant update) and the Recalculate KPI menu (60 days)."""
        d0 = self._x_local_date(fields.Datetime.now()) - timedelta(days=days)
        win = dict(period_starts(d0))
        start = min(win.values())
        agg = {}
        for a in self._x_activities([('x_tgl_selesai', '>=', self._x_utc(start))]):
            for per, st in period_starts(self._x_local_date(a.x_tgl_selesai)):
                if st >= win[per]:
                    self._x_add(agg, (per, st, a.x_tahap, a.x_user_id.id), a)
        rows = self.search([('x_tanggal', '>=', start)]).filtered(lambda r: r.x_tanggal >= win[r.x_periode])
        self._x_save(rows, agg)

    @api.model
    def action_x_recalculate(self):
        self.sudo()._x_recalculate(60)
        return {'type': 'ir.actions.client', 'tag': 'display_notification', 'params': {
            'title': 'KPI', 'message': 'KPI recalculated for the last 60 days.', 'type': 'success', 'sticky': False}}
