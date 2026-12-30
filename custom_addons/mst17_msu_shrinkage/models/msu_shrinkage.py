from odoo import api, fields, models

from .msu_calc import VENDOR_REF, MsuCalc


class MsuShrinkage(models.Model):
    _name = "mst.msu.shrinkage"
    _description = "MSU Shrinkage"
    _order = "date_order desc, order_id desc, line_no"
    _rec_name = "order_id"

    order_id = fields.Many2one("purchase.order", "Source Document", readonly=True, index=True, ondelete="cascade")
    date_order = fields.Date("PO Date", readonly=True)
    partner_id = fields.Many2one("res.partner", "Vendor", readonly=True)
    partner_ref = fields.Char("Contact ID", readonly=True)
    line_no = fields.Integer("Line No", readonly=True, group_operator=None)
    product_id = fields.Many2one("product.product", "Product", readonly=True)
    tags = fields.Char("Tags", readonly=True)
    demand = fields.Float("Demand (Yds)", readonly=True)
    greige_qty = fields.Float("Greige Qty (m)", readonly=True)
    greige_usage = fields.Float("Greige Used per PO (m)", readonly=True, group_operator=None)
    reference = fields.Char("Reference", readonly=True)
    source_location = fields.Char("Source Location", readonly=True)
    status = fields.Char("Status", readonly=True)
    date_done = fields.Datetime("Last Updated", readonly=True)
    qty_a1 = fields.Float("A1", readonly=True)
    qty_a = fields.Float("A", readonly=True)
    qty_a2 = fields.Float("A2", readonly=True)
    qty_b = fields.Float("B", readonly=True)
    qty_bs = fields.Float("BS", readonly=True)
    qty_finish = fields.Float("Finish Qty (Y)", readonly=True, help="Received minus returned, before the QC result.")
    qty_to_test = fields.Float("Qty to Test", readonly=True)
    yard_counter = fields.Float("Yard Counter", readonly=True)
    qty_pass = fields.Float("Pass", readonly=True)
    qty_down = fields.Float("Down", readonly=True)
    qc_bs = fields.Float("QC BS", readonly=True)
    difference = fields.Float("Difference", readonly=True)
    total_a = fields.Float("Total Qty A", readonly=True)
    total_b_greige = fields.Float("Total Qty B Greige", readonly=True)
    total_b_finish = fields.Float("Total Qty B Finish", readonly=True)
    total_bs = fields.Float("Total Qty BS", readonly=True)
    total_finish = fields.Float("Total Qty Finish", readonly=True, help="Finish Qty - Qty to Test + Pass + Down + QC BS.")
    loss_pct = fields.Float("% Loss Mst", readonly=True, group_operator=None)
    b_bs_makloon_pct = fields.Float("% B+BS Grade (Makloon)", readonly=True, group_operator=None)
    b_bs_mst_pct = fields.Float("% B+BS MST Fabric", readonly=True, group_operator=None)
    b_greige_pct = fields.Float("% B Grade Greige", readonly=True, group_operator=None)
    remarks = fields.Char("Remarks", readonly=True)
    qty_return = fields.Float("Return Qty (Y)", readonly=True)
    qty_admin_return = fields.Float("Admin Return Qty (Y)", readonly=True)
    grade_check = fields.Selection(
        [("valid", "Valid"), ("not_valid", "Not Valid"), ("no_receipt", "No Receipt")], "Grade Check", readonly=True)
    receipt_status = fields.Char("PO Status", readonly=True)

    @api.model
    def action_open(self):
        """Refresh the report, then open it."""
        self.check_access_rights("read")
        self.sudo()._refresh()
        return self.env["ir.actions.act_window"]._for_xml_id("mst17_msu_shrinkage.action_msu_shrinkage")

    @api.model
    def _refresh(self):
        """Only changed rows are written, so a list that is open elsewhere keeps its records."""
        orders = self.env["purchase.order"].search(
            [("partner_id.ref", "=", VENDOR_REF), ("state", "in", ("purchase", "done"))], order="date_order, id")
        old = self.search([])
        known = {(rec.order_id.id, rec.product_id.id): rec for rec in old}
        keep, new = self.browse(), []
        for vals in MsuCalc(self.env, orders).rows():
            rec = known.get((vals["order_id"], vals["product_id"]))
            if not rec:
                new.append(vals)
                continue
            keep |= rec
            changed = {name: value for name, value in vals.items()
                       if self._fields[name].convert_to_cache(value, rec) != self._fields[name].convert_to_cache(rec[name], rec)}
            if changed:
                rec.write(changed)
        (old - keep).unlink()
        self.create(new)
