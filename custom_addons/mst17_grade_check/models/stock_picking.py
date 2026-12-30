from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import UserError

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

    def _x_grade_rows(self):
        """[(line number, product, '20 short')] of the lines whose grades do not add up to Quantity."""
        rows = []
        if self._x_grade_scope():
            moves = self.move_ids_without_package.sorted(lambda m: (m.sequence, m.id or 0))
            for no, m in enumerate(moves, 1):
                diff = m.quantity - m._x_grade_total() if m._x_grade_checked() else 0
                if abs(diff) > 0.01:
                    qty = '{:,.2f}'.format(abs(diff)).rstrip('0').rstrip('.')
                    rows.append((no, m.product_id.default_code or m.product_id.name, '%s %s' % (qty, 'short' if diff > 0 else 'over')))
        return rows

    def _x_check_grades(self):
        """Stop when a receipt is Not Valid. Nothing of the selection is validated then."""
        wrong = ['- %s: %s' % (rec.name, ', '.join('line %s (%s) %s' % row for row in rows[:3]) + (', ...' if len(rows) > 3 else ''))
                 for rec in self for rows in [rec._x_grade_rows()] if rows]
        if wrong:
            more = ['- ... and %s more receipts' % (len(wrong) - 10)] if len(wrong) > 10 else []
            raise UserError(_('Grade total must equal Quantity. Nothing was validated. Fix these receipts, or leave them out of the selection:')
                            + '\n' + '\n'.join(wrong[:10] + more))

    @api.depends(*DEPENDS, 'move_ids.sequence')
    def _compute_x_grade_mismatch(self):
        for rec in self:
            rows = [Markup('<li>Line %s (%s): <b>%s</b></li>') % row for row in rec._x_grade_rows()]
            more = Markup('<li>... and %s more lines</li>') % (len(rows) - 10) if len(rows) > 10 else Markup('')
            rec.x_grade_mismatch = bool(rows)
            rec.x_grade_mismatch_lines = Markup('<ul class="mb-0">%s%s</ul>') % (Markup('').join(rows[:10]), more) if rows else False
