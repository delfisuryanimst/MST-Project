import json
from collections import defaultdict
from datetime import timedelta

from odoo import api, fields, models
from odoo.osv import expression
from odoo.tools import float_compare, split_every

# Texts follow the TSD (FDD R-01, R-03, Lampiran B).
JOURNEY_STAGES = [
    ("quotation", "Quotation / booking"),
    ("production", "Produksi di vendor"),
    ("waiting_stock", "Menunggu barang"),  # sold from stock, nothing at a vendor
    ("qc", "Datang & QC"),
    ("ready", "Siap kirim di rak"),
    ("partial", "Sebagian dikirim"),
    ("to_invoice", "Terkirim belum diinvoice"),
    ("done", "Selesai"),
    ("cancel", "Dibatalkan"),
]

JOURNEY_CONCLUSIONS = [
    ("ready", "Barang siap dikirim"),
    ("waiting_qc", "Barang sudah di gudang, menunggu inspect sebelum dikirim"),
    ("short", "Barang belum lengkap"),
]

INVOICE_STATES = [
    ("none", "Belum diinvoice"),
    ("partial", "Sebagian diinvoice"),
    ("full", "Sudah diinvoice"),
]

DISPATCH_STATES = [
    ("none", "Belum"),
    ("partial", "Sebagian"),
    ("full", "Sudah"),
]

MONTHS = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"]

# The cron saves its work after every batch, so no row stays locked for the whole run.
CRON_BATCH_SIZE = 500


