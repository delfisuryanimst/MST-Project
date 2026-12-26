from markupsafe import Markup, escape

from odoo import api, fields, models
from odoo.exceptions import UserError

from .qc_activity import ROLL_TYPE, TAHAP
from .qc_kpi import WIB

STEP = [('none', 'None'), ('antre', 'Queued'), ('berjalan', 'Running'), ('selesai', 'Done'), ('na', 'N/A')]
FLOW = [('none', 'None'), ('todo', 'To Do'), ('rolling', 'Rolling'), ('pass', 'Pass'), ('fail', 'Fail')]
MANAGER = 'mst17_qc_kpi.group_qc_manager'


class QualityCheckLine(models.Model):
    _inherit = 'sh.quality.check.line'

    # Cancel Request QC owns this flag on live; declared here too so this module works alone
    x_cancelled = fields.Boolean('Cancelled', copy=False, readonly=True)
    x_roll_type = fields.Selection(ROLL_TYPE, 'Rolling Type', copy=False)
    x_activity_ids = fields.One2many('x_qc_roll_activity', 'x_line_id', 'QC Activities')
    x_pause_ids = fields.One2many('x_qc_roll_pause', 'x_line_id', 'Pause History')

    x_flow = fields.Selection(FLOW, 'Flow', compute='_compute_x_process')
    x_flow_gab = fields.Selection(FLOW, 'Flow (Inspect+Rolling)', compute='_compute_x_process')
    x_progress = fields.Float('Progress', compute='_compute_x_process')
    x_insp_state = fields.Selection(STEP, 'Inspect', compute='_compute_x_process')
    x_insp_user = fields.Many2one('res.users', 'Inspect Operator', compute='_compute_x_process')
    x_insp_start = fields.Datetime('Inspect Start', compute='_compute_x_process')
    x_insp_end = fields.Datetime('Inspect End', compute='_compute_x_process')
    x_insp_min = fields.Float('Inspect Duration (min)', compute='_compute_x_process')
    x_insp_qty = fields.Float('Inspect Qty (yd)', compute='_compute_x_process')
    x_insp_mph = fields.Float('Inspect Yards per Hour', compute='_compute_x_process')
    x_roll_state = fields.Selection(STEP, 'Rolling', compute='_compute_x_process')
    x_roll_user = fields.Many2one('res.users', 'Rolling Operator', compute='_compute_x_process')
    x_roll_start = fields.Datetime('Rolling Start', compute='_compute_x_process')
    x_roll_end = fields.Datetime('Rolling End', compute='_compute_x_process')
    x_roll_min = fields.Float('Rolling Duration (min)', compute='_compute_x_process')
    x_roll_qty = fields.Float('Rolling Qty (yd)', compute='_compute_x_process')
    x_roll_mph = fields.Float('Rolling Yards per Hour', compute='_compute_x_process')
    x_roll_open = fields.Boolean('Rolling Queued', compute='_compute_x_process')
    x_roll_mine = fields.Boolean('My Rolling Running', compute='_compute_x_process')
    x_is_mgr = fields.Boolean('Is QC Manager', compute='_compute_x_process')
    x_locked = fields.Boolean('Locked', compute='_compute_x_process')
    x_can_pause = fields.Boolean('Can Pause', compute='_compute_x_process')
    x_can_resume = fields.Boolean('Can Resume', compute='_compute_x_process')
    x_is_paused = fields.Boolean('Paused', compute='_compute_x_process')
    x_end_paused = fields.Boolean('Finished While Paused', compute='_compute_x_process')
    x_reset_count = fields.Integer('Reset Count', compute='_compute_x_process')
    x_reset_by = fields.Many2one('res.users', 'Last Reset By', compute='_compute_x_process')
    x_reset_date = fields.Datetime('Last Reset On', compute='_compute_x_process')
    x_lot_no = fields.Char('Lot No', compute='_compute_x_lot_parts')
    x_no_pcs = fields.Char('No Pcs', compute='_compute_x_lot_parts')

    @api.depends('stage', 'x_cancelled', 'x_activity_ids.x_state', 'x_activity_ids.x_tahap', 'x_activity_ids.x_paused',
                 'x_activity_ids.x_end_paused', 'x_activity_ids.x_qty', 'x_activity_ids.x_tgl_mulai',
                 'x_activity_ids.x_tgl_selesai', 'x_activity_ids.x_user_id', 'x_activity_ids.x_reset_no')
    @api.depends_context('uid')
    def _compute_x_process(self):
        """All Inspect/Rolling status fields from one read of the activities."""
        acts = self.env['x_qc_roll_activity'].sudo().search([('x_line_id', 'in', self.ids)]) if self.ids else []
        mgr = self.env.user.has_group(MANAGER)
        uid = self.env.uid
        for rec in self:
            mine = [a for a in acts if a.x_line_id.id == rec.id]
            live = [a for a in mine if a.x_state != 'batal']
            insp = [a for a in live if a.x_tahap in ('inspect', 'gabungan')][-1:]
            roll = [a for a in live if a.x_tahap == 'rolling']
            gab = any(a.x_tahap == 'gabungan' for a in live)
            sep = any(a.x_tahap != 'gabungan' for a in live)
            r_run = any(a.x_state == 'berjalan' for a in roll)
            r_que = any(a.x_state == 'antre' for a in roll)
            r_done = [a for a in roll if a.x_state == 'selesai']
            r_open = r_run or r_que
            flow = rec.stage if rec.stage in ('pass', 'fail') else ('rolling' if roll else 'todo')
            running = [a for a in mine if a.x_state == 'berjalan' and (mgr or a.x_user_id.id == uid)]
            started = sorted((a for a in roll if a.x_tgl_mulai), key=lambda a: a.x_tgl_mulai)
            resets = sorted((a for a in mine if a.x_reset_no > 0), key=lambda a: a.x_reset_no)[-1:]
            # progress: Inspect 25/50, Inspect+Rolling 50/100, Rolling queued 50, running 75, done 100
            p = 0.0
            for a in live:
                if a.x_tahap == 'gabungan':
                    p = max(p, {'berjalan': 50.0, 'selesai': 100.0}.get(a.x_state, 0.0))
                elif a.x_tahap == 'inspect':
                    p = max(p, {'berjalan': 25.0, 'selesai': 50.0}.get(a.x_state, 0.0))
            p = max(p, 75.0 if r_run else 50.0 if r_que else 100.0 if r_done else 0.0)
            r_qty = sum(a.x_qty for a in r_done)
            r_jam = sum(a.x_jam for a in r_done)
            rec.update({
                'x_flow': flow if sep else 'none',
                'x_flow_gab': flow if gab else 'none',
                'x_progress': p,
                'x_insp_state': insp[0].x_state if insp else 'none',
                'x_insp_user': insp[0].x_user_id if insp else False,
                'x_insp_start': insp[0].x_tgl_mulai if insp else False,
                'x_insp_end': insp[0].x_tgl_selesai if insp else False,
                'x_insp_min': insp[0].x_durasi if insp else 0.0,
                'x_insp_qty': insp[0].x_qty if insp else 0.0,
                'x_insp_mph': insp[0].x_mph if insp else 0.0,
                'x_roll_state': 'na' if gab else 'berjalan' if r_run else 'antre' if r_que else 'selesai' if r_done else 'none',
                'x_roll_user': started[0].x_user_id if started else False,
                'x_roll_start': started[0].x_tgl_mulai if started else False,
                'x_roll_end': False if r_open else max((a.x_tgl_selesai for a in r_done if a.x_tgl_selesai), default=False),
                'x_roll_min': 0.0 if r_open else sum(a.x_durasi for a in r_done),
                'x_roll_qty': r_qty,
                'x_roll_mph': r_qty / r_jam if r_jam else 0.0,
                'x_roll_open': r_que,
                'x_roll_mine': any(a.x_state == 'berjalan' and a.x_user_id.id == uid for a in roll),
                'x_is_mgr': mgr,
                'x_locked': flow == 'rolling' and sep and not mgr,
                'x_can_pause': any(not a.x_paused for a in running),
                'x_can_resume': any(a.x_paused for a in running),
                'x_is_paused': any(a.x_paused for a in mine),
                'x_end_paused': any(a.x_state == 'selesai' and a.x_end_paused for a in mine),
                'x_reset_count': resets[0].x_reset_no if resets else 0,
                'x_reset_by': resets[0].x_reset_by if resets else False,
                'x_reset_date': resets[0].x_reset_date if resets else False,
            })

    @api.depends('lot_id')
    def _compute_x_lot_parts(self):
        """Lot name P<PO>.<item>.<lot>.<pcs>.<yds*100>: Lot No = part 3, No Pcs = part 4; blank for other formats."""
        for rec in self:
            p = (rec.lot_id.name or '').split('.')
            ok = len(p) == 5
            rec.x_lot_no = str(int(p[2])) if ok and p[2].isdigit() else ''
            rec.x_no_pcs = str(int(p[3])) if ok and p[3].isdigit() else ''

    # ---------- automations ----------

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        lines.filtered(lambda l: l.stage == 'draft' and not l.x_cancelled)._x_queue_inspect()
        return lines

    def write(self, vals):
        res = super().write(vals)
        if vals.get('x_cancelled'):
            self._x_activities([('x_state', 'in', ['antre', 'berjalan'])]).write({'x_state': 'batal'})
        if 'stage' in vals:
            self._x_on_stage()
        return res

    def _x_activities(self, domain):
        return self.env['x_qc_roll_activity'].sudo().search([('x_line_id', 'in', self.ids)] + domain)

    def _x_queue_inspect(self):
        Act = self.env['x_qc_roll_activity'].sudo()
        busy = set(self._x_activities([('x_state', '!=', 'batal')]).x_line_id.ids)
        Act.create([{'x_line_id': l.id, 'x_lot_id': l.lot_id.id, 'x_tahap': 'inspect', 'x_state': 'antre',
                     'x_tgl_antre': fields.Datetime.now()} for l in self if l.id not in busy])

    def _x_on_stage(self):
        """Validate: Inspect result = stage (Inspect still running is closed, only Manager may).
        Reset to Draft: cancel all work, note it in chatter, queue a new Inspect."""
        now = fields.Datetime.now()
        mgr = self.env.user.has_group(MANAGER)
        for line in self:
            if line.stage == 'draft':
                if not line.x_cancelled:
                    line._x_reset(now)
                continue
            if line.stage not in ('pass', 'fail'):
                continue
            insp = line._x_activities([('x_tahap', 'in', ['inspect', 'gabungan']), ('x_state', 'in', ['berjalan', 'selesai'])])
            if not mgr and any(a.x_state == 'berjalan' for a in insp):
                raise UserError('Inspect is still running. Finish Inspect first, then Validate.')
            for act in insp:
                vals = {'x_hasil': line.stage}
                if act.x_state == 'berjalan':
                    vals.update(x_state='selesai', x_tgl_selesai=now)
                act.write(vals)

    def _x_reset(self, now):
        olds = self._x_activities([('x_state', '!=', 'batal')])
        n = max(self._x_activities([('x_reset_no', '>', 0)]).mapped('x_reset_no') or [0]) + 1
        names = dict(TAHAP)
        fmt = lambda d: (d + WIB).strftime('%d/%m/%Y %H:%M') if d else '-'
        res = ([a.x_hasil.capitalize() for a in olds if a.x_tahap in ('inspect', 'gabungan') and a.x_hasil] or ['-'])[-1]
        work = Markup('').join(
            Markup('<li>%s: %s, %s - %s, %.2f yd</li>') % (names.get(a.x_tahap), a.x_user_id.name or '-',
                                                          fmt(a.x_tgl_mulai), fmt(a.x_tgl_selesai), a.x_qty)
            for a in olds if a.x_state != 'antre') or Markup('<li>None</li>')
        body = Markup('<p><b>Reset #%d</b> by %s</p><p>Before reset: %s, Yard Counter %.2f, Pass Qty %.2f, Fail Qty %.2f, '
                      'Nilai Grading %.2f, %s</p><p>Cancelled work:</p><ul>%s</ul>') % (
            n, self.env.user.name, res, self.yard_counter_qty, self.pass_qty, self.qty_fail, self.nilai_grading,
            dict(ROLL_TYPE).get(self.x_roll_type, '-'), work)
        self.sudo().message_post(body=body, subtype_xmlid='mail.mt_note', author_id=self.env.user.partner_id.id)
        olds.write({'x_state': 'batal', 'x_reset_no': n, 'x_reset_by': self.env.uid, 'x_reset_date': now})
        self._x_queue_inspect()

    # ---------- buttons ----------

    def _x_check_start(self):
        if not self.x_roll_type:
            raise UserError('Choose the Rolling type first (Rolling to Rolling or Rolling to Platter).')
        if self.env['x_qc_roll_activity'].sudo().search_count([('x_user_id', '=', self.env.uid), ('x_state', '=', 'berjalan')]):
            raise UserError('Finish your running activity first.')

    def _x_queued_inspect(self):
        act = self._x_activities([('x_tahap', '=', 'inspect'), ('x_state', '=', 'antre')])[:1]
        if not act:
            raise UserError('No queued Inspect activity for this QC document.')
        return act

    def action_x_start_inspect(self):
        for line in self:
            act = line._x_queued_inspect()
            line._x_check_start()
            act.write({'x_state': 'berjalan', 'x_tgl_mulai': fields.Datetime.now(), 'x_user_id': self.env.uid})

    def action_x_start_inspect_rolling(self):
        for line in self:
            act = line._x_queued_inspect()
            line._x_check_start()
            act.write({'x_tahap': 'gabungan', 'x_state': 'berjalan', 'x_tgl_mulai': fields.Datetime.now(),
                       'x_user_id': self.env.uid, 'x_roll_type': line.x_roll_type})

    def action_x_finish_inspect(self):
        """Finish Inspect (or Inspect+Rolling); after Inspect alone, Rolling is queued."""
        for line in self:
            act = line._x_activities([('x_tahap', 'in', ['inspect', 'gabungan']), ('x_state', '=', 'berjalan')])[:1]
            if not act:
                raise UserError('No running Inspect activity for this QC document.')
            if line.yard_counter_qty <= 0:
                raise UserError('Fill Yard Counter Qty before finishing Inspect.')
            now = fields.Datetime.now()
            vals = {'x_state': 'selesai', 'x_tgl_selesai': now, 'x_qty': line.yard_counter_qty}
            if line.stage in ('pass', 'fail'):
                vals['x_hasil'] = line.stage
            act.write(vals)
            if act.x_tahap == 'inspect' and not line._x_activities([('x_tahap', '=', 'rolling'), ('x_state', '!=', 'batal')]):
                act.create({'x_line_id': line.id, 'x_lot_id': line.lot_id.id, 'x_tahap': 'rolling', 'x_state': 'antre',
                            'x_tgl_antre': now})

    def action_x_start_rolling(self):
        for line in self:
            line._x_check_start()
            act = line._x_activities([('x_tahap', '=', 'rolling'), ('x_state', '=', 'antre')])[:1]
            if not act:
                raise UserError('No Rolling is waiting for this QC document. Finish Inspect first.')
            act.write({'x_state': 'berjalan', 'x_tgl_mulai': fields.Datetime.now(), 'x_user_id': self.env.uid,
                       'x_roll_type': line.x_roll_type})

    def _x_my_running(self, extra=None):
        """Running work on this document: own work, or anyone's for the QC Manager."""
        dom = [('x_state', '=', 'berjalan')] + (extra or [])
        if not self.env.user.has_group(MANAGER):
            dom.append(('x_user_id', '=', self.env.uid))
        return self._x_activities(dom)[:1]

    def action_x_finish_rolling(self):
        for line in self:
            act = line._x_my_running([('x_tahap', '=', 'rolling')])
            if not act:
                raise UserError('You have no running Rolling on this QC document.')
            if line.yard_counter_qty <= 0:
                raise UserError('Fill Yard Counter Qty before finishing Rolling.')
            act.write({'x_state': 'selesai', 'x_tgl_selesai': fields.Datetime.now(), 'x_qty': line.yard_counter_qty})

    def action_x_pause(self):
        for line in self:
            act = line._x_my_running()
            if not act:
                raise UserError('You have no running work on this QC document.')
            if act.x_paused:
                raise UserError('This work is already paused.')
            self.env['x_qc_roll_pause'].sudo().create({'x_activity_id': act.id, 'x_line_id': line.id,
                                                       'x_user_id': self.env.uid, 'x_mulai': fields.Datetime.now()})

    def action_x_resume(self):
        for line in self:
            act = line._x_my_running()
            if not act:
                raise UserError('You have no running work on this QC document.')
            if not act.x_paused:
                raise UserError('This work is not paused.')
            act.x_pause_ids.filtered(lambda p: not p.x_selesai).write({'x_selesai': fields.Datetime.now()})
