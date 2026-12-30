from odoo import api, fields, models

from .subcon_calc import SubconCalc


class SubconShrinkage(models.Model):
    _name = "mst.subcon.shrinkage"
    _description = "Subcon Shrinkage"
    _order = "order_date desc, source desc, line_no, id"
    _rec_name = "source"

    raw_material_id = fields.Many2one("subcontracting.raw.material", "Raw Material Line", readonly=True, index=True, ondelete="cascade")
    nano_id = fields.Many2one("mst.subcon.nano", "NANO PO", readonly=True, index=True, ondelete="cascade")
    source = fields.Char("Subcon", readonly=True, index=True)
    partner_id = fields.Many2one("res.partner", "Vendor", readonly=True)
    order_date = fields.Date("Order Date", readonly=True)
    last_receipt_date = fields.Datetime("Last Receipt Date", readonly=True)
    line_no = fields.Integer("Line No", readonly=True, group_operator=None)
    product_id = fields.Many2one("product.product", "Product", readonly=True)
    fg_qty = fields.Float("FG Qty", readonly=True)
    fg_uom_id = fields.Many2one("uom.uom", "UoM", readonly=True)
    produced_qty = fields.Float("Produced Qty", readonly=True)
    receipt_qty = fields.Float("Receipt Qty (Y)", readonly=True)
    difference = fields.Float("Difference Qty", readonly=True, help="Qty to Test - Yard Counter.")
    inspected = fields.Float("Inspected", readonly=True, help="Pass + Down + QC BS.")
    qty_pass = fields.Float("Pass", readonly=True)
    qty_down = fields.Float("Down", readonly=True)
    qty_scrap = fields.Float("Scrap", readonly=True)
    qc_bs = fields.Float("QC BS", readonly=True)
    status = fields.Char("Status", readonly=True)
    rm_product_id = fields.Many2one("product.product", "Raw Material", readonly=True)
    quantity = fields.Float("Quantity", readonly=True)
    rm_uom_id = fields.Many2one("uom.uom", "RM UoM", readonly=True)
    rm_qty = fields.Float("RM Qty", readonly=True)
    rm_qty_fg = fields.Float("RM Qty (FG UoM)", readonly=True)
    released_qty = fields.Float("Released Qty", readonly=True)
    odoo_loss = fields.Char(related="raw_material_id.loss_mst", string="Loss Mst (Subcon)")
    odoo_b_bs_grade = fields.Float(related="raw_material_id.b_bs_grade", string="% B+BS Grade (Subcon)")
    qty_a1 = fields.Float("A1", readonly=True)
    qty_a0 = fields.Float("A", readonly=True)
    qty_as = fields.Float("A*", readonly=True)
    qty_a2 = fields.Float("A2", readonly=True)
    qty_b = fields.Float("B", readonly=True)
    qty_bs = fields.Float("BS", readonly=True)
    services = fields.Char("Services", readonly=True)
    total_a = fields.Float("Total Qty A", readonly=True)
    total_b_greige = fields.Float("Total Qty B Greige", readonly=True)
    total_b_finish = fields.Float("Total Qty B Finish", readonly=True)
    total_bs = fields.Float("Total Qty BS", readonly=True)
    total_finish = fields.Float("Total Qty Finish (Y)", readonly=True)
    loss_pct = fields.Float("% Loss Mst", readonly=True, group_operator=None)
    b_bs_makloon_pct = fields.Float("% B+BS Grade (Makloon)", readonly=True, group_operator=None)
    b_bs_mst_pct = fields.Float("% B+BS MST Fabric", readonly=True, group_operator=None)
    b_greige_pct = fields.Float("% B Grade Greige", readonly=True, group_operator=None)
    partner_ref = fields.Char("Vendor Reference", readonly=True)
    purchase_names = fields.Char("PO Odoo", readonly=True)
    remarks = fields.Char("Remarks", readonly=True)
    qty_return = fields.Float("Return Qty (Y)", readonly=True)
    qty_admin_return = fields.Float("Admin Return Qty (Y)", readonly=True)
    grade_check = fields.Selection(
        [("valid", "Valid"), ("not_valid", "Not Valid"), ("no_receipt", "No Receipt")], "Grade Check", readonly=True)
    check_note = fields.Char("Check Notes", readonly=True)

    @api.model
    def action_open(self):
        """Refresh the report, then open it."""
        self.check_access_rights("read")
        self.sudo()._refresh()
        return self.env["ir.actions.act_window"]._for_xml_id("mst17_subcon_shrinkage.action_subcon_shrinkage")

    @api.model
    def _refresh(self):
        """Only changed rows are written, so a list that is open elsewhere keeps its records."""
        old = self.search([])
        known = {(rec.raw_material_id.id, rec.nano_id.id): rec for rec in old}
        keep, new = set(), []
        for vals in SubconCalc(self.env).rows():
            rec = known.get((vals["raw_material_id"], vals["nano_id"]))
            if not rec:
                new.append(vals)
                continue
            keep.add(rec.id)
            changed = {name: value for name, value in vals.items()
                       if self._fields[name].convert_to_cache(value, rec) != self._fields[name].convert_to_cache(rec[name], rec)}
            if changed:
                rec.write(changed)
        old.filtered(lambda rec: rec.id not in keep).unlink()
        self.create(new)
