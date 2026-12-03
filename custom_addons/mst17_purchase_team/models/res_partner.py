from odoo import fields, models


class ResPartner(models.Model):
    _inherit = "res.partner"

    purchase_team_ids = fields.Many2many(
        "mst.purchase.team", "mst_purchase_team_partner_rel", "partner_id", "team_id",
        string="Purchase Teams", copy=False,
        help="Empty = visible to all purchase users. Filled = visible only to members of these teams and to Purchase Managers.")
