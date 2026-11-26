from odoo import fields, models

REASONS = [
    ("customer", "Customer minta mundur / maju"),
    ("stock", "Stok belum siap"),
    ("fleet", "Armada / ekspedisi"),
    ("payment", "Pembayaran"),
    ("other", "Lainnya"),
]


class DeliveryOrder(models.TransientModel):
    _name = "mst.delivery.order"
    _description = "Perintah Kirim"

    picking_id = fields.Many2one("stock.picking", required=True, ondelete="cascade")
    mode = fields.Selection([("order", "Perintah Kirim"), ("change", "Ubah Tanggal Kirim")], required=True,
                            default="order")
    date = fields.Date("Tanggal Kirim", required=True)
    reason = fields.Selection(REASONS, "Alasan")
    note = fields.Char("Catatan")

    def action_process(self):
        self.ensure_one()
        if self.mode == "order":
            return self.picking_id._send_order(self.date, self.note)
        reason = dict(REASONS).get(self.reason)
        return self.picking_id._change_date(self.date, reason, self.note)
