from odoo import fields, models

KATEGORI = [(k, k) for k in ('Benang', 'Greige', 'PFP', 'Denim', 'FG', 'Makloon')]


class PriceIndexBase(models.Model):
    _name = 'x_pi_base'
    _description = 'Price Index - Base Price 2025'
    _order = 'x_tipe, x_kategori, x_kunci'
    _rec_name = 'x_kunci'

    x_name = fields.Char('Name')
    x_tipe = fields.Selection([
        ('used', '1. Already used'), ('pareto', '2. Pareto Accounting'),
        ('gp_item', '3. PO 2025 GP - item'), ('gp_makloon', '3. PO 2025 GP - makloon')], 'Type', required=True)
    x_kategori = fields.Selection(KATEGORI, 'Category')
    x_kunci = fields.Char('Key (article)', required=True, index=True)
    x_vendor = fields.Char('Vendor')
    x_uom = fields.Char('UoM')
    x_jasa = fields.Char('Service')
    x_proses = fields.Char('Process')
    x_harga = fields.Float('Base Price 2025', required=True)
    x_n = fields.Integer('# PO Lines 2025')
    x_urutan = fields.Integer('Sequence')
    x_sumber = fields.Char('Source')
    x_konv = fields.Boolean('Price per kg (convert)')


class PriceIndexConv(models.Model):
    _name = 'x_pi_conv'
    _description = 'Price Index - kg Conversion'
    _order = 'x_kunci'
    _rec_name = 'x_kunci'

    x_name = fields.Char('Name')
    x_kunci = fields.Char('Key (article + process)', required=True)
    x_faktor = fields.Float('kg per Unit', required=True)


class PriceIndexExclude(models.Model):
    _name = 'x_pi_exclude'
    _description = 'Price Index - Exclusion'
    _order = 'x_ref'
    _rec_name = 'x_ref'

    x_name = fields.Char('Name')
    x_ref = fields.Char('PO / Subcon Ref', required=True)
    x_harga = fields.Float('Price (empty = all lines)')
    x_alasan = fields.Char('Reason')
