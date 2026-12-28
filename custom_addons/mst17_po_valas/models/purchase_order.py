from odoo import api, fields, models
from odoo.exceptions import UserError


class PurchaseOrder(models.Model):
    _inherit = 'purchase.order'

    x_valas_currency_id = fields.Many2one('res.currency', 'Foreign Currency', compute='_compute_x_valas_currency_id',
                                           store=True, readonly=False, copy=False)
    x_valas_total = fields.Monetary('Foreign Currency Total', compute='_compute_x_valas_total', currency_field='x_valas_currency_id')

    @api.depends('partner_id')
    def _compute_x_valas_currency_id(self):
        for po in self:
            p = po.partner_id.commercial_partner_id
            po.x_valas_currency_id = p.x_valas_currency_id if p.x_is_valas_price else False

    @api.depends('order_line.x_valas_subtotal')
    def _compute_x_valas_total(self):
        for po in self:
            po.x_valas_total = sum(po.order_line.mapped('x_valas_subtotal'))

    def action_x_print_valas(self):
        local = self.filtered(lambda o: not o.x_valas_currency_id)
        if local:
            raise UserError('%s tidak memakai harga valas. Gunakan Print > Purchase Order untuk PO lokal (Rupiah).'
                            % ', '.join(local.mapped('name')))
        return self.env.ref('mst17_po_valas.action_report_po_valas').report_action(self)

    def action_x_set_valas_currency(self):
        """Fill Foreign Currency on older POs from the vendor."""
        if not self.env.user.has_group('mst17_po_valas.group_valas_price'):
            raise UserError('Only the group "Valas Price" can set the Valas currency.')
        vendor = lambda o: o.partner_id.commercial_partner_id
        done = self.filtered('x_valas_currency_id')
        cancel = (self - done).filtered(lambda o: o.state == 'cancel')
        not_valas = (self - done - cancel).filtered(lambda o: not vendor(o).x_is_valas_price)
        no_cur = (self - done - cancel - not_valas).filtered(lambda o: not vendor(o).x_valas_currency_id)
        todo = self - done - cancel - not_valas - no_cur
        for cur in todo.partner_id.commercial_partner_id.x_valas_currency_id:
            todo.filtered(lambda o: vendor(o).x_valas_currency_id == cur).write({'x_valas_currency_id': cur.id})
        names = lambda ps: ', '.join(ps.mapped('name')[:20]) + (' dan %s lainnya' % (len(ps) - 20) if len(ps) > 20 else '')
        msg = ['%s PO diisi Foreign Currency.' % len(todo)]
        for ps, why in ((done, 'sudah terisi'), (not_valas, 'vendor tidak dicentang Use Foreign Currency Price'),
                        (no_cur, 'vendor belum punya Default Foreign Currency'), (cancel, 'PO Cancel')):
            if ps:
                msg.append('%s PO dilewati karena %s: %s.' % (len(ps), why, names(ps)))
        return {'type': 'ir.actions.client', 'tag': 'display_notification', 'params': {
            'title': 'Set Valas Currency', 'message': ' '.join(msg), 'type': 'success' if todo else 'warning',
            'sticky': bool(self - todo), 'next': {'type': 'ir.actions.act_window_close'}}}


class PurchaseOrderLine(models.Model):
    _inherit = 'purchase.order.line'

    x_valas_currency_id = fields.Many2one(related='order_id.x_valas_currency_id', string='Foreign Currency')
    x_valas_price = fields.Monetary('Foreign Currency Price', currency_field='x_valas_currency_id')
    x_valas_subtotal = fields.Monetary('Foreign Currency Subtotal', compute='_compute_x_valas_subtotal', currency_field='x_valas_currency_id')
    x_rasio_valas = fields.Float('Rp per 1 Valas', compute='_compute_x_rasio_valas')

    @api.depends('product_qty', 'x_valas_price')
    def _compute_x_valas_subtotal(self):
        for line in self:
            line.x_valas_subtotal = line.product_qty * line.x_valas_price

    @api.depends('price_unit', 'x_valas_price')
    def _compute_x_rasio_valas(self):
        for line in self:
            line.x_rasio_valas = line.price_unit / line.x_valas_price if line.x_valas_price else 0.0
