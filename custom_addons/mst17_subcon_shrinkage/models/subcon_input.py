from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

NANO_REF = "V99999"  # NANO, on the contact


class SubconGreigeBGrade(models.Model):
    _name = "mst.subcon.greige.bgrade"
    _description = "Subcon Greige B Grade"
    _order = "subcon_id desc, id"

    subcon_id = fields.Many2one("subcontracting", "Source Document", required=True, index=True, ondelete="cascade",
                                domain=[("state", "!=", "cancel")])
    subcon_product_ids = fields.Many2many("product.product", compute="_compute_subcon_product_ids")
    product_id = fields.Many2one("product.product", "Product", required=True, ondelete="restrict",
                                 domain="[('id', 'in', subcon_product_ids)]")
    qty = fields.Float("Greige B Grade Qty (y)", required=True)
    note = fields.Char("Notes")

    @api.depends("subcon_id")
    def _compute_subcon_product_ids(self):
        for rec in self:
            rec.subcon_product_ids = rec.subcon_id.sudo().subcon_line_ids.product_id

    @api.constrains("subcon_id", "product_id")
    def _check_product_id(self):
        for rec in self:
            if rec.product_id not in rec.subcon_id.sudo().subcon_line_ids.product_id:
                raise ValidationError(_("%(product)s is not on %(subcon)s.",
                                        product=rec.product_id.display_name, subcon=rec.subcon_id.name))


class SubconNano(models.Model):
    _name = "mst.subcon.nano"
    _description = "Old NANO Purchase Order"
    _order = "order_id desc, id"
    _rec_name = "order_id"
    _sql_constraints = [("order_product_unique", "unique(order_id, product_id)", "This PO and product are already filled in.")]

    order_id = fields.Many2one("purchase.order", "PO", required=True, index=True, ondelete="cascade",
                               domain=[("partner_id.ref", "=", NANO_REF), ("state", "in", ("purchase", "done"))])
    partner_id = fields.Many2one(related="order_id.partner_id", string="Vendor")
    order_product_ids = fields.Many2many("product.product", compute="_compute_order_product_ids")
    product_id = fields.Many2one("product.product", "Product", required=True, ondelete="restrict",
                                 domain="[('id', 'in', order_product_ids)]")
    fg_qty = fields.Float("FG Qty (y)")
    rm_product_id = fields.Many2one("product.product", "Raw Material", ondelete="restrict")
    rm_qty = fields.Float("RM Qty (m)", required=True)
    buyer = fields.Char("Buyer")

    @api.depends("order_id")
    def _compute_order_product_ids(self):
        for rec in self:
            rec.order_product_ids = rec.order_id.sudo().order_line.product_id

    @api.constrains("order_id", "product_id")
    def _check_order_id(self):
        """The domains only limit the choice on the screen, an import passes them."""
        for rec in self:
            order = rec.order_id.sudo()
            if order.partner_id.ref != NANO_REF or order.state not in ("purchase", "done"):
                raise ValidationError(_("%s is not a confirmed NANO purchase order.", order.name))
            if rec.product_id not in order.order_line.product_id:
                raise ValidationError(_("%(product)s is not on %(order)s.",
                                        product=rec.product_id.display_name, order=order.name))


class SubconService(models.Model):
    _name = "mst.subcon.service"
    _description = "Service on MST Fabric"
    _rec_name = "product_id"
    _sql_constraints = [("product_unique", "unique(product_id)", "This service is already on the list.")]

    product_id = fields.Many2one("product.product", "Service", required=True, ondelete="cascade",
                                 domain=[("detailed_type", "=", "service")])
    note = fields.Char("Notes")
