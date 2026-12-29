from collections import defaultdict

from odoo import api, fields, models

QC_LOCATION = "WH/Stock/QC0500"
NOT_READY_LOCATIONS = [QC_LOCATION, "WH/Stock/SAM0500"]
WAITING_PO_TAGS = {"FRESH ORDER", "FINISH."}


class SaleOrderLine(models.Model):
    _inherit = "sale.order.line"

    # Stored like live: users filter and group on them.
    x_create_date_order = fields.Datetime(related="order_id.create_date", string="Quotation Date", store=True)
    x_date_order = fields.Datetime(related="order_id.date_order", string="Confirmation Date", store=True)
    x_delivery_date_order = fields.Datetime(related="order_id.commitment_date", string="Req. Ship Date", store=True)
    x_client_order_ref = fields.Char(related="order_id.client_order_ref", string="Customer Reference", store=True)
    x_delivery_status = fields.Selection(related="order_id.delivery_status", string="Delivery Status", store=True)

    x_delivery_status_export = fields.Char(string="Delivery Status (Export)", compute="_compute_x_delivery_status_export")
    x_order_category = fields.Char(string="Order Category", compute="_compute_x_order_category")
    x_qty_outstanding = fields.Float(string="Remaining Qty", compute="_compute_x_qty_outstanding")
    # Stock in the unit of the order line, so it can be compared with Remaining Qty.
    x_stock_on_hand = fields.Float(string="Stock on Hand", compute="_compute_x_stock")
    x_stock_on_qc = fields.Float(string="Stock on QC", compute="_compute_x_stock")
    x_stock_reserved_qc = fields.Float(string="Reserved on QC", compute="_compute_x_stock")
    x_ready_to_sell = fields.Float(string="Ready to Sell", compute="_compute_x_ready_to_sell")
    x_expected_arrival_date_2 = fields.Char(string="Expected Arrival", compute="_compute_x_supply")
    x_vendor_status = fields.Char(string="Vendor Status", compute="_compute_x_supply")

    @api.depends("x_delivery_status")
    def _compute_x_delivery_status_export(self):
        labels = dict(self._fields["x_delivery_status"]._description_selection(self.env))
        for line in self:
            line.x_delivery_status_export = labels.get(line.x_delivery_status or "pending")

    @api.depends("order_id.tag_ids.name")
    def _compute_x_order_category(self):
        for line in self:
            line.x_order_category = ", ".join(line.order_id.tag_ids.mapped("name")) or False

    @api.depends("product_uom_qty", "qty_delivered")
    def _compute_x_qty_outstanding(self):
        for line in self:
            line.x_qty_outstanding = line.product_uom_qty - line.qty_delivered

    def _x_in_line_uom(self, qty):
        self.ensure_one()
        if not qty or not self.product_uom or self.product_uom == self.product_id.uom_id:
            return qty
        return self.product_id.uom_id._compute_quantity(qty, self.product_uom, round=False, raise_if_failure=False)

    @api.model
    def _x_quant_sums(self, products, locations, exclude=None):
        """Product id -> (quantity, reserved quantity) in the locations and their children."""
        if not products or not locations:
            return {}
        domain = [("product_id", "in", products.ids), ("location_id", "child_of", locations.ids)]
        if exclude:
            domain += ["!", ("location_id", "child_of", exclude.ids)]
        return {product.id: (qty, reserved) for product, qty, reserved in self.env["stock.quant"]._read_group(
            domain, ["product_id"], ["quantity:sum", "reserved_quantity:sum"])}

    @api.depends("product_id", "product_uom", "order_id.warehouse_id")
    def _compute_x_stock(self):
        """Stock of the order's warehouse without QC, and the stock in QC. sudo: the same number for every user."""
        lines = self.sudo()
        qc = lines.env["stock.location"].search([("complete_name", "=", QC_LOCATION)], limit=1)
        in_qc = lines._x_quant_sums(lines.product_id, qc)
        on_hand = {
            warehouse.id: lines._x_quant_sums(lines.product_id, warehouse.lot_stock_id, exclude=qc)
            for warehouse in lines.order_id.warehouse_id}
        for line in lines:
            product = line.product_id._origin.id
            qty_qc, reserved_qc = in_qc.get(product, (0.0, 0.0))
            line.x_stock_on_hand = line._x_in_line_uom(
                on_hand.get(line.order_id.warehouse_id.id, {}).get(product, (0.0, 0.0))[0])
            line.x_stock_on_qc = line._x_in_line_uom(qty_qc)
            line.x_stock_reserved_qc = line._x_in_line_uom(reserved_qc)

    @api.depends("product_id.qty_available", "product_id.outgoing_qty", "product_uom", "order_id.warehouse_id")
    def _compute_x_ready_to_sell(self):
        """min(On Hand - Outgoing, On Hand - not ready) in the order's warehouse. Not ready = QC and samples, without what
        is reserved to leave the warehouse (already in Outgoing). Follows the warehouses the user may see."""
        areas = self.env["stock.location"].search([("complete_name", "in", NOT_READY_LOCATIONS)])
        products = self.product_id._origin
        not_ready = defaultdict(float)
        if areas and products:
            for product, (qty, _reserved) in self._x_quant_sums(products, areas).items():
                not_ready[product] += qty
            for product, qty in self.env["stock.move.line"]._read_group(
                    [("product_id", "in", products.ids), ("location_id", "child_of", areas.ids),
                     ("state", "not in", ("done", "cancel")),
                     "|", ("location_dest_id.usage", "!=", "internal"), ("location_dest_id.warehouse_id", "=", False)],
                    ["product_id"], ["quantity:sum"]):
                not_ready[product.id] -= qty
        for warehouse, lines in self.grouped(lambda line: line.order_id.warehouse_id).items():
            blocked = areas and (not warehouse or areas[0].warehouse_id == warehouse)
            for line in lines:
                product = line.product_id.with_context(warehouse=warehouse.id) if warehouse else line.product_id
                held = not_ready[line.product_id._origin.id] if blocked else 0.0
                line.x_ready_to_sell = line._x_in_line_uom(
                    min(product.qty_available - product.outgoing_qty, product.qty_available - held))

    @api.depends("order_id.name", "order_id.tag_ids.name", "product_id")
    def _compute_x_supply(self):
        """Latest arrival date and vendor statuses of the subcon documents and POs made for the order.
        sudo: sales may not read those documents."""
        lines = self.sudo()
        orders = lines.order_id._origin
        dates, statuses, supplied = defaultdict(list), defaultdict(list), set()

        def add(order, line, day, status):
            key = (order.id, line.product_id.id)
            supplied.add(key)
            if day:
                dates[key].append(day)
            if status and status not in statuses[key]:
                statuses[key].append(status)

        if "sale_ids" in self.env.get("subcontracting", self)._fields:
            for subcon in lines.env["subcontracting"].search(
                    [("sale_ids", "in", orders.ids), ("state", "not in", ("draft", "cancel"))]):
                for order in subcon.sale_ids & orders:
                    for line in subcon.subcon_line_ids:
                        add(order, line, line.expected_arrival_date, line.vendor_state.name)
        named = orders.filtered("name")
        if named:
            origins = ["|"] * (len(named) - 1) + [("origin", "ilike", order.name) for order in named]
            has_status = "vendor_state_id" in self.env["purchase.order.line"]._fields
            for po in lines.env["purchase.order"].search([("state", "in", ("purchase", "done"))] + origins):
                for order in named.filtered(lambda o: o.name.lower() in po.origin.lower()):
                    for line in po.order_line.filtered("product_id"):
                        day = line.date_planned and fields.Datetime.context_timestamp(self, line.date_planned).date()
                        add(order, line, day, has_status and line.vendor_state_id.name)

        for line in lines:
            key = (line.order_id._origin.id, line.product_id._origin.id)
            tags = {(tag.name or "").strip().upper() for tag in line.order_id.tag_ids}
            line.x_expected_arrival_date_2 = (
                str(max(dates[key])) if dates[key] else "Waiting PO" if tags & WAITING_PO_TAGS else False)
            line.x_vendor_status = ", ".join(statuses[key]) or (key in supplied and "Waiting Vendor Status")
