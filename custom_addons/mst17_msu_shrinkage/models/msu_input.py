from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

from .msu_calc import VENDOR_REF

ORDER_DOMAIN = [("partner_id.ref", "=", VENDOR_REF), ("state", "in", ("purchase", "done"))]


class MsuInputMixin(models.AbstractModel):
    _name = "mst.msu.input.mixin"
    _description = "Input per MSU PO"

    order_id = fields.Many2one("purchase.order", "Source Document", required=True, index=True, ondelete="cascade",
                               domain=ORDER_DOMAIN)
    note = fields.Char("Notes")

    @api.constrains("order_id")
    def _check_order_id(self):
        """The domain only limits the choice on the screen, an import passes it."""
        for order in self.order_id.sudo():
            if order.partner_id.ref != VENDOR_REF or order.state not in ("purchase", "done"):
                raise ValidationError(_("%s is not a confirmed MSU purchase order.", order.name))


class MsuGreigeUsage(models.Model):
    _name = "mst.msu.greige.usage"
    _inherit = "mst.msu.input.mixin"
    _description = "MSU Greige Usage"
    _order = "order_id desc, id"

    qty = fields.Float("Greige Qty Used", required=True)
    uom = fields.Selection([("m", "m"), ("y", "y")], "UoM", default="m", required=True)


class MsuGreigeBGrade(models.Model):
    _name = "mst.msu.greige.bgrade"
    _inherit = "mst.msu.input.mixin"
    _description = "MSU Greige B Grade"
    _order = "order_id desc, id"

    order_product_ids = fields.Many2many("product.product", compute="_compute_order_product_ids")
    product_id = fields.Many2one("product.product", "Product", required=True, ondelete="restrict",
                                 domain="[('id', 'in', order_product_ids)]")
    qty = fields.Float("Greige B Grade Qty (y)", required=True)

    @api.depends("order_id")
    def _compute_order_product_ids(self):
        for rec in self:
            rec.order_product_ids = rec.order_id.sudo().order_line.product_id

    @api.constrains("order_id", "product_id")
    def _check_product_id(self):
        for rec in self:
            if rec.product_id not in rec.order_id.sudo().order_line.product_id:
                raise ValidationError(_("%(product)s is not on %(order)s.",
                                        product=rec.product_id.display_name, order=rec.order_id.name))
