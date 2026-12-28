from odoo import api, fields, models
from odoo.exceptions import ValidationError

TAHAP = [('inspect', 'Inspect'), ('rolling', 'Rolling'), ('gabungan', 'Inspect+Rolling')]
ROLL_TYPE = [('rr', 'Rolling to Rolling'), ('rp', 'Rolling to Platter')]
# fields whose change refreshes the operator KPI (automation 16 on .38)
KPI_FIELDS = {'x_state', 'x_tgl_selesai', 'x_qty', 'x_hasil', 'x_user_id', 'x_tahap', 'x_end_paused'}


class QcRollActivity(models.Model):
    _name = 'x_qc_roll_activity'
    _description = 'QC Activity'
    _rec_name = 'x_name'
    _order = 'id'

    x_name = fields.Char('Name', compute='_compute_x_name', store=True)
    x_line_id = fields.Many2one('sh.quality.check.line', 'QC Document', required=True, ondelete='cascade', index=True)
    x_lot_id = fields.Many2one('stock.lot', 'Lot', ondelete='restrict', index=True)
    x_product_id = fields.Many2one(related='x_line_id.product_id', store=True, string='Product')
    x_uom_id = fields.Many2one('uom.uom', 'UoM', ondelete='set null')
    x_tahap = fields.Selection(TAHAP, 'Stage', required=True)
    x_state = fields.Selection([('antre', 'Queued'), ('berjalan', 'Running'), ('selesai', 'Done'), ('batal', 'Cancelled')],
                               'Status', default='antre', index=True)
    x_roll_type = fields.Selection(ROLL_TYPE, 'Rolling Type')
    x_user_id = fields.Many2one('res.users', 'Operator', ondelete='set null', index=True)
    x_tgl_antre = fields.Datetime('Queued On')
    x_tgl_mulai = fields.Datetime('Start')
    x_tgl_selesai = fields.Datetime('End', index=True)
    x_qty = fields.Float('Qty (yd)')
    x_hasil = fields.Selection([('pass', 'Pass'), ('fail', 'Fail')], 'Result')
    x_antre = fields.Float('Waiting (min)', compute='_compute_x_antre', store=True)
    x_pause_ids = fields.One2many('x_qc_roll_pause', 'x_activity_id', 'Pauses')
    x_pause_min = fields.Float('Pause (min)', compute='_compute_x_pause_min', store=True)
    x_paused = fields.Boolean('Paused', compute='_compute_x_paused', store=True)
    x_end_paused = fields.Boolean('Finished While Paused', copy=False)
    x_durasi = fields.Float('Duration (min)', compute='_compute_x_durasi', store=True)
    x_jam = fields.Float('Hours', compute='_compute_x_jam', store=True)
    x_mph = fields.Float('Yards per Hour', compute='_compute_x_mph', store=True)
    x_reset_no = fields.Integer('Reset No', copy=False)
    x_reset_by = fields.Many2one('res.users', 'Reset By', ondelete='set null', copy=False)
    x_reset_date = fields.Datetime('Reset On', copy=False)

    @api.depends('x_line_id', 'x_lot_id', 'x_tahap')
    def _compute_x_name(self):
        names = dict(TAHAP)
        for rec in self:
            rec.x_name = '%s / %s' % (rec.x_line_id.name or rec.x_lot_id.name or '', names.get(rec.x_tahap) or '')

    @api.depends('x_tgl_antre', 'x_tgl_mulai')
    def _compute_x_antre(self):
        for rec in self:
            ok = rec.x_tgl_antre and rec.x_tgl_mulai
            rec.x_antre = (rec.x_tgl_mulai - rec.x_tgl_antre).total_seconds() / 60.0 if ok else 0.0

    @api.depends('x_tgl_selesai', 'x_pause_ids.x_mulai', 'x_pause_ids.x_selesai')
    def _compute_x_pause_min(self):
        for rec in self:
            t = 0.0
            for p in rec.x_pause_ids:
                end = p.x_selesai or rec.x_tgl_selesai
                if end and p.x_mulai and end > p.x_mulai:
                    t += (end - p.x_mulai).total_seconds() / 60.0
            rec.x_pause_min = t

    @api.depends('x_state', 'x_pause_ids.x_selesai')
    def _compute_x_paused(self):
        for rec in self:
            rec.x_paused = rec.x_state == 'berjalan' and any(not p.x_selesai for p in rec.x_pause_ids)

    @api.depends('x_tgl_mulai', 'x_tgl_selesai', 'x_pause_min')
    def _compute_x_durasi(self):
        for rec in self:
            ok = rec.x_tgl_mulai and rec.x_tgl_selesai
            rec.x_durasi = max(0.0, (rec.x_tgl_selesai - rec.x_tgl_mulai).total_seconds() / 60.0 - rec.x_pause_min) if ok else 0.0

    @api.depends('x_durasi')
    def _compute_x_jam(self):
        for rec in self:
            rec.x_jam = rec.x_durasi / 60.0

    @api.depends('x_qty', 'x_jam')
    def _compute_x_mph(self):
        for rec in self:
            rec.x_mph = rec.x_qty / rec.x_jam if rec.x_jam else 0.0

    @api.constrains('x_line_id', 'x_tahap', 'x_state')
    def _check_x_stage_order(self):
        """One activity per stage, Inspect+Rolling alone, Rolling only after Inspect is done (automation 11)."""
        for rec in self.filtered(lambda a: a.x_state != 'batal'):
            others = self.sudo().search([('x_line_id', '=', rec.x_line_id.id), ('x_state', '!=', 'batal'), ('id', '!=', rec.id)])
            if rec.x_tahap == 'gabungan':
                if others:
                    raise ValidationError('This QC document already has other activities, so it cannot be Inspect+Rolling.')
                continue
            if others.filtered(lambda a: a.x_tahap in ('gabungan', rec.x_tahap)):
                raise ValidationError('This QC document already has an activity for this stage.')
            if rec.x_tahap == 'rolling' and rec.x_state in ('berjalan', 'selesai') and not others.filtered(
                    lambda a: a.x_tahap == 'inspect' and a.x_state == 'selesai'):
                raise ValidationError('Rolling can only start after Inspect is finished for this QC document.')

    @api.model_create_multi
    def create(self, vals_list):
        recs = super().create(vals_list)
        recs._x_update_kpi()
        return recs

    def write(self, vals):
        res = super().write(vals)
        if 'x_state' in vals:
            self._x_close_pause()
        if KPI_FIELDS & set(vals):
            self._x_update_kpi()
        return res

    def _x_close_pause(self):
        """Work that stops while paused: close the open pause; if it was Finished, mark it (not counted in KPI)."""
        now = fields.Datetime.now()
        for rec in self.filtered(lambda a: a.x_state != 'berjalan'):
            open_pause = rec.x_pause_ids.filtered(lambda p: not p.x_selesai)
            if open_pause:
                open_pause.sudo().write({'x_selesai': rec.x_tgl_selesai or now})
                if rec.x_state == 'selesai':
                    rec.sudo().write({'x_end_paused': True})

    def _x_update_kpi(self):
        Kpi = self.env['x_qc_roll_kpi'].sudo()
        for rec in self.filtered(lambda a: a.x_user_id and a.x_tgl_selesai):
            Kpi._x_refresh_user(rec.x_user_id.id, Kpi._x_local_date(rec.x_tgl_selesai))
