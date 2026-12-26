from odoo import models
from odoo.exceptions import UserError


class StockMoveLine(models.Model):
    _inherit = 'stock.move.line'

    def action_x_cancel_qc_request(self):
        """Cancel QC Request button on the roll (Detailed Operations): opens the Cancel QC pop-up for its active checks."""
        lines = self.filtered('qc_request_status')
        if not lines:
            raise UserError('No QC request on the selected lines.')
        checks = self.env['sh.quality.check.line'].sudo().search([
            ('x_cancelled', '=', False), '|', ('stock_move_line_id', 'in', lines.ids), ('qc_sml_lot_id', 'in', lines.ids)])
        if not checks:
            raise UserError('No active QC Check on the selected lines.')
        return checks.with_env(self.env).action_x_cancel_qc_open()
