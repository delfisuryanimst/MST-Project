from odoo import fields, models


class ResPartner(models.Model):
    _inherit = 'res.partner'

    x_pakai_harga_valas = fields.Boolean('Pakai Harga Valas di PO')
    x_mata_uang_valas_id = fields.Many2one('res.currency', 'Mata Uang Valas Default')
