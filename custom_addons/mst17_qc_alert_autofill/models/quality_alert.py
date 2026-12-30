from odoo import api, models


class QualityAlert(models.Model):
    _inherit = 'sh.quality.alert'

    @api.model
    def default_get(self, fields_list):
        # The Quality Alerts button opens the form with default_qc_line_id; it already fills the quantities, not the title
        res = super().default_get(fields_list)
        check_id = self.env.context.get('default_qc_line_id')
        if check_id and 'title' in fields_list and not res.get('title'):
            res['title'] = self._x_title_from_check(self.env['sh.quality.check.line'].browse(check_id))
        return res

    @api.model
    def _x_title_from_check(self, check):
        """POTONG ROLL and RUBAH LOT can not be seen in the quantities: the user changes the title."""
        down, scrap = check.down_qty > 0, check.scrap_qty > 0
        rest = check.yard_asal - check.down_qty - check.scrap_qty - check.sample_qty
        if down and scrap:
            return 'DOWNGRADE, SCRAP DAN RUBAH QTY' if rest > 0.01 else 'DOWNGRADE DAN SCRAP'
        if down:
            return 'DOWNGRADE DAN RUBAH QTY' if rest > 0.01 else 'DOWNGRADE'
        return 'SCRAP DAN RUBAH QTY' if scrap else 'RUBAH QTY'
