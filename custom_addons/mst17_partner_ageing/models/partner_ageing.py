from odoo import api, fields, models
from odoo.exceptions import UserError

from . import ageing_core as core


class PartnerAgeing(models.Model):
    _name = 'x_partner_ageing'
    _description = 'Partner Ageing (MST)'
    _order = 'id'
    _rec_name = 'x_name'

    x_name = fields.Char('Name')
    x_jenis = fields.Selection([('piutang', 'Receivable (Customer)'), ('hutang', 'Payable (Vendor)')], 'Type', required=True)
    x_tanggal = fields.Date('As of Date', required=True)
    x_state = fields.Selection([('draft', 'Draft'), ('done', 'Calculated')], 'Status', default='draft')
    x_dihitung_at = fields.Datetime('Calculated At', readonly=True)
    x_dihitung_by = fields.Many2one('res.users', 'Calculated By', readonly=True)
    x_jumlah = fields.Integer('Number of Lines', readonly=True)
    x_jumlah_partner = fields.Integer('Number of Partners', readonly=True)
    x_total = fields.Float('Total Amount Due', readonly=True)
    x_catatan = fields.Text('Notes')
    x_line_ids = fields.One2many('x_partner_ageing_line', 'x_ageing_id', 'Lines')
    x_rekap_ids = fields.One2many('x_partner_ageing_rekap', 'x_ageing_id', 'Summary')

    def action_x_calculate(self):
        self.ensure_one()
        # The journal items are read with sudo, so check the user on this record first.
        self.check_access_rights('write')
        self.check_access_rule('write')
        if not self.x_tanggal or not self.x_jenis:
            raise UserError('Please fill in Type and As of Date first.')
        receivable = self.x_jenis == 'piutang'
        lines, partials, partners = core.fetch(self.env, self.x_tanggal, receivable)
        rows = core.compute(lines, partials, partners, self.x_tanggal, receivable)
        rekap = core.summary(rows, dict(line['partner_id'] for line in lines))

        report = self.sudo()
        report.x_line_ids.unlink()
        report.x_rekap_ids.unlink()
        common = {'x_ageing_id': self.id, 'x_jenis': self.x_jenis, 'x_tanggal': self.x_tanggal}
        self.env['x_partner_ageing_line'].sudo().create([{**common, **row} for row in rows])
        self.env['x_partner_ageing_rekap'].sudo().create([{**common, **row} for row in rekap])
        report.write({
            'x_name': '%s as of %s' % ('Receivable' if receivable else 'Payable', self.x_tanggal.strftime('%d/%m/%Y')),
            'x_state': 'done', 'x_dihitung_at': fields.Datetime.now(), 'x_dihitung_by': self.env.uid,
            'x_jumlah': len(rows), 'x_jumlah_partner': len(rekap), 'x_total': sum(row['x_amount'] for row in rows)})

    def action_x_lines(self):
        return self._x_open('Detail', 'x_partner_ageing_line')

    def action_x_summary(self):
        return self._x_open('Summary per Partner', 'x_partner_ageing_rekap')

    def _x_open(self, title, model):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'name': '%s - %s' % (self.x_name or 'Partner Ageing', title), 'res_model': model,
                'view_mode': 'tree,pivot', 'domain': [('x_ageing_id', '=', self.id)]}


class PartnerAgeingRow(models.AbstractModel):
    _name = 'x_partner_ageing_row'
    _description = 'Partner Ageing (MST) - shared columns'

    x_ageing_id = fields.Many2one('x_partner_ageing', 'Ageing', index=True, ondelete='cascade')
    x_jenis = fields.Char('Type')
    x_tanggal = fields.Date('As of Date')
    x_partner_id = fields.Many2one('res.partner', 'Partner', index=True, ondelete='set null')
    x_group_name = fields.Char('Group Name')
    x_credit_limit = fields.Float('Credit Limit', compute='_compute_x_credit')
    x_credit_remaining = fields.Float('Credit Balance / Remaining', compute='_compute_x_credit')
    x_contact_ref = fields.Char('Contact ID')
    x_user_id = fields.Many2one('res.users', 'Sales Person')
    x_team_id = fields.Many2one('crm.team', 'Sales Team')
    x_amount = fields.Float('Amount Due')
    x_b_not_due = fields.Float('Not Due')
    x_b_0_30 = fields.Float('0 - 30')
    x_b_31_60 = fields.Float('31 - 60')
    x_b_61_90 = fields.Float('61 - 90')
    x_b_91_120 = fields.Float('91 - 120')
    x_b_121_180 = fields.Float('121 - 180')
    x_b_180 = fields.Float('180 +')

    @api.depends('x_partner_id', 'x_jenis')
    def _compute_x_credit(self):
        # remaining_limit is a field of the Impact credit limit module.
        has_remaining = 'remaining_limit' in self.env['res.partner']._fields
        for row in self:
            partner = row.x_partner_id if row.x_jenis == 'piutang' else False
            row.x_credit_limit = partner.credit_limit if partner else 0.0
            row.x_credit_remaining = partner.remaining_limit if partner and has_remaining else 0.0


class PartnerAgeingLine(models.Model):
    _name = 'x_partner_ageing_line'
    _inherit = 'x_partner_ageing_row'
    _description = 'Partner Ageing (MST) - Line'
    _order = 'id'
    _rec_name = 'x_name'

    x_name = fields.Char('Document No')
    x_move_line_id = fields.Many2one('account.move.line', 'Journal Item', ondelete='set null')
    x_move_id = fields.Many2one('account.move', 'Document', ondelete='set null')
    x_doc_date = fields.Date('Document Date')
    x_due_date = fields.Date('Due Date')
    x_hari = fields.Integer('Days Overdue')
    x_bucket = fields.Selection([
        ('not_due', 'Not Due'), ('0_30', '0 - 30'), ('31_60', '31 - 60'), ('61_90', '61 - 90'),
        ('91_120', '91 - 120'), ('121_180', '121 - 180'), ('180', '180 +')], 'Age')


class PartnerAgeingRekap(models.Model):
    _name = 'x_partner_ageing_rekap'
    _inherit = 'x_partner_ageing_row'
    _description = 'Partner Ageing (MST) - Summary per Partner'
    _order = 'id'
    _rec_name = 'x_name'

    x_name = fields.Char('Partner (name)')
    x_jumlah_dok = fields.Integer('Number of Documents')
    x_overdue = fields.Float('Total Overdue')
