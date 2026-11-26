from odoo import _, models


class StockPicking(models.Model):
    _inherit = "stock.picking"

    def action_mst_roll_labels(self):
        """FDD R-13: only the rolls of this transfer whose label is out of date, and new pieces."""
        self.ensure_one()
        lots = self.move_line_ids.lot_id.filtered("mst_need_reprint")
        return {
            "type": "ir.actions.act_window",
            "name": _("Labels to Print · %s", self.name),
            "res_model": "stock.lot",
            "view_mode": "tree,form",
            "views": [(self.env.ref("mst17_qc_roll.view_stock_lot_label_tree").id, "tree"), (False, "form")],
            "domain": [("id", "in", lots.ids)],
            "context": {"create": False},
        }
