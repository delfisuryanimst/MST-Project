from odoo import api, fields, models

QC_LOCATION = "WH/Stock/QC0500"
SAMPLE_LOCATION = "WH/Stock/SAM0500"
# Context that narrows the standard stock quantities to one place, lot or date.
STOCK_CONTEXT = {"location", "warehouse", "lot_id", "owner_id", "package_id", "from_date", "to_date"}


class ProductProduct(models.Model):
    _inherit = "product.product"

    x_ready_to_sell = fields.Float(string="Ready to Sell", compute="_compute_x_ready_to_sell")
    x_qty_on_qc = fields.Float(string="Stock on QC", compute="_compute_x_area_stock")
    x_qty_sample = fields.Float(string="Stock SAM0500", compute="_compute_x_area_stock")
    x_subcon_line_ids = fields.One2many("subcontracting.line", "product_id", string="Subcon Lines")
    x_total_subcon_remaining = fields.Float(string="Subcon Remaining Qty", compute="_compute_x_total_subcon_remaining")
    # Stored like live: users sort and filter on it.
    x_virtual_available_2 = fields.Float(
        string="Forecasted-2 Qty", compute="_compute_x_virtual_available_2", store=True,
        help="On Hand + Incoming + Subcon Remaining - Outgoing")

    @api.model
    def _x_area(self, *names):
        return self.env["stock.location"].search([("complete_name", "in", names)])

    def _x_area_stock(self, locations):
        if not locations or not self.ids:
            return {}
        return {product.id: qty for product, qty in self.env["stock.quant"]._read_group(
            [("product_id", "in", self.ids), ("location_id", "child_of", locations.ids)],
            ["product_id"], ["quantity:sum"])}

    def _compute_x_area_stock(self):
        on_qc = self._x_area_stock(self._x_area(QC_LOCATION))
        sample = self._x_area_stock(self._x_area(SAMPLE_LOCATION))
        for product in self:
            product.x_qty_on_qc = on_qc.get(product._origin.id, 0.0)
            product.x_qty_sample = sample.get(product._origin.id, 0.0)

    @api.depends("qty_available", "outgoing_qty")
    @api.depends_context("location", "warehouse", "allowed_company_ids")
    def _compute_x_ready_to_sell(self):
        """min(On Hand - Outgoing, On Hand - not ready). Not ready = QC and samples, without what is reserved to leave the
        warehouse (already in Outgoing). Follows the warehouses the user may see."""
        areas = self._x_area(QC_LOCATION, SAMPLE_LOCATION)
        stock, leaving = self._x_area_stock(areas), {}
        if stock:
            leaving = {product.id: qty for product, qty in self.env["stock.move.line"]._read_group(
                [("product_id", "in", self.ids), ("location_id", "child_of", areas.ids),
                 ("state", "not in", ("done", "cancel")),
                 "|", ("location_dest_id.usage", "!=", "internal"), ("location_dest_id.warehouse_id", "=", False)],
                ["product_id"], ["quantity:sum"])}
        for product in self:
            key = product._origin.id
            not_ready = stock.get(key, 0.0) - leaving.get(key, 0.0)
            product.x_ready_to_sell = min(product.qty_available - product.outgoing_qty, product.qty_available - not_ready)

    @api.depends("uom_id", "x_subcon_line_ids.quantity", "x_subcon_line_ids.quantity_produced", "x_subcon_line_ids.uom_id",
                 "x_subcon_line_ids.vendor_state.name", "x_subcon_line_ids.subcon_id.state")
    def _compute_x_total_subcon_remaining(self):
        """Qty still to come from subcon, in the unit of the product. Vendor status Finishing is a production step, not the end."""
        for product in self:
            total = 0.0
            for line in product.sudo().x_subcon_line_ids:
                left = line.quantity - line.quantity_produced
                if left <= 0 or line.subcon_id.state in ("closed", "cancel") \
                        or "close" in (line.vendor_state.name or "").lower():
                    continue
                total += line.uom_id._compute_quantity(left, product.uom_id, round=False, raise_if_failure=False)
            product.x_total_subcon_remaining = total

    @api.depends("qty_available", "incoming_qty", "outgoing_qty", "x_total_subcon_remaining")
    def _compute_x_virtual_available_2(self):
        # Stored once for everybody: not the numbers of the warehouse or date the current user is looking at.
        context = {key: value for key, value in self.env.context.items() if key not in STOCK_CONTEXT}
        context["allowed_company_ids"] = self.env["res.company"].sudo().search([]).ids
        for product, everywhere in zip(self, self.sudo().with_context(context)):
            product.x_virtual_available_2 = (everywhere.qty_available + everywhere.incoming_qty
                                             + everywhere.x_total_subcon_remaining - everywhere.outgoing_qty)
