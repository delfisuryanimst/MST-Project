from odoo import fields, models


class ReservedLog(models.Model):
    _name = 'x_reserved_log'
    _description = 'Reserved Recompute Log'
    _rec_name = 'x_name'
    _order = 'id desc'

    x_name = fields.Char('Roll')
    x_batch = fields.Char('Batch', index=True)
    x_status = fields.Selection([('preview', 'Preview'), ('applied', 'Applied'), ('reverted', 'Reverted')], 'Status', index=True)
    x_quant_id = fields.Many2one('stock.quant', 'Quant', ondelete='set null')
    x_product_id = fields.Many2one('product.product', 'Product', ondelete='set null')
    x_location_id = fields.Many2one('stock.location', 'Location', ondelete='set null')
    x_lot_id = fields.Many2one('stock.lot', 'Lot/Serial Number', ondelete='set null')
    x_on_hand = fields.Float('On Hand')
    x_reserved_now = fields.Float('Reserved Before')
    x_reserved_new = fields.Float('Reserved After')
    x_selisih = fields.Float('Difference')
    x_jenis = fields.Selection([('minus', 'Minus'), ('isi', '0 to filled'), ('nol', 'Filled to 0'), ('lain', 'Other')], 'Type')
    x_dokumen = fields.Char('Holding Documents')
