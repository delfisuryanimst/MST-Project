from odoo import api, fields, models

from .hakatex_po import VENDOR_REF


class GreigeMixin(models.AbstractModel):
    _name = 'x_greige_mixin'
    _description = 'Greige input per Hakatex PO'

    x_name = fields.Char('Description')
    x_hk_po_id = fields.Many2one('x_hakatex_po', 'Purchase Order', ondelete='restrict')
    x_po_id = fields.Many2one('purchase.order', 'Purchase Order (linked)', ondelete='set null')
    x_po_name = fields.Char('PO Number (typed)')
    x_po_check = fields.Selection([
        ('ok', 'OK'), ('not_found', 'PO not found'), ('not_hakatex', 'Not a Hakatex PO'), ('empty', 'Empty')],
        'PO Check', compute='_compute_x_po_check')
    x_note = fields.Char('Notes')

    def _x_po_number(self):
        return (self.x_hk_po_id.x_name or self.x_po_name or '').strip()

    @api.depends('x_po_name', 'x_hk_po_id')
    def _compute_x_po_check(self):
        for rec in self:
            number = rec._x_po_number()
            po = number and self.env['purchase.order'].sudo().search([('name', '=ilike', number)], limit=1)
            if not number:
                rec.x_po_check = 'empty'
            elif not po:
                rec.x_po_check = 'not_found'
            elif po.partner_id.commercial_partner_id.ref != VENDOR_REF or po.state not in ('purchase', 'done'):
                rec.x_po_check = 'not_hakatex'
            else:
                rec.x_po_check = 'ok'


class GreigeBGrade(models.Model):
    _name = 'x_greige_bgrade'
    _inherit = 'x_greige_mixin'
    _description = 'Greige B Grade (Hakatex)'
    _order = 'id'

    x_po_products = fields.Many2many(related='x_hk_po_id.x_product_ids', string='PO Products')
    x_product_id = fields.Many2one('product.product', 'Product', required=True, ondelete='restrict')
    x_qty = fields.Float('Greige B Grade Qty')


class GreigeManual(models.Model):
    _name = 'x_greige_manual'
    _inherit = 'x_greige_mixin'
    _description = 'Greige Usage Manual (Hakatex)'
    _order = 'id'

    x_qty = fields.Float('Greige Qty (m)')
