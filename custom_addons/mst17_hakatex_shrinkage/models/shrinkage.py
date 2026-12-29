from datetime import timedelta

from odoo import api, fields, models

from .shrinkage_calc import ShrinkageCalc


class HakatexShrinkage(models.Model):
    _name = 'x_hakatex_shrinkage'
    _description = 'Hakatex Shrinkage'
    _order = 'x_po_date desc, x_name, x_line_no'
    _rec_name = 'x_name'

    x_name = fields.Char('Source Document')
    x_po_id = fields.Many2one('purchase.order', 'Purchase Order', index=True, ondelete='set null')
    x_po_line_id = fields.Many2one('purchase.order.line', 'PO Line', ondelete='set null')
    x_po_date = fields.Date('PO Date')
    x_vendor_id = fields.Many2one('res.partner', 'Vendor', ondelete='set null')
    x_contact_ref = fields.Char('Contact ID')
    x_line_no = fields.Integer('Line No')
    x_product_id = fields.Many2one('product.product', 'Product', ondelete='set null')
    x_tags = fields.Char('Tags')
    x_uom = fields.Char('UoM')
    x_demand = fields.Float('Demand (Yds)')
    x_qty_greige = fields.Float('Greige Qty (m)')
    x_greige_src = fields.Char('Greige Source')
    x_out_greige = fields.Char('Greige WH/OUT')
    x_out_greige_qty = fields.Float('Greige WH/OUT Qty')
    x_out_greige_uom = fields.Char('Greige WH/OUT UoM')
    x_reference = fields.Char('Reference')
    x_source_loc = fields.Char('Source Location')
    x_status = fields.Char('Status')
    x_last_updated = fields.Datetime('Last Updated')
    x_qty_a1 = fields.Float('A Grey C / A1')
    x_qty_a0 = fields.Float('Qty A')
    x_qty_as = fields.Float('Qty A*')
    x_qty_a2 = fields.Float('Qty AO / A2')
    x_qty_b_recv = fields.Float('Qty B (Receiving)')
    x_bgrade_greige = fields.Float('Greige B Grade Qty')
    x_bgrade_greige_pct = fields.Float('% Greige B Grade')
    x_qty_b = fields.Float('Qty B')
    x_qty_bs = fields.Float('Qty BS')
    x_finish = fields.Float('Finish Qty (Y)')
    x_qty_to_test = fields.Float('Qty to Test')
    x_yard_counter = fields.Float('Yard Counter')
    x_pass = fields.Float('Pass')
    x_down = fields.Float('Down')
    x_qc_bs = fields.Float('QC BS')
    x_difference = fields.Float('Difference Qty')
    x_qc_shared = fields.Integer('QC Shared with PO Lines')
    x_qty_return = fields.Float('Return Qty (Y)')
    x_qty_admin_return = fields.Float('Admin Return Qty (Y)')
    x_shrinkage_pct = fields.Float('% Shrinkage')
    x_b_bs_finish = fields.Float('B + BS Grade Qty (Finish)')
    x_b_bs_finish_pct = fields.Float('% B + BS Grade (Finish)')
    x_remarks = fields.Char('Remarks')
    x_grade_check = fields.Selection([('valid', 'Valid'), ('not_valid', 'Not Valid'), ('no_receipt', 'No Receipt')], 'Grade Check')
    x_po_receipt = fields.Char('PO Receipt Status')
    x_calc_at = fields.Datetime('Calculated At')

    @api.model
    def action_x_recalculate(self):
        self.check_access_rights('write')
        HakatexPo = self.env['x_hakatex_po']
        HakatexPo._x_sync()
        now = fields.Datetime.now()
        rows = ShrinkageCalc(self.env, HakatexPo._x_orders()).rows()
        self.sudo().search([]).unlink()
        self.sudo().create([dict(row, x_calc_at=now) for row in rows])

    @api.model
    def action_x_open(self):
        """Open the report, recalculated when it is older than 10 minutes."""
        last = self.sudo().search([], order='x_calc_at desc', limit=1).x_calc_at
        if not last or fields.Datetime.now() - last > timedelta(minutes=10):
            self.action_x_recalculate()
        return self.env['ir.actions.act_window']._for_xml_id('mst17_hakatex_shrinkage.action_hakatex_shrinkage')
