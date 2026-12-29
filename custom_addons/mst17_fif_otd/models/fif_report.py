from odoo import fields, models
from odoo.exceptions import UserError

from . import fif_core as core

KELOMPOK = {'mst': 'MST', 'sl': 'SL Agent', 'mls': 'MLS Agent'}


class FifReport(models.Model):
    _name = 'x_fif_report'
    _description = 'Report FIF & OTD'
    _order = 'id'
    _rec_name = 'x_name'

    x_name = fields.Char('Name')
    x_date_from = fields.Date('Period From', required=True)
    x_date_to = fields.Date('Period To', required=True)
    x_kelompok = fields.Selection([('mst', 'MST (excl. SL & MLS)'), ('sl', 'SL Agent'), ('mls', 'MLS Agent (MTX)')], 'Group', required=True)
    x_state = fields.Selection([('draft', 'Draft'), ('done', 'Calculated')], 'Status', default='draft')
    x_dihitung_at = fields.Datetime('Calculated At', readonly=True)
    x_dihitung_by = fields.Many2one('res.users', 'Calculated By', readonly=True)
    x_catatan = fields.Text('Notes')
    x_total = fields.Integer('# Total SO line', readonly=True)
    x_fif100 = fields.Integer('# FIF >= 100%', readonly=True)
    x_fiflt100 = fields.Integer('# FIF < 100%', readonly=True)
    x_selesai = fields.Integer('# FIF < 100% Considered Complete (no BO)', readonly=True)
    x_bo = fields.Integer('# FIF < 100% with BO', readonly=True)
    x_otd1 = fields.Integer('# OTD 1 (100%)', readonly=True)
    x_otd2 = fields.Integer('# OTD 2 (100%)', readonly=True)
    x_otdlast = fields.Integer('# OTD Last', readonly=True)
    x_fif100_pct = fields.Float('% FIF >= 100%', readonly=True)
    x_fiflt100_pct = fields.Float('% FIF < 100%', readonly=True)
    x_selesai_pct = fields.Float('% Considered Complete', readonly=True)
    x_otd1_pct = fields.Float('% OTD 1', readonly=True)
    x_otd2_pct = fields.Float('% OTD 2', readonly=True)
    x_otdlast_pct = fields.Float('% OTD Last', readonly=True)
    x_qty_req = fields.Float('Qty Requested', readonly=True)
    x_qty_first = fields.Float('Qty First Delivery (FIF)', readonly=True)
    x_qty_bo1 = fields.Float('Qty BO 1', readonly=True)
    x_qty_bo2 = fields.Float('Qty BO 2', readonly=True)
    x_qty_last = fields.Float('Qty Last', readonly=True)
    x_fif_qty_pct = fields.Float('% FIF Qty Plan vs Actual', readonly=True)
    x_line_ids = fields.One2many('x_fif_line', 'x_report_id', 'Lines')

    def action_x_calculate(self):
        self.ensure_one()
        # The orders are read with sudo, so check the user on this record first.
        self.check_access_rights('write')
        self.check_access_rule('write')
        if not self.x_date_from or not self.x_date_to or not self.x_kelompok or self.x_date_to < self.x_date_from:
            raise UserError('Please fill in Period From, Period To and Group first.')
        rows = core.compute(core.fetch(self.env, self.x_date_from, self.x_kelompok), self.x_date_from, self.x_date_to)
        report = self.sudo()
        report.x_line_ids.unlink()
        self.env['x_fif_line'].sudo().create([{'x_report_id': self.id, **row} for row in rows])
        report.write({
            **core.totals(rows), 'x_state': 'done', 'x_dihitung_at': fields.Datetime.now(), 'x_dihitung_by': self.env.uid,
            'x_name': 'FIF %s - %s to %s' % (KELOMPOK[self.x_kelompok], self.x_date_from.strftime('%d/%m/%Y'), self.x_date_to.strftime('%d/%m/%Y'))})

    def action_x_lines(self):
        return self._x_open_lines('Detail SO Line', 'tree,pivot,graph')

    def action_x_customers(self):
        return self._x_open_lines('Customer Table', 'pivot,tree,graph')

    def _x_open_lines(self, title, view_mode):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'name': '%s - %s' % (self.x_name or 'FIF', title), 'res_model': 'x_fif_line',
                'view_mode': view_mode, 'domain': [('x_report_id', '=', self.id)]}


