from odoo import fields, models


class ResPartner(models.Model):
    _inherit = 'res.partner'

    x_is_valas_price = fields.Boolean('Use Foreign Currency Price on PO')
    x_valas_currency_id = fields.Many2one('res.currency', 'Default Foreign Currency')
