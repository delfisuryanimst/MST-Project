from odoo import api, fields, models


class ResPartner(models.Model):
    _inherit = "res.partner"

    # Only for groups that may read order lines: the Contacts list is open to everybody.
    x_total_qty_ordered = fields.Float(
        string="Total Qty Ordered", compute="_compute_x_total_qty_ordered",
        groups="sales_team.group_sale_salesman,account.group_account_readonly,account.group_account_invoice,"
               "stock.group_stock_user",
        help="Quantity on the confirmed orders you may see. Units are added up as they are, without conversion.")

    @api.depends_context("uid", "allowed_company_ids")
    def _compute_x_total_qty_ordered(self):
        ordered = {partner.id: qty for partner, qty in self.env["sale.order.line"]._read_group(
            [("order_partner_id", "in", self.ids), ("state", "=", "sale")], ["order_partner_id"], ["product_uom_qty:sum"])}
        for partner in self:
            partner.x_total_qty_ordered = ordered.get(partner._origin.id, 0.0)
