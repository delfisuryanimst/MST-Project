from odoo import fields, models


class StockMoveLine(models.Model):
    _inherit = 'stock.move.line'

    x_scan_ok = fields.Boolean('Scanned', readonly=True)
    x_scan_by = fields.Many2one('res.users', 'Scanned by', readonly=True)
    x_scan_at = fields.Datetime('Scan Time', readonly=True)
    x_scan_via = fields.Selection([('rfid', 'RFID'), ('qr', 'QR')], 'Scanned with', readonly=True)

    def write(self, vals):
        """Another roll on the line must be scanned again. A typed lot name that becomes a lot is the same roll."""
        if 'lot_id' in vals and 'x_scan_ok' not in vals:
            changed = self.filtered(lambda line: line.x_scan_ok and line.lot_id and line.lot_id.id != vals['lot_id'])
            if changed:
                super(StockMoveLine, changed).write({'x_scan_ok': False, 'x_scan_by': False, 'x_scan_at': False, 'x_scan_via': False})
        return super().write(vals)
