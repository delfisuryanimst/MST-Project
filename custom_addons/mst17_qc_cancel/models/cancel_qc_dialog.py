from odoo import fields, models


class CancelQcDialog(models.TransientModel):
    _name = 'x_cancel_qc_dialog'
    _description = 'Cancel QC dialog'
    _rec_name = 'x_reason'

    x_reason = fields.Char('Cancel reason', required=True)
    x_check_ids = fields.Many2many('sh.quality.check.line', string='QC Checks')

    def action_x_confirm(self):
        self.ensure_one()
        checks = self.x_check_ids._x_cancel_qc(self.x_reason)
        return {'type': 'ir.actions.client', 'tag': 'display_notification', 'params': {
            'type': 'success', 'message': 'QC cancelled: %s.' % ', '.join(checks.mapped('name')),
            'next': {'type': 'ir.actions.act_window_close'}}}
