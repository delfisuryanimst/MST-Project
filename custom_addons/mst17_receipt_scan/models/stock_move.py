from odoo import _, models
from odoo.exceptions import UserError


class StockMove(models.Model):
    _inherit = 'stock.move'

    def _action_done(self, cancel_backorder=False):
        moves = super()._action_done(cancel_backorder=cancel_backorder)
        moves.exists()._x_check_scanned()
        return moves

    def _x_check_scanned(self):
        """After the standard steps, so rolls left for a backorder do not count. The error undoes the whole validation."""
        moves = self.filtered(lambda move: move.state == 'done' and move.purchase_line_id and move.product_id.tracking == 'lot')
        if not moves:
            return
        since = self.env['ir.config_parameter'].sudo().get_param('x_scan_wajib_sejak') or '2999-01-01'
        for picking in moves.picking_id:
            warehouse = picking.picking_type_id.warehouse_id
            if warehouse.code != 'WH' or picking.picking_type_id != warehouse.in_type_id or picking.x_scan_izin \
                    or str(picking.create_date)[:19] < since:
                continue
            missing = moves.filtered(lambda move: move.picking_id == picking).move_line_ids.filtered(
                lambda line: line.lot_id and line.quantity and not line.x_scan_ok)
            if missing:
                raise UserError(_(
                    '%(name)s cannot be validated yet: %(count)s rolls are not scanned in MST Mobile.\n- %(rolls)s\n'
                    'Scan them, or ask the Coordinator / Group Leader to allow it with a reason.',
                    name=picking.name, count=len(missing), rolls='\n- '.join(missing.lot_id.mapped('name')[:15])))
