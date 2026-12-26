from odoo import api, fields, models
from odoo.exceptions import UserError


class PurchaseOrder(models.Model):
    _inherit = 'purchase.order'

    x_mata_uang_valas_id = fields.Many2one('res.currency', 'Mata Uang Valas', compute='_compute_x_mata_uang_valas_id',
                                           store=True, readonly=False, copy=False)
    x_total_valas = fields.Monetary('Total Valas', compute='_compute_x_total_valas', currency_field='x_mata_uang_valas_id')

    @api.depends('partner_id')
    def _compute_x_mata_uang_valas_id(self):
        for po in self:
            p = po.partner_id.commercial_partner_id
            po.x_mata_uang_valas_id = p.x_mata_uang_valas_id if p.x_pakai_harga_valas else False

    @api.depends('order_line.x_subtotal_valas')
    def _compute_x_total_valas(self):
        for po in self:
            po.x_total_valas = sum(po.order_line.mapped('x_subtotal_valas'))

    def action_x_print_valas(self):
        local = self.filtered(lambda o: not o.x_mata_uang_valas_id)
        if local:
            raise UserError('%s tidak memakai harga valas. Gunakan Print > Purchase Order untuk PO lokal (Rupiah).'
                            % ', '.join(local.mapped('name')))
        return self.env.ref('mst17_po_valas.action_report_po_valas').report_action(self)

    def action_x_set_valas_currency(self):
        """Fill Mata Uang Valas on older POs from the vendor."""
        if not self.env.user.has_group('mst17_po_valas.group_valas_price'):
            raise UserError('Only the group "Valas Price" can set the Valas currency.')
        vendor = lambda o: o.partner_id.commercial_partner_id
        done = self.filtered('x_mata_uang_valas_id')
        cancel = (self - done).filtered(lambda o: o.state == 'cancel')
        not_valas = (self - done - cancel).filtered(lambda o: not vendor(o).x_pakai_harga_valas)
        no_cur = (self - done - cancel - not_valas).filtered(lambda o: not vendor(o).x_mata_uang_valas_id)
        todo = self - done - cancel - not_valas - no_cur
        for cur in todo.partner_id.commercial_partner_id.x_mata_uang_valas_id:
            todo.filtered(lambda o: vendor(o).x_mata_uang_valas_id == cur).write({'x_mata_uang_valas_id': cur.id})
        names = lambda ps: ', '.join(ps.mapped('name')[:20]) + (' dan %s lainnya' % (len(ps) - 20) if len(ps) > 20 else '')
        msg = ['%s PO diisi Mata Uang Valas.' % len(todo)]
        for ps, why in ((done, 'sudah terisi'), (not_valas, 'vendor tidak dicentang Pakai Harga Valas'),
                        (no_cur, 'vendor belum punya Mata Uang Valas'), (cancel, 'PO Cancel')):
            if ps:
                msg.append('%s PO dilewati karena %s: %s.' % (len(ps), why, names(ps)))
        return {'type': 'ir.actions.client', 'tag': 'display_notification', 'params': {
            'title': 'Set Valas Currency', 'message': ' '.join(msg), 'type': 'success' if todo else 'warning',
            'sticky': bool(self - todo), 'next': {'type': 'ir.actions.act_window_close'}}}


class PurchaseOrderLine(models.Model):
    _inherit = 'purchase.order.line'

    x_mata_uang_valas_id = fields.Many2one(related='order_id.x_mata_uang_valas_id', string='Mata Uang Valas')
    x_harga_valas = fields.Monetary('Harga Valas', currency_field='x_mata_uang_valas_id')
    x_subtotal_valas = fields.Monetary('Subtotal Valas', compute='_compute_x_subtotal_valas', currency_field='x_mata_uang_valas_id')
    x_rasio_valas = fields.Float('Rp per 1 Valas', compute='_compute_x_rasio_valas')

    @api.depends('product_qty', 'x_harga_valas')
    def _compute_x_subtotal_valas(self):
        for line in self:
            line.x_subtotal_valas = line.product_qty * line.x_harga_valas

    @api.depends('price_unit', 'x_harga_valas')
    def _compute_x_rasio_valas(self):
        for line in self:
            line.x_rasio_valas = line.price_unit / line.x_harga_valas if line.x_harga_valas else 0.0
