from odoo import api, fields, models


class StockPickingType(models.Model):
    _inherit = "stock.picking.type"

    show_in_receipt_monitor = fields.Boolean(
        string="Tampil di Monitor Penerimaan", copy=False,
        help="Receipts of this type are counted in Monitor Penerimaan.")

    @api.model
    def _set_default_receipt_monitor(self):
        """The first setting: Receipts of the main warehouse that come from a vendor (not returns or transit)."""
        warehouse = self.env.ref("stock.warehouse0", raise_if_not_found=False)
        types = self.search([("code", "=", "incoming"), ("warehouse_id", "=", warehouse.id)]) if warehouse else self
        types.filtered(
            lambda t: t.default_location_src_id.usage in (False, "supplier")).show_in_receipt_monitor = True