class FifLine(models.Model):
    _name = 'x_fif_line'
    _description = 'Report FIF & OTD - Line'
    _order = 'id'
    _rec_name = 'x_name'

    x_name = fields.Char('SO Number')
    x_report_id = fields.Many2one('x_fif_report', 'Report', index=True, ondelete='cascade')
    x_order_id = fields.Many2one('sale.order', 'Sales Order')
    x_sale_line_id = fields.Many2one('sale.order.line', 'SO Line')
    x_mto = fields.Char('MTO/MTS')
    x_product_id = fields.Many2one('product.product', 'Product')
    x_partner_id = fields.Many2one('res.partner', 'Customer', index=True)
    x_team_id = fields.Many2one('crm.team', 'Sales Team')
    x_user_id = fields.Many2one('res.users', 'Salesperson')
    x_po_date = fields.Date('Customer PO Date')
    x_req_date = fields.Date('Customer Req Delivery Date')
    x_lt = fields.Integer('PO - Target L/T (days)')
    x_req_qty = fields.Float('Requested Qty')
    x_last_date = fields.Date('Last Delivery Date (SO)')
    x_last_month = fields.Char('Last Delivery Month')
    x_fif_qty = fields.Float('FIF (Qty)')
    x_qty_delivered = fields.Float('Total Qty Delivered (Odoo)')
    x_first_date = fields.Date('First Delivery Date')
    x_first_qty = fields.Float('First Delivery Qty')
    x_fif_pct = fields.Float('FIF (%)')
    x_sisa = fields.Float('Remaining Qty')
    x_first_status = fields.Char('First Delivery Status')
    x_bo1_date = fields.Date('BO 1 Date')
    x_second_date = fields.Date('Second Delivery Date')
    x_second_qty = fields.Float('Second Delivery Qty')
    x_sisa_bo1 = fields.Float('Remaining Qty BO 1')
    x_otd1_txt = fields.Char('OTD 1 (%)')
    x_second_status = fields.Char('Second Delivery Status')
    x_bo2_date = fields.Date('BO 2 Date')
    x_third_date = fields.Date('Third Delivery Date')
    x_third_qty = fields.Float('Third Delivery Qty')
    x_sisa_bo2 = fields.Float('Remaining Qty BO 2')
    x_otd2_txt = fields.Char('OTD 2 (%)')
    x_third_status = fields.Char('Third Delivery Status')
    x_total_actual = fields.Float('Total Delivery Qty (Actual)')
    x_otdlast_txt = fields.Char('OTD Last (%)')
    x_fif_final = fields.Float('FIF Final (%)')
    x_otd_final_txt = fields.Char('OTD Final (%)')
    x_last_line_date = fields.Date('Last Delivery Date (Line)')
    x_hasil = fields.Selection([('fif100', 'FIF >= 100%'), ('selesai', 'FIF < 100% Considered Complete'), ('otd1', 'OTD 1'), ('otd2', 'OTD 2'), ('otdlast', 'OTD Last'), ('bo0', 'BO without OTD')], 'Result')
    x_n = fields.Integer('# SO line')
    x_n_fif100 = fields.Integer('# FIF >= 100%')
    x_n_fiflt100 = fields.Integer('# FIF < 100%')
    x_n_selesai = fields.Integer('# Considered Complete')
    x_n_otd1 = fields.Integer('# OTD 1')
    x_n_otd2 = fields.Integer('# OTD 2')
    x_n_otdlast = fields.Integer('# OTD Last')
