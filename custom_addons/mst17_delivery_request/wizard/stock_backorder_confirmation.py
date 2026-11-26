from odoo import api, fields, models


class StockBackorderConfirmation(models.TransientModel):
    _inherit = "stock.backorder.confirmation"

    has_sale_delivery = fields.Boolean(compute="_compute_has_sale_delivery")

    @api.depends("pick_ids")
    def _compute_has_sale_delivery(self):
        for wizard in self:
            wizard.has_sale_delivery = any(wizard.pick_ids.mapped("is_sale_delivery"))
