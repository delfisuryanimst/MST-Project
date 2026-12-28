from odoo import api, fields, models


class QcRollPause(models.Model):
    _name = 'x_qc_roll_pause'
    _description = 'QC Pause'
    _rec_name = 'x_name'
    _order = 'x_mulai'

    x_name = fields.Char('Name')
    x_activity_id = fields.Many2one('x_qc_roll_activity', 'Activity', required=True, ondelete='cascade', index=True)
    x_line_id = fields.Many2one('sh.quality.check.line', 'QC Document', ondelete='cascade', index=True)
    x_user_id = fields.Many2one('res.users', 'Paused By', ondelete='set null')
    x_mulai = fields.Datetime('Pause', required=True)
    x_selesai = fields.Datetime('Resume')
    x_durasi = fields.Float('Duration (min)', compute='_compute_x_durasi', store=True)
    x_tahap = fields.Selection(related='x_activity_id.x_tahap', string='Stage')
    x_act_state = fields.Selection(related='x_activity_id.x_state', string='Activity Status')
    x_reset_no = fields.Integer(related='x_activity_id.x_reset_no', string='Reset No')

    @api.depends('x_mulai', 'x_selesai')
    def _compute_x_durasi(self):
        for rec in self:
            ok = rec.x_mulai and rec.x_selesai
            rec.x_durasi = (rec.x_selesai - rec.x_mulai).total_seconds() / 60.0 if ok else 0.0
