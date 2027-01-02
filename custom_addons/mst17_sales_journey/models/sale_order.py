from odoo import fields, models
from odoo.tools.misc import format_amount

from .sale_order_line import JOURNEY_CONCLUSIONS, JOURNEY_STAGES, _day, _fmt

CONCLUSION_COLORS = {"ready": "ok", "waiting_qc": "warn", "short": "bad"}


class SaleOrder(models.Model):
    _inherit = "sale.order"

    # Built when the form is read; nothing is stored. It has no @api.depends on purpose:
    # with one, every edit of an order line in the form would rebuild all the cards.
    journey_html = fields.Html(compute="_compute_journey_html", sanitize=False)

    def _compute_journey_html(self):
        qweb = self.env["ir.qweb"]
        Line = self.env["sale.order.line"]
        settings = Line._journey_settings()
        for order in self:
            lines = order.order_line.filtered(lambda l: not l.display_type and not l.is_downpayment)
            # An order that is not saved yet has nothing to follow.
            cards = [order._journey_card(line._journey_build(settings)) for line in lines] if order.id else []
            order.journey_html = qweb._render("mst17_sales_journey.journey_cards", {"cards": cards})

    def _journey_card(self, data):
        """Turn the journey data of one line into ready-to-show texts."""
        uom = data["uom"]
        currency = self.currency_id
        open_line = data["order_state"] == "sale" and data["remaining"] > 0

        if data["shared"]:
            badge = {"text": "Produksi gabungan", "color": "info"}
        elif data["conclusion"] == "short":
            badge = {"text": "Barang belum lengkap, kurang %s %s" % (_fmt(data["short_qty"]), uom), "color": "bad"}
        elif data["conclusion"]:
            badge = {"text": dict(JOURNEY_CONCLUSIONS)[data["conclusion"]],
                     "color": CONCLUSION_COLORS[data["conclusion"]]}
        else:
            badge = {"text": dict(JOURNEY_STAGES)[data["stage"]], "color": "muted"}

        facts, notes = [], []
        # Shared production: the stock numbers are for several orders, so they are not shown.
        if open_line and not data["shared"]:
            facts.append({"label": "Siap kirim di rak", "value": "%s %s" % (_fmt(data["rack"]), uom)})
            # Sold from stock: no QC batch is tracked for the line, so the QC box is left out.
            qc_batches = [] if data["from_stock"] else (data["qc_batches"] or [None])
            for batch in qc_batches:
                if batch is None:
                    facts.append({"label": "Di %s" % data["qc_location_name"], "value": "0 %s" % uom})
                    continue
                arrived = _day(batch["date"])
                facts.append({
                    "label": "Di %s (datang %s)" % (data["qc_location_name"], arrived),
                    "value": "%s %s · %s hari" % (_fmt(batch["qty"]), uom, batch["age"]),
                    "warning": batch["warning"],
                })
                if batch["warning"]:
                    notes.append({
                        "icon": "fa-exclamation-triangle",
                        "color": "danger",
                        "text": "Sudah lebih dari %s hari menunggu inspect (datang %s), "
                                "konfirmasi jadwal ke PPIC." % (data["qc_warning_days"], arrived),
                    })
            facts.append({
                "label": "Belum tersedia" if data["from_stock"] else "Belum datang",
                "value": "%s %s" % (_fmt(data["not_arrived"]), uom),
            })

            if data["unreserved"] > 0:
                notes.append({
                    "icon": "fa-info-circle",
                    "color": "info",
                    "text": "%s %s masih stok bebas di rak dan belum di-reserve untuk SO ini. Kebutuhan SO yang "
                            "lebih dulu sudah dikurangi." % (_fmt(data["unreserved"]), uom),
                })

        invoice = data["invoice"]
        if invoice["count"] or (open_line and not data["shared"]):
            facts.append({
                "label": "Invoice",
                "value": format_amount(self.env, invoice["total"], currency),
                "sub": "sisa tagihan %s" % format_amount(self.env, invoice["residual"], currency),
            })

        dispatch = data["dispatch"]
        if dispatch["dates"]:
            text = "Sudah di-dispatch: %s." % ", ".join("%s %s untuk %s%s" % (
                _fmt(d["qty"]), uom, _day(d["date"]), " (lewat)" if d["late"] else "") for d in dispatch["dates"])
            if dispatch["rest"] > 0:
                text += " Sisa %s %s belum di-dispatch." % (_fmt(dispatch["rest"]), uom)
            late = any(d["late"] for d in dispatch["dates"])
            notes.append({"icon": "fa-truck", "color": "danger" if late else "info", "text": text})
        elif dispatch["state"] == "none" and data["conclusion"] == "ready":
            notes.append({"icon": "fa-truck", "color": "warning", "text": "Barang siap, tetapi belum di-dispatch."})

        if data["shared"]:
            notes.append({
                "icon": "fa-info-circle",
                "color": "info",
                "text": "Qty di atas adalah total produksi gabungan (juga untuk %s); "
                        "silakan konfirmasi ke PPIC." % " & ".join(data["shared_orders"]),
            })

        return {
            "product": data["product"],
            "subtitle": "%s %s · dikirim %s · sisa %s" % (
                _fmt(data["qty"]), uom, _fmt(data["delivered"]), _fmt(data["remaining"])),
            "badge": badge,
            "steps": data["steps"],
            "facts": facts,
            "notes": notes,
        }
