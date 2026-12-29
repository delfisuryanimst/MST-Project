from odoo import fields, models
from odoo.exceptions import UserError

from . import price_index_core as core
from .price_index_config import KATEGORI


class PriceIndexReport(models.Model):
    _name = 'x_pi_report'
    _description = 'Price Index'
    _order = 'x_date_from desc, id desc'
    _rec_name = 'x_name'

    x_name = fields.Char('Name')
    x_date_from = fields.Date('Period From', required=True)
    x_date_to = fields.Date('Period To', required=True)
    x_state = fields.Selection([('draft', 'Draft'), ('done', 'Calculated')], 'Status', default='draft')
    x_catatan = fields.Text('Notes')
    x_skip = fields.Text('Lines Not Counted (summary)', readonly=True)
    x_dihitung_at = fields.Datetime('Calculated On', readonly=True)
    x_dihitung_by = fields.Many2one('res.users', 'Calculated By', readonly=True, ondelete='set null')
    x_n_line = fields.Integer('# Lines', readonly=True)
    x_n_hit = fields.Integer('# Lines Counted', readonly=True)
    x_n_new = fields.Integer('# New Products (no 2025 price)', readonly=True)
    x_pi_avg = fields.Float('Price Index (average)', readonly=True)
    x_pi_benang = fields.Float('PI Benang', readonly=True)
    x_pi_greige = fields.Float('PI Greige', readonly=True)
    x_pi_pfp = fields.Float('PI PFP', readonly=True)
    x_pi_denim = fields.Float('PI Denim', readonly=True)
    x_pi_fg = fields.Float('PI FG', readonly=True)
    x_pi_makloon = fields.Float('PI Makloon', readonly=True)
    x_line_ids = fields.One2many('x_pi_line', 'x_report_id', 'Lines')
    x_month_ids = fields.One2many('x_pi_month', 'x_report_id', 'Months')

    def action_x_calculate(self):
        self.ensure_one()
        # The source data is read with sudo, so check the user on this record first.
        self.check_access_rights('write')
        self.check_access_rule('write')
        if not self.x_date_from or not self.x_date_to or self.x_date_to < self.x_date_from:
            raise UserError('Fill in Period From and Period To first.')
        rows, skip = core.compute(core.fetch(self.env, self.x_date_from, self.x_date_to))
        month_vals = self._x_month_vals(rows)

        report = self.sudo()
        report.x_line_ids.unlink()
        report.x_month_ids.unlink()
        self.env['x_pi_line'].sudo().create([self._x_line_vals(x) for x in rows])
        self.env['x_pi_month'].sudo().create(month_vals)
        vals = {
            'x_name': 'Price Index %s - %s' % tuple(d.strftime('%d %b %Y') for d in (self.x_date_from, self.x_date_to)),
            'x_state': 'done', 'x_dihitung_at': fields.Datetime.now(), 'x_dihitung_by': self.env.uid,
            'x_n_line': len(rows), 'x_n_hit': sum(x['hit'] for x in rows), 'x_n_new': sum(not x['base'] for x in rows),
            'x_pi_avg': core.average([m['x_pi_avg'] for m in month_vals]),
            'x_skip': '\n'.join('%s: %d' % item for item in sorted(skip.items())),
        }
        for kat in core.KATS:
            key = kat.lower()
            vals['x_pi_' + key] = core.average([m['x_pi_' + key] for m in month_vals if m['x_n_' + key]])
        report.write(vals)

    def _x_line_vals(self, x):
        return {
            'x_report_id': self.id, 'x_bulan': x['bulan'], 'x_tgl': x['tgl_wib'], 'x_kategori': x['kat'], 'x_po': x['po'],
            'x_purchase_id': x['po_id'], 'x_vendor_id': x['vendor_id'], 'x_vendor': x['vendor'], 'x_kunci': x['kunci'],
            'x_product_id': x['pid'], 'x_proses': x['proc'], 'x_jasa': x['jasa'], 'x_uom': x['uom'], 'x_qty': x['qty'],
            'x_harga': x['harga'], 'x_faktor': x['factor'], 'x_harga_pakai': x['use'], 'x_harga_dasar': x['base'] or 0.0,
            'x_sumber': x['source'], 'x_pi': x['pi'] or 0.0, 'x_grade': x['grade'], 'x_hit': x['hit'], 'x_alasan': x['reason']}

    def _x_month_vals(self, rows):
        result = []
        for month, kats in core.months(rows).items():
            vals = {'x_report_id': self.id, 'x_bulan': month, 'x_n_hit': sum(map(len, kats.values())),
                    'x_pi_avg': core.average([core.average(kats[k]) for k in core.KATS if k in kats])}
            for kat in core.KATS:
                values = kats.get(kat, [])
                vals.update({'x_n_' + kat.lower(): len(values), 'x_pi_' + kat.lower(): core.average(values)})
            result.append(vals)
        return result

    def action_x_lines(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window', 'name': 'Lines - %s' % (self.x_name or 'Price Index'), 'res_model': 'x_pi_line',
            'view_mode': 'tree,pivot', 'domain': [('x_report_id', '=', self.id)],
            'context': {'search_default_counted': 1, 'search_default_g_month': 1, 'search_default_g_kat': 1}}


