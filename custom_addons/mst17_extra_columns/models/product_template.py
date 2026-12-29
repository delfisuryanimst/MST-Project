from odoo import api, fields, models


class ProductTemplate(models.Model):
    _inherit = "product.template"

    x_last_receipt_date = fields.Datetime(string="Last Receipt Date", compute="_compute_x_last_receipt_date")

    @api.depends_context("allowed_company_ids")
    def _compute_x_last_receipt_date(self):
        # sudo: the Products list is also open to users without access to stock moves, and this is only a date.
        last = {}
        for product, date in self.env["stock.move"].sudo()._read_group(
                [("product_id.product_tmpl_id", "in", self.ids), ("state", "=", "done"),
                 ("picking_id.picking_type_id.code", "=", "incoming"), ("company_id", "in", self.env.companies.ids)],
                ["product_id"], ["date:max"]):
            template = product.product_tmpl_id.id
            last[template] = max(date, last.get(template, date))
        for template in self:
            template.x_last_receipt_date = last.get(template._origin.id, False)
