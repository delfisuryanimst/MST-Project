from lxml import etree

from odoo import _, api, models
from odoo.exceptions import UserError


class StockPicking(models.Model):
    _inherit = "stock.picking"

    @api.model
    def _is_delete_duplicate_restricted(self):
        user = self.env.user
        return (not self.env.su and user.has_group("mst17_picking_restrict.group_no_delete_duplicate")
                and not user.has_group("mst17_picking_restrict.group_allow_delete_duplicate"))

    @api.model
    def get_view(self, view_id=None, view_type="form", **options):
        # Per-user change, so it is done after the shared view cache.
        res = super().get_view(view_id, view_type, **options)
        if view_type in ("form", "tree", "kanban") and self._is_delete_duplicate_restricted():
            arch = etree.fromstring(res["arch"])
            arch.set("delete", "0")
            arch.set("duplicate", "0")
            res["arch"] = etree.tostring(arch, encoding="unicode")
        return res

    def unlink(self):
        if self._is_delete_duplicate_restricted():
            raise UserError(_("You are not allowed to delete transfers."))
        return super().unlink()
