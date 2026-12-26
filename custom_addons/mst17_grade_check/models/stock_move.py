from odoo import api, fields, models

GRADES = ('qty_a0', 'qty_as', 'qty_b0', 'qty_a2', 'qty_a1', 'qty_bs')


class StockMove(models.Model):
    _inherit = 'stock.move'

    x_grade_difference = fields.Float('Grade Difference', compute='_compute_x_grade_difference')

    @api.depends('quantity', *GRADES)
    def _compute_x_grade_difference(self):
        for m in self:
            m.x_grade_difference = round(m.quantity - m._x_grade_total(), 2)

    def _x_grade_total(self):
        return sum(self[f] for f in GRADES)

    def _x_grade_checked(self):
        """Lines the check applies to: open, lot-tracked, already received (Quantity > 0)."""
        return self.filtered(lambda m: m.state not in ('done', 'cancel') and m.product_id.tracking == 'lot' and m.quantity)