class SaleOrderLine(models.Model):
    _inherit = "sale.order.line"

    # Full journey of the line as JSON. Not stored and not used by the screens:
    # it only exists for other readers (e.g. an API) and costs nothing until it is read.
    journey_data = fields.Text(compute="_compute_journey_data")

    # Stored copy of the main numbers, filled by the cron, so the list can filter and group.
    journey_stage = fields.Selection(JOURNEY_STAGES, string="Tahap sekarang", readonly=True, index=True)
    journey_conclusion = fields.Selection(JOURNEY_CONCLUSIONS, string="Kesimpulan", readonly=True)
    journey_short_qty = fields.Float(string="Kurang", readonly=True, digits="Product Unit of Measure")
    journey_qty_remaining = fields.Float(string="Sisa kirim", readonly=True,
                                         digits="Product Unit of Measure")
    journey_qc_age = fields.Integer(string="Umur QC (hari)", readonly=True,
                                    help="Hari sejak batch tertua yang masih di lokasi QC datang.")
    journey_qc_warning = fields.Boolean(string="QC > 14 hari", readonly=True,
                                        help="Ada batch di lokasi QC lebih lama dari batas peringatan.")
    journey_shared = fields.Boolean(string="Produksi gabungan", readonly=True,
                                    help="Pembelian / produksi baris ini juga tertaut ke SO lain.")
    journey_overdue = fields.Boolean(string="Lewat Delivery Date", readonly=True,
                                     help="Delivery Date sudah lewat dan masih ada sisa kirim.")
    journey_invoice_state = fields.Selection(INVOICE_STATES, string="Status invoice", readonly=True)
    # Filled only when mst17_dispatch is installed and the delivery uses it.
    journey_dispatch_state = fields.Selection(DISPATCH_STATES, string="Dispatch", readonly=True)
    journey_dispatch_qty = fields.Float(string="Qty di-dispatch", readonly=True, digits="Product Unit of Measure")
    journey_dispatch_date = fields.Date(string="Tanggal dispatch", readonly=True,
                                        help="Scheduled Date terdekat dari pengiriman yang sudah di-dispatch.")
    journey_updated = fields.Datetime(string="Diperbarui", readonly=True)
    # Not stored: depends on today, so it is worked out in the search (R-06).
    journey_booking_expiring = fields.Boolean(
        string="Booking hampir habis", compute="_compute_journey_booking_expiring",
        search="_search_journey_booking_expiring")
    # Stored copies of order and product values, only so the list can sort and group by them.
    journey_delivery_date = fields.Datetime(related="order_id.commitment_date", store=True)
    journey_team_id = fields.Many2one(related="order_id.team_id", store=True)
    journey_categ_id = fields.Many2one(related="product_id.categ_id", store=True)

    def _compute_journey_data(self):
        settings = self._journey_settings()
        for line in self:
            line.journey_data = json.dumps(line._journey_build(settings))

    def _compute_journey_booking_expiring(self):
        expiring = set(self._journey_booking_expiring_ids())
        for line in self:
            line.journey_booking_expiring = line.id in expiring

    def _search_journey_booking_expiring(self, operator, value):
        if operator not in ("=", "!="):
            raise NotImplementedError()
        positive = (operator == "=") == bool(value)
        return [("id", "in" if positive else "not in", self._journey_booking_expiring_ids())]

    @api.model
    def _journey_booking_expiring_ids(self):
        """Lines whose active booking ends within the warning days (mst17_sales_booking)."""
        if "reservation_ids" not in self.env["sale.order"]._fields:
            return []
        days = int(self.env["ir.config_parameter"].sudo().get_param(
            "mst17_sales_journey.booking_warning_days", 3))
        limit = fields.Date.context_today(self) + timedelta(days=days)
        reservations = self.env["stock.reservation"].sudo().search(
            [("booking_status", "=", "booked"), ("date_validity", "<=", limit)])
        lines = reservations.sale_order_line_id
        lines |= self.sudo().search([
            ("order_id.booking_id.state", "=", "booked"), ("order_id.booking_id.expiry_date", "<=", limit),
            ("order_id.state", "in", ("draft", "sent", "sale")), ("display_type", "=", False)])
        return lines.ids

    # ------------------------------------------------------------------
    # Stored status (cron and the "Update Journey" action)
    # ------------------------------------------------------------------

    @api.model
    def _journey_cron_domain(self):
        """Only lines whose stored status can still change. A finished line comes back when it is no
        longer finished: goods returned, invoice credited or order qty raised."""
        self.flush_model(["journey_stage", "qty_delivered", "product_uom_qty", "qty_invoiced"])
        self.env.cr.execute("""
            SELECT id FROM sale_order_line
             WHERE journey_stage = 'done' AND (qty_delivered < product_uom_qty OR qty_invoiced < qty_delivered)
        """)
        reopened_ids = [row[0] for row in self.env.cr.fetchall()]
        return expression.AND([
            [("display_type", "=", False), ("is_downpayment", "=", False)],
            expression.OR([
                [("journey_stage", "=", False)],
                [("id", "in", reopened_ids)],
                [("order_id.state", "=", "sale"), ("journey_stage", "not in", ("done", "cancel"))],
                [("order_id.state", "in", ("draft", "sent")), ("journey_stage", "!=", "quotation")],
                [("order_id.state", "=", "cancel"), ("journey_stage", "!=", "cancel")],
            ]),
        ])

    @api.model
    def _cron_update_journey(self):
        line_ids = self.search(self._journey_cron_domain()).ids
        for batch_ids in split_every(CRON_BATCH_SIZE, line_ids):
            self.browse(batch_ids)._journey_refresh()
            self.env.cr.commit()
            self.env.invalidate_all()

    def _journey_refresh(self):
        """Save the current journey of each line, writing only what changed."""
        settings = self._journey_settings()
        changes = defaultdict(lambda: self.browse())  # new values -> lines that get them
        for line in self:
            values = line._journey_stored_values(line._journey_build(settings))
            if line._journey_has_changed(values):
                changes[tuple(values.items())] |= line
        for values, lines in changes.items():
            lines.write(dict(values))
        self.write({"journey_updated": fields.Datetime.now()})

    def _journey_stored_values(self, data):
        return {
            "journey_stage": data["stage"],
            "journey_conclusion": data["conclusion"],
            "journey_short_qty": data["short_qty"],
            "journey_qty_remaining": data["remaining"],
            "journey_qc_age": data["qc_age"],
            "journey_qc_warning": any(batch["warning"] for batch in data["qc_batches"]),
            "journey_shared": data["shared"],
            "journey_overdue": data["overdue"],
            "journey_invoice_state": data["invoice"]["state"],
            "journey_dispatch_state": data["dispatch"]["state"],
            "journey_dispatch_qty": data["dispatch"]["qty"],
            "journey_dispatch_date": data["dispatch"]["dates"][0]["date"] if data["dispatch"]["dates"] else False,
        }

    def _journey_has_changed(self, values):
        """Compare in the field's own precision, so 0.1 + 0.2 does not count as a change."""
        self.ensure_one()
        return any(
            self[name] != self._fields[name].convert_to_cache(value, self)
            for name, value in values.items()
        )

    def action_journey_refresh(self):
        self._journey_refresh()

    def action_open_journey_order(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "res_model": "sale.order",
            "res_id": self.order_id.id,
            "view_mode": "form",
            # Same form, opened on the Journey tab (FDD R-05).
            "views": [(self.env.ref("mst17_sales_journey.view_order_form_open_journey").id, "form")],
            "target": "current",
        }

    # ------------------------------------------------------------------
    # Journey build
    # ------------------------------------------------------------------

    @api.model
    def _journey_settings(self):
        params = self.env["ir.config_parameter"].sudo()
        qc_name = params.get_param("mst17_sales_journey.qc_location_name", "QC0500")
        Location = self.env["stock.location"].sudo()
        qc_locations = Location.search([("name", "=", qc_name), ("usage", "=", "internal")])
        if qc_locations:
            qc_locations = Location.search([("id", "child_of", qc_locations.ids)])
        excluded = params.get_param("mst17_sales_journey.excluded_location_names", "SAM0500")
        excluded = Location.search([("name", "in", [name.strip() for name in excluded.split(",")])])
        # The cron user may have no time zone; the dates must still be the local ones.
        tz = self.env.context.get("tz") or self.env.user.tz or "Asia/Jakarta"
        return {
            "qc_location_name": qc_name,
            "qc_location_ids": qc_locations.ids,
            "not_rack_location_ids": (qc_locations | excluded).ids,
            "qc_warning_days": int(params.get_param("mst17_sales_journey.qc_warning_days", 14)),
            "tz": tz,
            "today": fields.Date.context_today(self.with_context(tz=tz)),
        }

    def _journey_build(self, settings):
        """Collect everything about one line. Runs as superuser, but only summary
        numbers leave this method: no vendor name, no PO / receipt number."""
        self.ensure_one()
        line = self.sudo()
        order = line.order_id
        qty = line.product_uom_qty
        delivered = line.qty_delivered
        remaining = max(qty - delivered, 0.0)
        confirmed = order.state == "sale"

        # Quotations and cancelled orders have no purchase to follow, and a fully
        # delivered line does not need stock numbers: skip those lookups.
        purchase_lines = line._journey_purchase_lines() if confirmed else line.env["purchase.order.line"]
        subcon_lines = line._journey_subcon_lines() if confirmed else None
        shared_orders = line._journey_shared_orders(purchase_lines)
        if subcon_lines:
            shared_orders |= subcon_lines.subcon_id.sale_ids - order
            purchase_lines |= line._journey_subcon_purchase_lines(subcon_lines)
        from_stock = confirmed and not purchase_lines and not subcon_lines
        rack, qc_batches, unreserved = 0.0, [], 0.0
        if from_stock and remaining > 0:
            rack, unreserved = line._journey_rack_from_stock(settings)
        elif confirmed and remaining > 0:
            rack, qc_batches = line._journey_stock(purchase_lines, settings)

        qc_total = sum(batch["qty"] for batch in qc_batches)
        qc_age = max((batch["age"] for batch in qc_batches), default=0)
        not_arrived = max(remaining - rack - qc_total, 0.0)
        invoice = line._journey_invoice()
        overdue = bool(
            confirmed and remaining > 0
            and order.commitment_date
            and fields.Date.context_today(line.with_context(tz=settings["tz"]), order.commitment_date) < settings["today"]
        )
        shared = bool(shared_orders)
        conclusion, short_qty = line._journey_conclusion(confirmed and remaining > 0 and not shared,
                                                         remaining, rack, qc_total)

        return {
            "product": line.product_id.display_name,
            "uom": line.product_uom.name,
            "qty": qty,
            "delivered": delivered,
            "remaining": remaining,
            "rack": rack,
            "unreserved": unreserved,
            "qc_total": qc_total,
            "qc_batches": qc_batches,
            "qc_age": qc_age,
            "qc_warning_days": settings["qc_warning_days"],
            "qc_location_name": settings["qc_location_name"],
            "not_arrived": not_arrived,
            "invoice": invoice,
            "shared": shared,
            "shared_orders": shared_orders.mapped("name"),
            "from_stock": from_stock,
            "overdue": overdue,
            "order_state": order.state,
            "stage": line._journey_stage(remaining, rack, qc_total, from_stock),
            "conclusion": conclusion,
            "short_qty": short_qty,
            "dispatch": line._journey_dispatch(remaining if confirmed else 0.0, settings),
            "steps": line._journey_steps(purchase_lines, subcon_lines, from_stock,
                                         remaining, rack, qc_total, invoice),
        }

    def _journey_conclusion(self, applies, remaining, rack, qc_total):
        """Return (conclusion, missing quantity)."""
        if not applies:
            return False, 0.0
        if remaining <= rack:
            return "ready", 0.0
        if remaining <= rack + qc_total:
            return "waiting_qc", 0.0
        return "short", remaining - rack - qc_total

    def _journey_purchase_lines(self):
        """Purchase lines that supply this line (make-to-order chain)."""
        if not self.move_ids:
            return self.env["purchase.order.line"]
        chain = self.env["stock.move"].browse(self.move_ids._rollup_move_origs())
        purchase_lines = chain.created_purchase_line_ids | chain.purchase_line_id
        return purchase_lines.filtered(lambda p: p.state != "cancel")

    def _journey_subcon_lines(self):
        """Subcontracting lines of this product on documents linked to the order (when installed)."""
        if "subcontracting.line" not in self.env:
            return None
        return self.env["subcontracting.line"].search([
            ("subcon_id.sale_ids", "in", self.order_id.ids),
            ("product_id", "=", self.product_id.id),
            ("subcon_id.state", "!=", "cancel"),
        ])

    def _journey_subcon_purchase_lines(self, subcon_lines):
        """Purchase lines that receive the subcontracted product (the fee lines have another product)."""
        return self.env["purchase.order.line"].search([
            ("subcontracting_line_id", "in", subcon_lines.ids),
            ("product_id", "=", self.product_id.id),
            ("state", "!=", "cancel"),
        ])

    def _journey_shared_orders(self, purchase_lines):
        """Other sales orders supplied by the same purchase lines."""
        if not purchase_lines:
            return self.env["sale.order"]
        dest_moves = purchase_lines.move_dest_ids
        dest_moves |= self.env["stock.move"].browse(purchase_lines.move_ids._rollup_move_dests())
        return dest_moves.sale_line_id.order_id - self.order_id

    def _journey_rack_from_stock(self, settings):
        """Sold from stock: return (qty on rack for this line, part of it that is not reserved yet) in
        the line unit. Deliveries are often reserved by hand and late, so free stock counts too, after
        what earlier deliveries of the same product still need (first in, first out)."""
        uom = self.product_id.uom_id
        pending = self.move_ids.filtered(
            lambda m: m.state in ("confirmed", "partially_available", "assigned")
            and m.location_dest_id.usage == "customer"
        ).sorted(lambda m: (m.date, m.id))
        reserved = sum(m.product_uom._compute_quantity(m.quantity, uom) for m in pending)
        missing = sum(m._journey_missing_qty() for m in pending)
        unreserved = 0.0
        if missing > 0:
            first = pending.filtered(lambda m: m._journey_missing_qty() > 0)[0]
            quantity, held = self.env["stock.quant"]._read_group([
                ("product_id", "=", self.product_id.id),
                ("location_id", "child_of", first.location_id.id),
                ("location_id", "not in", settings["not_rack_location_ids"]),
            ], aggregates=["quantity:sum", "reserved_quantity:sum"])[0]
            free = (quantity or 0.0) - (held or 0.0)
            if free > 0:
                earlier = self.env["stock.move"].search([
                    ("product_id", "=", self.product_id.id),
                    ("state", "in", ("confirmed", "partially_available")),
                    ("location_id", "child_of", first.location_id.id),
                    ("location_dest_id.usage", "=", "customer"),
                    ("id", "not in", pending.ids),
                    "|", ("date", "<", first.date), "&", ("date", "=", first.date), ("id", "<", first.id),
                ])
                free -= sum(m._journey_missing_qty() for m in earlier)
            unreserved = max(min(missing, free), 0.0)
        return (uom._compute_quantity(reserved + unreserved, self.product_uom),
                uom._compute_quantity(unreserved, self.product_uom))

    def _journey_stock(self, purchase_lines, settings):
        """Bought or subcontracted for this order: follow the received lots.
        Return (qty on rack, list of QC batches) in the line unit.
        Quantities are summed in the database: a purchase can hold thousands of lots."""
        uom = self.product_id.uom_id
        received = purchase_lines.move_ids.filtered(lambda m: m.state == "done")
        # Arrival date of a lot = when its receipt was first validated.
        arrival_by_lot = {
            lot.id: arrival for lot, arrival in self.env["stock.move.line"]._read_group(
                [("move_id", "in", received.ids), ("lot_id", "!=", False)],
                groupby=["lot_id"], aggregates=["date:min"],
            )
        }
        if not arrival_by_lot:
            return 0.0, []

        quant_domain = [
            ("lot_id", "in", list(arrival_by_lot)),
            ("location_id.usage", "=", "internal"),
            ("quantity", ">", 0),
        ]
        Quant = self.env["stock.quant"]
        qc_ids = settings["qc_location_ids"]

        rack = Quant._read_group(
            quant_domain + [("location_id", "not in", qc_ids)], aggregates=["quantity:sum"],
        )[0][0] or 0.0

        qc_by_date = defaultdict(float)
        if qc_ids:
            for lot, quantity in Quant._read_group(
                quant_domain + [("location_id", "in", qc_ids)],
                groupby=["lot_id"], aggregates=["quantity:sum"],
            ):
                qc_by_date[fields.Date.to_date(arrival_by_lot[lot.id])] += quantity

        batches = []
        for arrival, quantity in sorted(qc_by_date.items()):
            age = (settings["today"] - arrival).days
            batches.append({
                "date": arrival.isoformat(),
                "qty": uom._compute_quantity(quantity, self.product_uom),
                "age": age,
                "warning": age > settings["qc_warning_days"],
            })
        return uom._compute_quantity(rack, self.product_uom), batches

    def _journey_dispatch(self, remaining, settings):
        """What the warehouse was already told to send (mst17_dispatch, when installed), per Scheduled Date.
        No state when nothing is left to send or the delivery does not use Dispatch."""
        result = {"state": False, "qty": 0.0, "rest": 0.0, "dates": []}
        if remaining <= 0 or "x_status_kirim" not in self.env["stock.picking"]._fields:
            return result
        moves = self.move_ids.filtered(
            lambda m: m.state not in ("draft", "done", "cancel") and m.location_dest_id.usage == "customer"
            and m.picking_id.x_pakai_dispatch)
        if not moves:
            return result
        by_date = defaultdict(float)
        for move in moves.filtered(lambda m: m.picking_id.x_status_kirim == "perintah"):
            day = fields.Date.context_today(self.with_context(tz=settings["tz"]), move.picking_id.scheduled_date)
            by_date[day] += move.product_uom._compute_quantity(move.product_uom_qty, self.product_uom)
        qty = sum(by_date.values())
        missing = float_compare(qty, remaining, precision_rounding=self.product_uom.rounding) < 0
        return {
            "state": "none" if not by_date else "partial" if missing else "full",
            "qty": qty,
            "rest": remaining - qty if missing else 0.0,
            "dates": [{"date": day.isoformat(), "qty": by_date[day], "late": day < settings["today"]}
                      for day in sorted(by_date)],
        }

    def _journey_invoice(self):
        invoice_lines = self.invoice_lines.filtered(
            lambda l: l.move_id.state == "posted" and l.move_id.move_type in ("out_invoice", "out_refund")
        )
        total = residual = 0.0
        for inv_line in invoice_lines:
            move = inv_line.move_id
            sign = -1 if move.move_type == "out_refund" else 1
            total += sign * inv_line.price_total
            if move.amount_total:
                residual += sign * inv_line.price_total * move.amount_residual / move.amount_total

        if self.qty_invoiced <= 0:
            state = "none"
        elif self.qty_invoiced >= self.product_uom_qty:
            state = "full"
        else:
            state = "partial"
        return {
            "state": state,
            "count": len(invoice_lines.move_id.filtered(lambda m: m.move_type == "out_invoice")),
            "total": total,
            "residual": residual,
            "currency": self.currency_id.name,
        }

    def _journey_stage(self, remaining, rack, qc_total, from_stock=False):
        state = self.order_id.state
        if state == "cancel":
            return "cancel"
        if state in ("draft", "sent"):
            return "quotation"
        if remaining <= 0:
            return "to_invoice" if self.qty_invoiced < self.qty_delivered else "done"
        if qc_total > 0:
            return "qc"
        if self.qty_delivered > 0:
            return "partial"
        if rack > 0:
            return "ready"
        return "waiting_stock" if from_stock else "production"

    # ------------------------------------------------------------------
    # Steps for the Journey tab
    # ------------------------------------------------------------------

    def _journey_booking_step(self):
        """Booking from mst17_sales_booking, when installed: the line's stock reservation
        (Book Stock), else the order's Booking Form. Like the Mobile app, the step is only
        shown when there is a booking."""
        order = self.order_id
        if "reservation_ids" not in order._fields:
            return None
        reservation = order.reservation_ids.filtered(
            lambda r: r.sale_order_line_id == self and r.booking_status != "released")[:1]
        if reservation:
            return {
                "key": "booking_fg",
                "title": "Booking barang jadi",
                "done": True,
                "info": "%s · %s %s · habis %s" % (reservation.name, _fmt(reservation.product_uom_qty),
                                                   reservation.product_uom.name, _day(reservation.date_validity)),
            }
        booking = order.booking_id
        if booking.state not in ("to_approve", "booked", "closed"):
            return None
        lines = booking.line_ids.filtered(lambda b: b.product_id == self.product_id) or booking.line_ids
        unit = lines[:1].product_uom
        # Lines in another unit of the same kind are converted to the first line's unit before adding.
        qty = sum(b.product_uom._compute_quantity(b.product_uom_qty, unit) for b in lines
                  if b.product_uom.category_id == unit.category_id)
        return {
            "key": "booking_rm",
            "title": "Booking greige",
            "done": booking.state != "to_approve",
            "info": "%s · %s %s · habis %s" % (booking.name, _fmt(qty), unit.name, _day(booking.expiry_date)),
        }

    def _journey_production_step(self, purchase_lines, subcon_lines):
        """Production / purchase. Shows the stage at the vendor, never the vendor or document number."""
        title = "Produksi / Pengadaan"
        if self.order_id.state != "sale":
            # Before confirmation there is no delivery or purchase yet, so we cannot tell.
            return {"key": "process", "title": title, "done": False, "info": ""}
        if not purchase_lines and not subcon_lines:
            return {"key": "process", "title": title, "done": True, "skipped": True, "info": "Tidak perlu"}
        stages, dates = [], []
        if subcon_lines:
            open_subcon = subcon_lines.filtered(lambda s: not _subcon_closed(s))
            stages = list(dict.fromkeys(s.vendor_state.name or "Belum ada status" for s in open_subcon))
            dates = [s.expected_arrival_date for s in open_subcon if s.expected_arrival_date]
            # The vendor status decides for these, not the quantity on their purchase lines.
            purchase_lines = purchase_lines.filtered(lambda p: not p.subcontracting_line_id)
        open_lines = purchase_lines.filtered(lambda p: p.qty_received < p.product_qty)
        if not open_lines and not stages:
            return {"key": "process", "title": title, "done": True, "info": "Selesai"}
        dates += [fields.Date.to_date(p.date_planned) for p in open_lines if p.date_planned]
        planned = "Rencana datang %s" % _day(min(dates)) if dates else ""
        return {
            "key": "process",
            "title": title,
            "done": False,
            "info": " · ".join(filter(None, [", ".join(stages), planned])),
        }

    def _journey_steps(self, purchase_lines, subcon_lines, from_stock, remaining, rack, qc_total, invoice):
        order = self.order_id
        qty = self.product_uom_qty
        confirmed = order.state == "sale"
        arrived = min(self.qty_delivered + rack + qc_total, qty)

        steps = [{
            "key": "quotation",
            "title": "Quotation",
            "done": order.state in ("sale", "sent"),
            "info": _day(order.create_date),
        }]
        booking = self._journey_booking_step()
        if booking:
            steps.append(booking)
        steps += [
            {
                "key": "confirm",
                "title": "SO dikonfirmasi",
                "done": confirmed,
                "info": _day(order.date_order) if confirmed else "",
            },
            self._journey_production_step(purchase_lines, subcon_lines),
            {
                "key": "arrival",
                # Sold from stock: nothing is received for this line.
                "title": "Siap di rak" if from_stock else "Datang & QC",
                "done": confirmed and arrived >= qty and qc_total <= 0,
                "info": "%s / %s" % (_fmt(arrived), _fmt(qty)),
            },
            {
                "key": "delivery",
                "title": "Pengiriman",
                "done": confirmed and remaining <= 0,
                "info": "%s / %s" % (_fmt(self.qty_delivered), _fmt(qty)),
            },
            {
                "key": "invoice",
                "title": "Invoice",
                "done": invoice["state"] == "full",
                "info": "%s invoice" % invoice["count"] if invoice["count"] else "-",
            },
        ]
        if order.state == "cancel":
            steps.append({"key": "cancel", "title": "Dibatalkan", "done": True, "info": ""})
        else:
            closed = confirmed and remaining <= 0 and invoice["state"] == "full"
            steps.append({"key": "closed", "title": "Selesai", "done": closed, "info": ""})

        # The first step that is not done is the current one.
        current_found = order.state == "cancel"
        for step in steps:
            if step.get("skipped"):
                step["status"] = "skipped"
            elif step["done"]:
                step["status"] = "done"
            elif not current_found:
                step["status"] = "current"
                current_found = True
            else:
                step["status"] = "todo"
        return steps


def _subcon_closed(line):
    """The vendor status decides. Without a status: closed document or all received.
    Live has typed variants of Closed (close, cloe, clsoe), all starting with "cl"; staging uses Selesai."""
    if line.subcon_id.state == "closed":
        return True
    if line.vendor_state:
        return (line.vendor_state.name or "").strip().lower().startswith(("cl", "selesai"))
    return line.quantity_produced >= line.quantity > 0


def _fmt(number):
    """1234.5 -> '1.234,5' (Indonesian, no trailing zeros)."""
    text = ("{:,.2f}".format(number)).rstrip("0").rstrip(".")
    return text.replace(",", " ").replace(".", ",").replace(" ", ".")


def _day(value):
    """Date or datetime -> '28 Okt'."""
    if not value:
        return ""
    day = fields.Date.to_date(value)
    return "%s %s" % (day.day, MONTHS[day.month - 1])
