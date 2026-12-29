from odoo import fields, models
from odoo.exceptions import AccessError, UserError

from .opname_summary import OpnameSummary


class StockOpname(models.Model):
    _name = 'x_stock_opname'
    _description = 'Stock Opname - Session'
    _order = 'id'
    _rec_name = 'x_name'

    x_name = fields.Char('Session Code', required=True)
    x_aktif = fields.Boolean('Active', default=True)
    x_area = fields.Char('Area (comma separated)')
    x_tanggal = fields.Datetime('Cut-off Date')
    x_catatan = fields.Text('Notes')

    def _x_check_coordinator(self):
        # Coordinators only read sessions, the results are written with sudo.
        user = self.env.user
        if not self.env.su and not (user.has_group('stock.group_stock_manager') or user.has_group('mst17_stock_opname.group_opname_coordinator')):
            raise AccessError('Only an Inventory Administrator or an Opname Coordinator can do this.')
        self.check_access_rights('read')
        self.check_access_rule('read')

    def action_x_calculate(self):
        self._x_check_coordinator()
        action = False
        for session in self:
            counts = OpnameSummary(session).run()
            action = {
                'type': 'ir.actions.client', 'tag': 'display_notification',
                'params': {
                    'title': 'Calculate Summary %s' % session.x_name, 'type': 'success', 'sticky': True,
                    'message': ', '.join('%s: %s' % item for item in counts.items()),
                    'next': {
                        'type': 'ir.actions.act_window', 'name': 'Results %s' % session.x_name, 'res_model': 'x_stock_opname_line',
                        'view_mode': 'tree,pivot', 'views': [[False, 'list'], [False, 'pivot']], 'domain': [('x_name', '=', session.x_name)],
                        'context': {'search_default_g_status': 1, 'search_default_aktif': 1}}}}
        return action

    def action_x_fill_counted(self):
        """Fill Counted Quantity in Physical Inventory from the rack counts. Stock changes only on Apply."""
        self._x_check_coordinator()
        self.ensure_one()
        lines = self.env['x_stock_opname_line'].sudo().search([('x_name', '=', self.x_name), ('x_aktif', '=', True)])
        if not lines or not all(lines.mapped('x_status')):
            raise UserError('Run Calculate Summary first for session %s.' % self.x_name)
        racks = lines.filtered(lambda l: l.x_mode != 'area')
        usable = racks.filtered(lambda l: l.x_lot_id and l.x_status in ('cocok', 'selisih', 'salah_lokasi', 'tidak_ditemukan', 'tidak_ada_stok'))
        # The count is the stock at cut-off. Writing it on a lot that moved since then would bring back sold or moved rolls.
        moved = self._x_moved_lots(usable.x_lot_id)
        target, product = {}, {}
        for line in usable.filtered(lambda l: l.x_lot_id not in moved):
            lot = line.x_lot_id
            # A matched label can be in yards while Odoo has meters.
            qty = line.x_qty_odoo if line.x_status == 'cocok' else line.x_qty_count
            key = (lot.id, line.x_location_id.id)
            target[key] = max(target.get(key, 0.0), qty)
            product[lot.id] = line.x_product_id.id or lot.product_id.id
            if line.x_status == 'salah_lokasi' and line.x_location_odoo_id:
                target.setdefault((lot.id, line.x_location_odoo_id.id), 0.0)

        Quant = self.env['stock.quant'].sudo().with_context(inventory_mode=True)
        quants, created = Quant, 0
        for (lot_id, location_id), qty in target.items():
            quant = Quant.search([('lot_id', '=', lot_id), ('location_id', '=', location_id)], limit=1)
            if not quant:
                quant = Quant.create({'product_id': product[lot_id], 'lot_id': lot_id, 'location_id': location_id, 'inventory_quantity': qty})
                created += 1
            quant.write({'inventory_quantity': qty, 'inventory_quantity_set': True})
            quants |= quant
        skipped = len(racks) - len(usable)
        return {
            'type': 'ir.actions.act_window', 'name': 'Physical Inventory - %s (%s filled, %s moved after cut-off, %s skipped)' % (
                self.x_name, len(quants), len(moved), skipped),
            'res_model': 'stock.quant', 'view_mode': 'tree',
            'views': [(self.env.ref('stock.view_stock_quant_tree_inventory_editable').id, 'tree')], 'domain': [('id', 'in', quants.ids)],
            'context': {'inventory_mode': True, 'inventory_report_mode': True, 'search_default_filter_in_date': 0,
                        'default_inventory_quantity_set': True},
            'help': '%s lines filled (%s new quants). To finish manually: %s lots moved after cut-off, '
                    '%s lines skipped (Counted Twice, label qty needs measuring, no lot).' % (len(quants), created, len(moved), skipped)}

    def _x_moved_lots(self, lots):
        if not self.x_tanggal or not lots:
            return lots.browse()
        return self.env['stock.move.line'].sudo().search([
            ('state', '=', 'done'), ('date', '>', self.x_tanggal), ('lot_id', 'in', lots.ids),
            '|', ('location_id.usage', '=', 'internal'), ('location_dest_id.usage', '=', 'internal')]).lot_id
