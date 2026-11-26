import re

from odoo import _, fields, models


class MstQcLotWarna(models.TransientModel):
    """FDD R-04: one Lot Warna for many rolls, by scan (RFID / QR) or typed ID Roll."""

    _name = "mst.qc.lot.warna"
    _description = "Mass Lot Warna"

    lot_warna = fields.Char(string="Lot Warna", required=True)
    roll_names = fields.Text(string="Scan / type ID Roll", help="One ID Roll per line (or separated by spaces).")
    lot_ids = fields.Many2many("stock.lot", string="Rolls", domain=[("mst_is_roll_id", "=", True)])

    def action_apply(self):
        self.ensure_one()
        names = re.split(r"[\s,;]+", self.roll_names or "") + self.lot_ids.mapped("name")
        count = self.env["stock.lot"].mst_set_lot_warna(names, self.lot_warna)
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Lot Warna"),
                "message": _("%(count)s roll(s) set to Lot Warna %(warna)s.", count=count, warna=self.lot_warna),
                "type": "success",
                "next": {"type": "ir.actions.act_window_close"},
            },
        }
