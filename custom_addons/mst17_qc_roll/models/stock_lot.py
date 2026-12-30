import re

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools import float_compare, float_round

ROLL_ID = re.compile(r"^R(\d{2})-(\d{6})$")
INSPECTOR_GROUP = "mst17_qc_roll.group_qc_inspector"
# Roll data that a piece, a B Grade lot or a product change lot takes over from its roll.
ROLL_DATA = ("mst_lot_warna", "mst_pcs_vendor", "mst_po_id", "mst_k3l", "mst_asi_name")


def epc_v4(name):
    """EPC v4 of an ID Roll: "4" + zeros + year (2 digits) + number (6 digits), 32 hex.
    R26-000123 -> 40000000000000000000000026000123."""
    match = ROLL_ID.match(name or "")
    return match and "4" + "0" * 23 + match.group(1) + match.group(2)


class StockLot(models.Model):
    _inherit = "stock.lot"

    mst_is_roll_id = fields.Boolean(string="ID Roll", readonly=True, copy=False,
                                    help="The lot name is an ID Roll (R26-000123) that never changes.")
    mst_lot_warna = fields.Char(string="Lot Warna", tracking=True, copy=False)
    mst_pcs_vendor = fields.Char(string="No. Pcs", copy=False, help="Piece number of the vendor.")
    mst_po_id = fields.Many2one("purchase.order", string="PO", copy=False)
    mst_k3l = fields.Char(string="K3L", copy=False)
    mst_asi_name = fields.Char(string="Nama ASI (Denim)", copy=False, help="Lot name given by ASI (old QR).")
    mst_item_a_id = fields.Many2one(
        "product.product", string="Item A", tracking=True, copy=False,
        help="For a B Grade lot: the Grade A product it came from.")
    mst_origin_lot_id = fields.Many2one(
        "stock.lot", string="Lot Asal", copy=False, readonly=True,
        help="For a piece cut from another roll: the roll it was cut from.")
    mst_history_ids = fields.One2many("mst.roll.history", "lot_id", string="Roll History")
    # What the last printed label shows (FDD R-13).
    mst_label_qty = fields.Float(string="Label Qty", readonly=True, copy=False, digits=(16, 2))
    mst_label_lot_warna = fields.Char(string="Label Lot Warna", readonly=True, copy=False)
    mst_label_product_id = fields.Many2one("product.product", string="Label Product", readonly=True, copy=False)
    mst_need_reprint = fields.Boolean(
        string="Label Needs Printing", compute="_compute_mst_need_reprint",
        help="The qty, Lot Warna or product of the roll is not the one on its last label (or it has none yet).")

    @api.depends("mst_is_roll_id", "product_id", "product_qty", "mst_lot_warna", "mst_label_qty",
                 "mst_label_lot_warna", "mst_label_product_id")
    def _compute_mst_need_reprint(self):
        for lot in self:
            lot.mst_need_reprint = bool(lot.mst_is_roll_id and lot.product_qty > 0 and (
                lot.mst_label_product_id != lot.product_id
                or (lot.mst_label_lot_warna or "") != (lot.mst_lot_warna or "")
                or float_compare(lot.mst_label_qty, lot.product_qty,
                                 precision_rounding=lot.product_uom_id.rounding or 0.01)))

    def _mst_label_values(self):
        self.ensure_one()
        return {"mst_label_qty": self.product_qty, "mst_label_lot_warna": self.mst_lot_warna,
                "mst_label_product_id": self.product_id.id}

    def action_mst_mark_printed(self):
        """The warehouse printed the labels of these rolls: remember what the labels show."""
        lots = self.filtered("mst_is_roll_id")
        for lot in lots:
            lot.sudo().write(lot._mst_label_values())
            lot._roll_event("label", False, "%s %s" % (lot.mst_label_qty, lot.product_uom_id.name),
                            None, lot.mst_lot_warna)
        return True

    @api.model
    def _mst_find_rolls(self, names):
        """Rolls by ID Roll (typed or scanned), preferring the lot that has stock (TSD appendix C)."""
        lots, missing = self.browse(), []
        for name in dict.fromkeys(n.strip() for n in names if n and n.strip()):
            found = self.search([("name", "=", name)])
            lot = found.filtered(lambda l: l.product_qty > 0)[:1] or found[:1]
            if lot:
                lots |= lot
            else:
                missing.append(name)
        if missing:
            raise UserError(_("ID Roll not found: %s", ", ".join(missing)))
        return lots

    @api.model
    def mst_set_lot_warna(self, names, lot_warna):
        """FDD R-04, also called by MST Mobile over RPC: one Lot Warna for many rolls.
        A roll waiting in a draft Roll Inspection gets it as result (written on Validate);
        any other roll gets it at once, with a history line. Returns the number of rolls."""
        if not self.env.user.has_group(INSPECTOR_GROUP):
            raise AccessError(_("Only a QC Inspector can change the Lot Warna."))
        lot_warna = (lot_warna or "").strip()
        if not lot_warna:
            raise UserError(_("Fill the Lot Warna."))
        lots = self._mst_find_rolls(names)
        drafts = self.env["mst.qc.inspection"].search([("lot_id", "in", lots.ids), ("result_state", "=", "draft")])
        drafts.write({"lot_warna_result": lot_warna})
        old = (lots - drafts.lot_id).filtered(lambda lot: lot._mst_old_name())
        if old:
            raise UserError(_("The Lot Warna is part of the lot name of an old roll, so it needs a Roll Inspection: %s",
                              ", ".join(old.mapped("name"))))
        for lot in lots - drafts.lot_id:
            if (lot.mst_lot_warna or "") != lot_warna:
                lot._roll_event("lot_warna", lot.mst_lot_warna, lot_warna)
                lot.sudo().mst_lot_warna = lot_warna
        return len(lots)

    @api.model_create_multi
    def create(self, vals_list):
        has_epc = "x_epc" in self._fields
        for vals in vals_list:
            if ROLL_ID.match(vals.get("name") or ""):
                vals.setdefault("mst_is_roll_id", True)
                if has_epc:
                    vals.setdefault("x_epc", epc_v4(vals["name"]))
        return super().create(vals_list)

    # ------------------------------------------------------------------ old lot names (before ID Roll)

    def _mst_old_name(self):
        """Parts of a standard old name, PO.item.lotwarna.pcs.qty or PO.Bitem.Aitem.lotwarna.pcs.qty.
        None for an ID Roll and for a name that does not fit: that one is never guessed (FDD appendix C)."""
        self.ensure_one()
        parts = (self.name or "").split(".")
        if (self.mst_is_roll_id or len(parts) not in (5, 6) or not re.fullmatch(r"P\d+", parts[0])
                or not all(re.fullmatch(r"\w+", part) for part in parts) or not parts[-1].isdigit()
                or parts[1] != self.product_id.default_code):
            return None
        items = parts[1:-3]
        if len(items) == 2 and not self.env["product.product"].sudo().search_count(
                [("default_code", "=", items[1])], limit=1):
            return None
        return {"po": parts[0], "items": items, "lot_warna": parts[-3], "pcs": parts[-2]}

    def _mst_new_name(self, qty, lot_warna=None, product=None, downgrade=False):
        """Old-format name of this roll after QC; None when its own name is not standard.
        Rule measured on the live Stock Conversions: qty x 100 in 5 digits, the B Grade item before the A item."""
        old = self._mst_old_name()
        if not old or (product and not product.default_code):
            return None
        items = old["items"]
        if product and product != self.product_id:
            code = product.default_code
            if downgrade and len(items) == 1:
                items = [code] + items
            elif code == items[-1]:  # B Grade back to its A item
                items = [code]
            else:
                items = [code] + items[1:]
        return ".".join([old["po"], *items, lot_warna or old["lot_warna"], old["pcs"],
                         "%05d" % float_round(qty * 100, precision_digits=0)])

    def _mst_fill_old_data(self):
        """Fill the empty roll fields of old rolls from their name (FDD appendix C)."""
        for lot in self.sudo():
            old = lot._mst_old_name()
            if not old:
                continue
            values = {"mst_lot_warna": old["lot_warna"], "mst_pcs_vendor": old["pcs"]}
            if not lot.mst_po_id:
                orders = self.env["purchase.order"].sudo().search(
                    ["|", ("name", "=", old["po"]), ("name", "=like", old["po"] + " %")], limit=2)
                values["mst_po_id"] = orders.id if len(orders) == 1 else False
            if len(old["items"]) == 2 and not lot.mst_item_a_id:
                values["mst_item_a_id"] = self.env["product.product"].sudo().search(
                    [("default_code", "=", old["items"][1])], limit=1).id
            values = {key: value for key, value in values.items() if value and not lot[key]}
            if values:
                lot.write(values)

    def _mst_roll_data(self):
        self.ensure_one()
        return {name: self[name].id if name == "mst_po_id" else self[name] for name in ROLL_DATA}

    def _mst_move_epc(self, target, document):
        """Give the RFID tag to the lot that holds the roll now (same name, other product).
        Only when this lot is empty, so a scan never finds a lot without stock."""
        self.ensure_one()
        if "x_epc" not in self._fields or not self.x_epc or target.x_epc:
            return
        self.invalidate_recordset(["product_qty"])
        if self.product_qty > 0:
            return
        epc = self.x_epc
        self.sudo().x_epc = False
        target.sudo().x_epc = epc
        self._roll_event("epc", epc, False, document, target.product_id.display_name)
        target._roll_event("epc", False, epc, document, self.product_id.display_name)

    def _roll_event(self, event, old_value=False, new_value=False, document=None, note=False):
        """Add one line to the roll history. Only the module code writes it (users cannot)."""
        self.env["mst.roll.history"].sudo().create([{
            "lot_id": lot.id,
            "event": event,
            "old_value": "" if old_value in (False, None) else str(old_value),
            "new_value": "" if new_value in (False, None) else str(new_value),
            "res_model": document._name if document else False,
            "res_id": document.id if document else False,
            "note": note or False,
        } for lot in self])
