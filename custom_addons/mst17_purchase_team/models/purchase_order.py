from odoo import _, api, models
from odoo.exceptions import AccessError


class PurchaseOrder(models.Model):
    _inherit = "purchase.order"

    @api.model_create_multi
    def create(self, vals_list):
        orders = super().create(vals_list)
        orders._check_vendor_team()
        return orders

    def write(self, vals):
        res = super().write(vals)
        if "partner_id" in vals:
            self._check_vendor_team()
        return res

    def _check_vendor_team(self):
        """The record rule only hides the vendor in the choice; import and API need this check. Same condition as the rule."""
        user = self.env.user
        if self.env.su or not user.has_group("purchase.group_purchase_user") or user.has_group("purchase.group_purchase_manager"):
            return
        # an archived team keeps restricting its vendors
        for vendor in self.sudo().with_context(active_test=False).partner_id:
            teams = vendor.commercial_partner_id.purchase_team_ids
            if teams and user not in teams.user_ids and vendor != user.partner_id:
                raise AccessError(_("This vendor belongs to another Purchase Team. Ask the Purchase Administrator to add you to its team."))
