from odoo import fields, models
from odoo.exceptions import UserError

TOLERANCE = 0.005
NOT_READY_AREAS = {'QC0500', 'SAM0500'}  # QC and samples, not Ready to Sell


class MoveReserved(models.Model):
    """Kept after the move as a log of who moved which rolls."""
    _name = 'x_move_reserved'
    _description = 'Move Reserved Rolls'
    _order = 'id'
    _rec_name = 'x_picking_id'

    x_picking_id = fields.Many2one('stock.picking', 'Delivery', ondelete='cascade')
    x_partner_id = fields.Many2one('res.partner', 'Customer')
    x_root_id = fields.Many2one('stock.location', 'Warehouse Area')
    x_dest_id = fields.Many2one('stock.location', 'Move To')
    x_lot_ids = fields.Many2many('stock.lot', 'x_move_reserved_lot_rel', string='Rolls to Move')
    x_all_lot_ids = fields.Many2many('stock.lot', 'x_move_reserved_all_rel', string='Reserved Rolls')
    x_info = fields.Text('Now In')
    x_move_id = fields.Char('Rack Transfer')
    x_done = fields.Boolean('Done')

    def action_x_move(self):
        """Release the rolls, move the stock and reserve the same rolls again on the same delivery lines.
        One transaction: any check that fails raises, so nothing is changed."""
        self.ensure_one()
        picking, dest = self.x_picking_id, self.x_dest_id
        self._x_check_request()
        rolls = picking._x_reserved_rolls()
        if len(rolls.lot_id) != len(rolls):
            raise UserError('%s has the same roll on more than one line. Fix the delivery first.' % picking.name)
        lines = rolls.filtered(lambda l: l.lot_id in self.x_lot_ids)
        if len(lines) != len(self.x_lot_ids):
            raise UserError('The rolls of %s changed since this window was opened. Close it and open it again.' % picking.name)
        lines = lines.filtered(lambda l: l.location_id != dest)
        if not lines:
            raise UserError('All selected rolls are already in %s.' % dest.name)
        for line in lines:
            self._x_check_roll(line)

        before = self._x_snapshot()
        kept = [(line, line.location_id, line.quantity, line.picked) for line in lines]
        lines.write({'quantity': 0})
        transfers = self.env['stock.picking']
        for source in lines.location_id:
            transfers |= self._x_move_stock(source, [(line, qty) for line, location, qty, _picked in kept if location == source])
        for line, _location, qty, picked in kept:
            line.write({'location_id': dest.id, 'quantity': qty})
            if line.picked != picked:
                line.picked = picked

        self.env.flush_all()
        self.env.invalidate_all()
        if self._x_snapshot() != before:
            raise UserError('The rolls, quantities or status of %s would change. Nothing was moved.' % picking.name)
        for line, _location, qty, _picked in kept:
            quant = self._x_stock(line.lot_id)
            if len(quant) != 1 or quant.location_id != dest or line.location_id != dest \
                    or abs(quant.quantity - qty) > TOLERANCE or abs(quant.reserved_quantity - qty) > TOLERANCE:
                raise UserError('%s would not stay reserved in %s. Nothing was moved.' % (line.lot_id.name, dest.name))
        return self._x_finish(transfers, len(kept), rolls)

    def _x_check_request(self):
        picking, dest = self.x_picking_id, self.x_dest_id
        if self.x_done:
            raise UserError('This move was already done (%s).' % self.x_move_id)
        if not picking or picking.state in ('draft', 'done', 'cancel'):
            raise UserError('%s is %s, its rolls can not be moved here.' % (picking.name, picking.state))
        if not dest or not self.x_lot_ids:
            raise UserError('Choose the destination bin and at least one roll.')
        if dest.usage != 'internal' or dest.child_ids or dest.name == 'DICARI':
            raise UserError('%s is not a bin.' % dest.complete_name)
        if NOT_READY_AREAS.intersection(dest.complete_name.split('/')):
            raise UserError('%s is a QC / sample area. Its stock is not Ready to Sell, so reserved rolls can not be moved there.' % dest.complete_name)
        if not dest.search_count([('id', '=', dest.id), ('id', 'child_of', picking.location_id.id)]):
            raise UserError('%s ships from %s. Choose a bin inside that area.' % (picking.name, picking.location_id.complete_name))

    def _x_stock(self, lot):
        return self.env['stock.quant'].sudo().search(
            [('lot_id', '=', lot.id), ('location_id.usage', '=', 'internal'), ('quantity', '!=', 0)])

    def _x_check_roll(self, line):
        """Only a full roll that is in one place and reserved for this delivery alone."""
        lot, quant = line.lot_id, self._x_stock(line.lot_id)
        if len(quant) != 1 or quant.location_id != line.location_id:
            raise UserError('%s: the stock is not (only) in %s. Check this roll first.' % (lot.name, line.location_id.complete_name))
        if line.package_id or line.owner_id or line.product_uom_id != quant.product_uom_id \
                or abs(quant.quantity - line.quantity) > TOLERANCE or abs(quant.reserved_quantity - line.quantity) > TOLERANCE:
            raise UserError('%s: stock %.2f, reserved %.2f, in %s %.2f. Only a full roll reserved for one delivery can be moved.' % (
                lot.name, quant.quantity, quant.reserved_quantity, self.x_picking_id.name, line.quantity))

    def _x_snapshot(self):
        picking = self.x_picking_id
        return (picking.state, sorted((l.id, l.lot_id.id, l.quantity) for l in picking._x_reserved_rolls()),
                sorted((m.id, m.product_uom_qty, m.quantity, m.state) for m in picking.move_ids))

    def _x_picking_type(self):
        """Rack move type (MOVE) of the main warehouse, else the internal transfers (INT) of the delivery's warehouse.
        Not int_type_id first: that one can be renamed, e.g. to QC Proces."""
        PickingType, warehouse = self.env['stock.picking.type'], self.x_picking_id.picking_type_id.warehouse_id
        picking_type = PickingType.search([('sequence_code', '=', 'MOVE'), ('warehouse_id.code', '=', 'WH')], limit=1) \
            or PickingType.search([('sequence_code', '=', 'INT'), ('code', '=', 'internal'), ('warehouse_id', '=', warehouse.id)], limit=1) \
            or warehouse.int_type_id
        if not picking_type:
            raise UserError('No operation type for rack moves (code MOVE) found.')
        return picking_type

    def _x_move_stock(self, source, rolls):
        """One done transfer from a source bin, rolls = [(delivery line, qty)]."""
        dest, demand = self.x_dest_id, {}
        for line, qty in rolls:
            demand[line.product_id] = demand.get(line.product_id, 0) + qty
        places = {'location_id': source.id, 'location_dest_id': dest.id}
        transfer = self.env['stock.picking'].create({
            'picking_type_id': self._x_picking_type().id, 'origin': 'Move Reserved %s' % self.x_picking_id.name, **places,
            'move_ids': [(0, 0, {'name': product.display_name, 'product_id': product.id, 'product_uom': product.uom_id.id,
                                 'product_uom_qty': qty, **places}) for product, qty in demand.items()]})
        move_of = {move.product_id: move.id for move in transfer.move_ids}
        self.env['stock.move.line'].create([{
            'move_id': move_of[line.product_id], 'picking_id': transfer.id, 'product_id': line.product_id.id, 'lot_id': line.lot_id.id,
            'product_uom_id': line.product_uom_id.id, 'quantity': qty, 'picked': True, **places} for line, qty in rolls])
        transfer.with_context(skip_backorder=True).button_validate()
        if transfer.state != 'done':
            raise UserError('%s could not be validated (status %s). Nothing was changed.' % (transfer.name, transfer.state))
        self._x_post(transfer, 'Move Reserved Rolls by %s: %d roll(s) stay reserved for %s.' % (
            self.env.user.name, len(rolls), self.x_picking_id.name))
        return transfer

    def _x_post(self, picking, body):
        # A user without e-mail can not post otherwise.
        sender = self.env.user.email_formatted or self.env.company.email_formatted or 'odoo@localhost'
        picking.message_post(author_id=self.env.user.partner_id.id, email_from=sender, body=body)

    def _x_finish(self, transfers, moved, rolls):
        picking, dest, names = self.x_picking_id, self.x_dest_id, ', '.join(transfers.mapped('name'))
        self.write({'x_done': True, 'x_move_id': names})
        self._x_post(picking, 'Move Reserved Rolls by %s: %d of %d roll(s) moved to %s (%s). The rolls stay reserved for this delivery.' % (
            self.env.user.name, moved, len(rolls), dest.complete_name, names))
        left = len(rolls.filtered(lambda l: l.location_id != dest))
        message = '%d roll(s) moved to %s (%s), still reserved for %s.' % (moved, dest.name, names, picking.name)
        if left:
            message += ' Attention: %d roll(s) of this delivery are in another location.' % left
        return {'type': 'ir.actions.client', 'tag': 'display_notification', 'params': {
            'title': 'Move Reserved Rolls', 'sticky': True, 'type': 'warning' if left else 'success', 'message': message,
            'next': {'type': 'ir.actions.act_window_close'}}}
