from odoo import _, models
from odoo.exceptions import UserError
from odoo.tools import float_compare


class SaleOrder(models.Model):
    _inherit = "sale.order"

    def action_restore_delivery(self):
        """Pulihkan Kiriman: quantities whose delivery was cancelled get a delivery again (Belum diperintah)."""
        self.env["stock.picking"]._check_request_right()
        for order in self:
            if order.state != "sale":
                raise UserError(_("%s belum dikonfirmasi atau sudah dibatalkan.", order.name))
            lines = order.order_line.filtered(
                lambda l: l.product_id.type in ("product", "consu") and not l.display_type and float_compare(
                    l._get_qty_procurement(), l.product_uom_qty, precision_rounding=l.product_uom.rounding) < 0)
            if not lines:
                raise UserError(_("Semua qty %s sudah punya DO. Tidak ada yang perlu dipulihkan.", order.name))
            lines._action_launch_stock_rule()
            pickings = lines.move_ids.picking_id.filtered(lambda p: p.delivery_state == "waiting")
            order.message_post(body=_("Pulihkan Kiriman oleh %(user)s: %(lines)s. DO: %(do)s", user=self.env.user.name,
                                      lines=", ".join(lines.product_id.mapped("display_name")),
                                      do=", ".join(pickings.mapped("name"))))
        return True
