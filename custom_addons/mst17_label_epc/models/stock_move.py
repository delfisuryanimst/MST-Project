from odoo import api, fields, models


class StockMove(models.Model):
    _inherit = 'stock.move'

    x_roll_info = fields.Char('Rolls Entered', compute='_compute_x_roll_info')

    @api.depends('picking_id', 'product_id')
    def _compute_x_roll_info(self):
        rolls = {(picking, product): (count, qty) for picking, product, count, qty in self.env['x_label_line'].sudo()._read_group(
            [('x_picking_id', 'in', self.picking_id.ids), ('x_batch_id.x_jenis', 'in', ('input', 'masuk')),
             ('x_status', 'in', ('ok', 'warn'))], ['x_picking_id', 'x_product_id'], ['__count', 'x_qty:sum'])}
        for move in self:
            count, qty = rolls.get((move.picking_id._origin, move.product_id._origin), (0, 0))
            move.x_roll_info = '%s rolls | %s y' % (count, '{:,.2f}'.format(qty)) if count else ''

    def action_x_roll_input(self):
        """Roll Input for one line of the receipt: the product is fixed."""
        self.ensure_one()
        batch = self.picking_id._x_input_batch()
        batch.write({'x_qc_product_id': self.product_id.id, 'x_qc_lock': True})
        if not batch.x_qc_is_bgrade:
            batch.x_qc_item_a_id = False
        return batch._x_open()