class PriceIndexMonth(models.Model):
    _name = 'x_pi_month'
    _description = 'Price Index - Month'
    _order = 'x_bulan'
    _rec_name = 'x_bulan'

    x_name = fields.Char('Name')
    x_report_id = fields.Many2one('x_pi_report', 'Report', index=True, ondelete='cascade')
    x_bulan = fields.Char('Month')
    x_n_hit = fields.Integer('# Lines Counted')
    x_pi_avg = fields.Float('Price Index (average of categories)')
    x_pi_benang = fields.Float('PI Benang')
    x_n_benang = fields.Integer('# Benang')
    x_pi_greige = fields.Float('PI Greige')
    x_n_greige = fields.Integer('# Greige')
    x_pi_pfp = fields.Float('PI PFP')
    x_n_pfp = fields.Integer('# PFP')
    x_pi_denim = fields.Float('PI Denim')
    x_n_denim = fields.Integer('# Denim')
    x_pi_fg = fields.Float('PI FG')
    x_n_fg = fields.Integer('# FG')
    x_pi_makloon = fields.Float('PI Makloon')
    x_n_makloon = fields.Integer('# Makloon')


class PriceIndexLine(models.Model):
    _name = 'x_pi_line'
    _description = 'Price Index - Line'
    _order = 'x_bulan, x_kategori, x_po'
    _rec_name = 'x_po'

    x_name = fields.Char('Name')
    x_report_id = fields.Many2one('x_pi_report', 'Report', index=True, ondelete='cascade')
    x_bulan = fields.Char('Month', index=True)
    x_tgl = fields.Date('Last Receipt (WIB)')
    x_kategori = fields.Selection(KATEGORI, 'Category')
    x_po = fields.Char('PO / Subcon')
    x_purchase_id = fields.Many2one('purchase.order', 'Purchase Order', ondelete='set null')
    x_vendor_id = fields.Many2one('res.partner', 'Vendor', ondelete='set null')
    x_vendor = fields.Char('Vendor Name')
    x_kunci = fields.Char('Key (article)')
    x_product_id = fields.Many2one('product.product', 'Product', ondelete='set null')
    x_proses = fields.Char('Process')
    x_jasa = fields.Char('Service')
    x_uom = fields.Char('UoM')
    x_qty = fields.Float('Qty')
    x_harga = fields.Float('Price 2026')
    x_faktor = fields.Char('kg Factor Source')
    x_harga_pakai = fields.Float('Price 2026 Used (after kg conversion)')
    x_harga_dasar = fields.Float('Base Price 2025')
    x_sumber = fields.Char('Base Price Source')
    x_pi = fields.Float('Price Index')
    x_grade = fields.Char('Denim Grade')
    x_hit = fields.Boolean('Counted')
    x_alasan = fields.Char('Reason Not Counted')
