from datetime import datetime, time, timedelta

import pytz

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools import float_compare
from odoo.tools.misc import format_date, formatLang

GROUP = "mst17_delivery_request.group_delivery_request"
ORDER_FIELDS = ("delivery_state", "request_date", "request_first_date", "request_user_id", "request_time",
                "request_late", "request_note", "date_change_count", "date_change_reason")


class StockPicking(models.Model):
    _inherit = "stock.picking"

    delivery_state = fields.Selection([("waiting", "Belum diperintah"), ("ordered", "Perintah Kirim"), ("cancel", "Cancel")],
                                      "Status Kirim", readonly=True, copy=False, index=True, tracking=True)
    request_date = fields.Date("Tanggal Kirim", readonly=True, copy=False, tracking=True)
    request_first_date = fields.Date("Tanggal Perintah Pertama", readonly=True, copy=False,
                                     help="Tanggal kirim di perintah pertama, untuk menghitung ketepatan kirim.")
    request_user_id = fields.Many2one("res.users", "Diperintah Oleh", readonly=True, copy=False)
    request_time = fields.Datetime("Waktu Perintah", readonly=True, copy=False)
    request_late = fields.Boolean("Lewat Batas", readonly=True, copy=False,
                                  help="Perintah diberikan setelah H-1 jam 15:00.")
    request_note = fields.Char("Catatan Perintah", readonly=True, copy=False)
    date_change_count = fields.Integer("Jumlah ubah tanggal", readonly=True, copy=False)
    date_change_reason = fields.Char("Alasan ubah tanggal terakhir", readonly=True, copy=False)
    short_stock = fields.Boolean("Kurang Stok", readonly=True, copy=False,
                                 help="Sisa kiriman yang stoknya memang kurang saat dikirim.")
    is_sale_delivery = fields.Boolean(compute="_compute_is_sale_delivery")
    can_request = fields.Boolean(compute="_compute_can_request")

    @api.depends("sale_id", "location_dest_id.usage")
    def _compute_is_sale_delivery(self):
        for picking in self:
            picking.is_sale_delivery = bool(picking.sale_id) and picking.location_dest_id.usage == "customer"

    @api.depends_context("uid")
    def _compute_can_request(self):
        self.can_request = self.env.user.has_group(GROUP)

    @api.model
    def _check_request_right(self):
        if not self.env.su and not self.env.user.has_group(GROUP):
            raise AccessError(_("Hanya grup MST: Admin Sales / PPIC (Kiriman) yang boleh memberi Perintah Kirim."))

    def write(self, vals):
        for name in ("move_ids", "move_ids_without_package"):
            if any(command[0] in (2, 3) for command in vals.get(name) or [] if isinstance(command, (list, tuple))) \
                    and self.filtered("is_sale_delivery"):
                raise UserError(_("Baris DO dari SO tidak bisa dihapus. Ubah qty di SO."))
        return super().write(vals)

    # ------------------------------------------------------------------ Perintah Kirim

    def action_open_order(self):
        self.ensure_one()
        self._check_request_right()
        return self._order_wizard("order", _("Perintah Kirim"))

    def action_open_change_date(self):
        self.ensure_one()
        self._check_request_right()
        return self._order_wizard("change", _("Ubah Tanggal Kirim"))

    def _order_wizard(self, mode, name):
        return {
            "type": "ir.actions.act_window", "name": name, "res_model": "mst.delivery.order", "view_mode": "form",
            "target": "new", "context": {"default_picking_id": self.id, "default_mode": mode},
        }

    def _check_order_date(self, date):
        if not date or date < fields.Date.context_today(self):
            raise UserError(_("Tanggal Kirim mulai hari ini."))

    def _scheduled_at(self, date):
        """08:00 local time of the delivery date, in UTC."""
        tz = pytz.timezone(self.env.user.tz or "Asia/Jakarta")
        return tz.localize(datetime.combine(date, time(8))).astimezone(pytz.utc).replace(tzinfo=None)

    def _is_late(self, date):
        tz = pytz.timezone(self.env.user.tz or "Asia/Jakarta")
        deadline = tz.localize(datetime.combine(date - timedelta(days=1), time(15)))
        return fields.Datetime.now() > deadline.astimezone(pytz.utc).replace(tzinfo=None)

    def _send_order(self, date, note=False):
        """Give the Perintah Kirim. Qty Kirim goes to a NEW delivery; this one keeps the rest and keeps waiting.

        Qty Kirim empty (or every line in full): nothing to split, this delivery itself is ordered."""
        self.ensure_one()
        self._check_request_right()
        if not self.is_sale_delivery or self.state in ("draft", "done", "cancel") or self.delivery_state == "ordered":
            raise UserError(_("%s bukan DO dari SO yang menunggu Perintah Kirim.", self.name))
        self._check_order_date(date)
        active = self.move_ids.filtered(lambda m: m.state not in ("done", "cancel"))
        filled = active.filtered("request_qty")
        wrong = filled.filtered(lambda m: m.request_qty < 0 or m.request_qty > m.product_uom_qty)
        if wrong:
            raise UserError(_("Qty Kirim %s harus antara 0 dan Demand.", wrong[0].product_id.display_name))
        full = not filled or all(not float_compare(m.request_qty, m.product_uom_qty,
                                                   precision_rounding=m.product_uom.rounding) for m in active)
        sent = {m: (m.product_uom_qty if full else m.request_qty) for m in (active if full else filled)}
        qty = lambda value: formatLang(self.env, value, dp="Product Unit of Measure")
        lines = "; ".join("%s %s %s" % (m.product_id.display_name, qty(q), m.product_uom.name) for m, q in sent.items())
        active.write({"request_qty": 0})
        shipment = self if full else self._split_off(sent, {"delivery_state": "ordered"})
        late = self._is_late(date)
        shipment.write({
            "delivery_state": "ordered", "request_date": date, "request_first_date": date,
            "request_user_id": self.env.uid, "request_time": fields.Datetime.now(), "request_late": late,
            "request_note": note, "scheduled_date": self._scheduled_at(date),
        })
        body = _("PERINTAH KIRIM tanggal %(date)s oleh %(user)s", date=format_date(self.env, date),
                 user=self.env.user.name)
        if note:
            body += " (%s)" % note
        body += _(". Dikirim: %s.", lines)
        message = _("Perintah Kirim %(do)s tanggal %(date)s", do=shipment.name, date=format_date(self.env, date))
        if shipment != self:
            body += _(" Sisa tetap di %s (Belum diperintah).", self._get_html_link())
            message += _(", sisa tetap di %s", self.name)
            self.message_post(body=_("Perintah Kirim %(do)s dibuat oleh %(user)s: %(lines)s.",
                                     do=shipment._get_html_link(), user=self.env.user.name, lines=lines))
        if late:
            warning = _("PERINGATAN: lewat batas H-1 jam 15:00, koordinasikan dengan gudang.")
            body += " " + warning
            message += ". " + warning
        shipment.message_post(body=body)
        return self._notify(message, "warning" if late else "success", shipment if shipment != self else None)

    def _change_date(self, date, reason, note=False):
        self.ensure_one()
        self._check_request_right()
        if self.delivery_state != "ordered" or self.state in ("done", "cancel"):
            raise UserError(_("%s belum diperintah atau sudah selesai.", self.name))
        self._check_order_date(date)
        if not reason:
            raise UserError(_("Pilih Alasan ubah tanggal."))
        text = ": ".join(filter(None, [reason, note]))
        old = self.request_date
        self.write({"request_date": date, "scheduled_date": self._scheduled_at(date),
                    "date_change_count": self.date_change_count + 1, "date_change_reason": text})
        self.message_post(body=_("Tanggal Kirim diubah %(old)s -> %(new)s oleh %(user)s. Alasan: %(reason)s",
                                 old=format_date(self.env, old), new=format_date(self.env, date),
                                 user=self.env.user.name, reason=text))
        return self._notify(_("Tanggal Kirim %(do)s diubah ke %(date)s.", do=self.name,
                              date=format_date(self.env, date)), "success")

    def _notify(self, message, kind, open_picking=None):
        """Show the message, then open `open_picking` (the new delivery) or just close the dialog."""
        return {"type": "ir.actions.client", "tag": "display_notification", "params": {
            "title": _("Perintah Kirim"), "message": message, "type": kind, "sticky": False,
            "next": open_picking._open_form() if open_picking else {"type": "ir.actions.act_window_close"}}}

    def _open_form(self):
        return {"type": "ir.actions.act_window", "res_model": "stock.picking", "res_id": self.id,
                "views": [(False, "form")], "target": "current"}

    def _split_off(self, quantities, values):
        """Copy this delivery into a new one that takes `quantities` per move (same way as Odoo's backorder)."""
        self.ensure_one()
        moves = self.env["stock.move"].concat(*quantities)
        if moves.move_line_ids.filtered("picked"):
            raise UserError(_("%s sudah mulai dikerjakan gudang. Tidak bisa dipecah.", self.name))
        moves._do_unreserve()
        # The new document is never Urgent (no star), whatever the original had.
        new = self.copy({"name": "/", "move_ids": [], "move_line_ids": [], "priority": "0", **values})
        new_moves = []
        for move, qty in quantities.items():
            if float_compare(qty, move.product_uom_qty, precision_rounding=move.product_uom.rounding):
                for vals in move._split(move.product_uom._compute_quantity(qty, move.product_id.uom_id)):
                    new_moves.append({**vals, "picking_id": new.id})
            else:
                move.picking_id = new
        new_moves = self.env["stock.move"].create(new_moves)
        new_moves._action_confirm(merge=False)
        new.message_post(body=_("Dipecah dari %s.", self._get_html_link()))
        return new

    def _find_waiting_delivery(self):
        """The open delivery of the same order that still waits for its Perintah Kirim."""
        self.ensure_one()
        return self.search([
            ("sale_id", "=", self.sale_id.id), ("picking_type_id", "=", self.picking_type_id.id),
            ("delivery_state", "=", "waiting"), ("state", "not in", ("done", "cancel")), ("id", "!=", self.id),
        ], order="id desc", limit=1)

    def action_restore_all(self):
        """Pulihkan All: every line goes back to the DO awal and this Perintah Kirim is cancelled."""
        self.ensure_one()
        target = self._return_moves(self.move_ids)
        return target._open_form() if target != self else True

    def _return_moves(self, moves):
        """Give these lines back to the DO awal (Belum diperintah of the same order); returns that delivery.

        When nothing is left here, this Perintah Kirim is cancelled; when it was the whole DO, it waits again."""
        self.ensure_one()
        self._check_request_right()
        if self.delivery_state != "ordered" or self.state in ("done", "cancel"):
            raise UserError(_("Hanya DO Perintah Kirim yang bisa dikembalikan."))
        moves = moves.filtered(lambda m: m.state not in ("done", "cancel"))
        picked = moves.move_line_ids.filtered("picked")
        if picked:
            raise UserError(_("%s sudah mulai disiapkan gudang. Tidak bisa dikembalikan.",
                              picked[0].product_id.display_name))
        active = self.move_ids.filtered(lambda m: m.state not in ("done", "cancel"))
        lines = ", ".join("%s %s %s" % (m.product_id.display_name, formatLang(
            self.env, m.product_uom_qty, dp="Product Unit of Measure"), m.product_uom.name) for m in moves)
        user = self.env.user.name
        target = self._find_waiting_delivery()
        moves._do_unreserve()
        if not target and active == moves:
            # This Perintah Kirim was the whole DO: it simply waits again.
            self._reset_order()
            self.message_post(body=_("Perintah Kirim dikembalikan oleh %(user)s: %(lines)s.", user=user, lines=lines))
            return self
        if not target:
            target = self._split_off({m: m.product_uom_qty for m in moves}, {"delivery_state": "waiting"})
        else:
            for move in moves:
                same = target.move_ids.filtered(
                    lambda m: m.sale_line_id == move.sale_line_id and m.product_id == move.product_id
                    and m.state not in ("done", "cancel"))[:1]
                if same:
                    same._do_unreserve()
                    same.product_uom_qty += move.product_uom._compute_quantity(move.product_uom_qty, same.product_uom)
                    # Its quantity now lives in the DO awal: drop the empty line.
                    move._action_cancel()
                    move.sudo().unlink()
                else:
                    move.picking_id = target
        self.message_post(body=_("Dikembalikan ke %(do)s oleh %(user)s: %(lines)s.", do=target._get_html_link(),
                                 user=user, lines=lines))
        target.message_post(body=_("Dikembalikan dari %(do)s: %(lines)s.", do=self._get_html_link(), lines=lines))
        if active == moves:
            # Nothing left: cancel it and clear the order so it no longer looks like an active Perintah Kirim.
            self.action_cancel()
            self.request_date = False
            self.message_post(body=_("Semua baris dikembalikan ke %s, DO ini dibatalkan.", target._get_html_link()))
        return target

    def action_cancel(self):
        res = super().action_cancel()
        self._mark_cancelled()
        return res

    def _mark_cancelled(self):
        """A cancelled delivery from a sales order shows Status Kirim = Cancel."""
        self.filtered(lambda p: p.is_sale_delivery and p.state == "cancel"
                      and p.delivery_state != "cancel").delivery_state = "cancel"

    def _reset_order(self):
        self.write({"delivery_state": "waiting", "request_date": False, "request_user_id": False,
                    "request_time": False, "request_late": False, "request_note": False})

    # ------------------------------------------------------------------ validate

    def _create_backorder(self):
        backorders = super()._create_backorder()
        for backorder in backorders.filtered("is_sale_delivery"):
            # Validate only allows a backorder when stock is short: flag it and keep the order.
            origin = backorder.backorder_id
            backorder.sudo().write({**{name: origin[name] for name in ORDER_FIELDS},
                                    "scheduled_date": origin.scheduled_date, "short_stock": True})
        return backorders

    def _check_short_stock(self):
        """A backorder is only for missing stock: refuse it while the warehouse still has the rest.

        System flows that ship in parts on purpose can pass the context key `skip_short_stock_check`."""
        if self.env.context.get("skip_short_stock_check"):
            return
        for move in self.move_ids.filtered(lambda m: m.state not in ("done", "cancel") and m.product_id.type == "product"):
            short = move.product_uom_qty - (move.quantity if move.picked else 0.0)
            if float_compare(short, 0.0, precision_rounding=move.product_uom.rounding) <= 0:
                continue
            product = move.product_id
            short = move.product_uom._compute_quantity(short, product.uom_id)
            free = product.with_context(location=move.picking_id.location_id.id).free_qty
            if float_compare(free, short, precision_rounding=product.uom_id.rounding) >= 0:
                raise UserError(_("Stok %(product)s masih ada (%(free)s tersedia untuk sisa %(short)s). Kirim "
                                  "sesuai permintaan. Backorder hanya untuk stok yang kurang.",
                                  product=product.display_name, free=formatLang(self.env, free), short=formatLang(
                                      self.env, short)))

    def _action_done(self):
        sale = self.filtered("is_sale_delivery")
        if self.env.context.get("cancel_backorder"):
            dropped = sale & self.browse(self.env.context.get("picking_ids_not_to_backorder") or [])
            if dropped:
                raise UserError(_("Sisa DO dari SO harus menjadi backorder. Untuk mengurangi pesanan, ubah qty "
                                  "di SO."))
        else:
            sale._check_short_stock()
        return super()._action_done()
