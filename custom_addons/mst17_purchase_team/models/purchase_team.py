from odoo import fields, models


class MstPurchaseTeam(models.Model):
    _name = "mst.purchase.team"
    _description = "Purchase Team"

    name = fields.Char(required=True)
    active = fields.Boolean(default=True)
    user_ids = fields.Many2many("res.users", string="Members")
    partner_ids = fields.Many2many(
        "res.partner", "mst_purchase_team_partner_rel", "team_id", "partner_id", string="Vendors")
