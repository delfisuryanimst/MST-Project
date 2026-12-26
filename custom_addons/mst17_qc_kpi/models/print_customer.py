from odoo import fields, models


class QcPrintCustomer(models.TransientModel):
    _name = 'x_qc_print_customer'
    _description = 'QC Print Customer'
    _rec_name = 'x_name'

    x_name = fields.Char('Name')
    x_partner_id = fields.Many2one('res.partner', 'Customer', required=True, domain=[('customer_rank', '>', 0)])
    x_line_ids = fields.Many2many('sh.quality.check.line', string='QC Documents')

    def action_x_print(self):
        """Customer is not in the QC data, so it is asked here and passed to the report."""
        self.ensure_one()
        action = self.env.ref('mst17_qc_kpi.action_report_inspect_customer').report_action(
            self.x_line_ids, data={'customer': self.x_partner_id.name or '', 'line_ids': self.x_line_ids.ids})
        action['close_on_report_download'] = True
        return action
