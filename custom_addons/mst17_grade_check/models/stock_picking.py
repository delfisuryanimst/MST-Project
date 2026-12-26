from markupsafe import Markup

from odoo import api, fields, models

from .stock_move import GRADES

DEPENDS = ['state', 'picking_type_id', 'move_ids.state', 'move_ids.quantity', 'move_ids.product_id'] + [
    'move_ids.' + g for g in GRADES]


class StockPicking(models.Model):
    _inherit = 'stock.picking'

    x_grade_mismatch = fields.Boolean('Grade Mismatch', compute='_compute_x_grade_mismatch')
    x_grade_mismatch_lines = fields.Html('Grade Mismatch Lines', compute='_compute_x_grade_mismatch', sanitize=False)

    def _x_grade_scope(self):
        """WH/IN Receipts of warehouse WH (also customer returns that come in there)."""
        pt = self.picking_type_id
        return pt.code == 'incoming' and pt.name == 'Receipts' and pt.warehouse_id.code == 'WH' \
            and self.state not in ('done', 'cancel')

    @api.depends(*DEPENDS, 'move_ids.sequence')
    def _compute_x_grade_mismatch(self):
        for rec in self:
            rows = []
            if rec._x_grade_scope():
                moves = rec.move_ids_without_package.sorted(lambda m: (m.sequence, m.id or 0))
                for no, m in enumerate(moves, 1):
                    if not m._x_grade_checked():
                        continue
                    diff = m.quantity - m._x_grade_total()
                    if abs(diff) > 0.01:
                        rows.append(Markup('<li>Line %s (%s): <b>%s %s</b></li>') % (
                            no, m.product_id.default_code or m.product_id.name,
                            '{:,.2f}'.format(abs(diff)).rstrip('0').rstrip('.'), 'short' if diff > 0 else 'over'))
            more = Markup('<li>... and %s more lines</li>') % (len(rows) - 10) if len(rows) > 10 else Markup('')
            rec.x_grade_mismatch = bool(rows)
            rec.x_grade_mismatch_lines = Markup('<ul class="mb-0">%s%s</ul>') % (Markup('').join(rows[:10]), more) if rows else False
