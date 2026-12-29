from datetime import timedelta

from odoo import models
from odoo.exceptions import UserError


class RackBin(models.Model):
    _inherit = 'x_rapi_zone'

    def action_x_move_not_found(self):
        """Rolls that Odoo has in this bin but were not scanned go to DICARI."""
        return self._x_move_rolls('not_found')

    def action_x_move_wrong(self):
        """Rolls scanned here that Odoo has in another location come to this bin."""
        return self._x_move_rolls('wrong')

    def _x_picking_type(self):
        """Rack move type, the one MST Mobile uses: the set id, else MOVE of the main warehouse, else its internal transfers."""
        PickingType = self.env['stock.picking.type']
        type_id = self.env['ir.config_parameter'].sudo().get_param('x_rapi.move_type_id')
        main = [('warehouse_id.code', '=', 'WH')]
        return type_id and PickingType.browse(int(type_id)).exists() \
            or PickingType.search([('sequence_code', '=', 'MOVE')] + main, limit=1) \
            or PickingType.search([('sequence_code', '=', 'INT'), ('code', '=', 'internal')] + main, limit=1)

    def _x_move_rolls(self, kind):
        self._x_check_group('mst17_stock_opname.group_opname_coordinator')
        messages, warning = [], False
        for rack_bin in self:
            if rack_bin.x_state != 'issue':
                raise UserError('%s: only bins with status Discrepancy (scan finished, nothing arrived after the scan) '
                                'can be fixed.' % rack_bin.x_name)
            lots = self.env['x_rapi_line'].search([('x_zone_id', '=', rack_bin.id), ('x_kind', '=', kind)]).x_lot_id
            if not lots:
                continue
            here = dest = rack_bin.x_location_id
            if kind == 'not_found':
                dest = dest.search([('name', '=', 'DICARI'), ('location_id', '=', here.location_id.id)], limit=1)
                if not dest:
                    raise UserError('Location DICARI under %s not found.' % here.location_id.complete_name)
                skip = rack_bin._x_unsure_not_found(lots)
            else:
                skip = rack_bin._x_unsure_wrong(lots)
            if skip:
                messages.append('%s: %d roll(s) NOT moved, rescan / check physically first: %s' % (
                    rack_bin.x_name, len(skip), ', '.join('%s (%s)' % (lot.name, why) for lot, why in list(skip.items())[:5])))
                warning = True
            per_source = {}
            for lot in lots:
                if lot in skip:
                    continue
                quants = self.env['stock.quant'].search(
                    [('lot_id', '=', lot.id), ('location_id.usage', '=', 'internal'), ('quantity', '>', 0)], order='quantity desc')
                # The list can be 30 minutes old: a roll that left this bin meanwhile is not lost.
                quant = (quants.filtered(lambda q: q.location_id == here) if kind == 'not_found' else quants)[:1]
                if quant.location_id == dest and quant:
                    continue
                problem = not quants and 'no stock' or not quant and 'now in %s, skipped' % quants[0].location_id.name \
                    or quant.reserved_quantity > 0 and 'reserved in another transfer, skipped'
                if problem:
                    messages.append('%s: %s' % (lot.name, problem))
                    warning = True
                else:
                    per_source.setdefault(quant.location_id, []).append(quant)
            for source, quants in per_source.items():
                transfer = rack_bin._x_transfer(source, dest, quants)
                messages.append('%s: %d roll(s) %s -> %s' % (transfer.name, len(quants), source.name, dest.name))
        self._x_refresh(self.ids)
        return {'type': 'ir.actions.client', 'tag': 'display_notification', 'params': {
            'title': 'Rack Tidy-up', 'message': '\n'.join(messages) or 'Nothing to move.', 'sticky': True,
            'type': 'warning' if warning else 'success', 'next': {'type': 'ir.actions.client', 'tag': 'soft_reload'}}}

    def _x_unsure_not_found(self, lots):
        """{lot: reason} for rolls that are maybe here: the phone did not know the label, or the roll had just arrived."""
        self.ensure_one()
        skip = {}
        unknown = self.env['x_rapi_line'].search([('x_zone_id', '=', self.id), ('x_kind', '=', 'nostock')])
        unknown = ' '.join(name or '' for name in unknown.mapped('x_name')).upper()
        for lot in lots:
            code = (lot.product_id.default_code or '').upper()
            if len(code) >= 6 and code in unknown:
                skip[lot] = 'unknown label/tag of the same product (%s) was scanned here' % code
        if self.x_scan_date:
            recent = self.env['stock.move.line'].search([
                ('state', '=', 'done'), ('lot_id', 'in', lots.ids), ('location_dest_id', '=', self.x_location_id.id),
                ('date', '>', self.x_scan_date - timedelta(hours=24))])
            for lot in recent.lot_id:
                skip.setdefault(lot, 'put into this bin less than 24 hours before the scan')
        return skip

    def _x_unsure_wrong(self, lots):
        """{lot: reason} for rolls moved by any transfer after they were scanned here.
        A Rack Tidy-up move to DICARI is bookkeeping only, not a physical move."""
        self.ensure_one()
        scanned = {}
        for line in self.env['x_stock_opname_line'].sudo().search([
                ('x_name', '=', self.x_session), ('x_mode', '=', 'rak'), ('x_aktif', '=', True),
                ('x_location_id', '=', self.x_location_id.id), ('x_lot_id', 'in', lots.ids)]):
            when = line.x_waktu or line.create_date
            scanned[line.x_lot_id] = min(scanned.get(line.x_lot_id, when), when)
        skip = {}
        for lot in lots:
            when = scanned.get(lot) or self.x_scan_date
            if when and self.env['stock.move.line'].search_count([
                    ('state', '=', 'done'), ('lot_id', '=', lot.id), ('date', '>', when),
                    '!', '&', ('picking_id.origin', '=like', 'Rack Tidy-up %'), ('location_dest_id.name', '=', 'DICARI')]):
                skip[lot] = 'moved by a transfer after it was scanned here'
        return skip

    def _x_transfer(self, source, dest, quants):
        """One done rack transfer with the full rolls."""
        picking_type = self._x_picking_type()
        if not picking_type:
            raise UserError('No operation type for rack moves (code MOVE) found.')
        demand = {}
        for quant in quants:
            demand[quant.product_id] = demand.get(quant.product_id, 0) + quant.quantity
        places = {'location_id': source.id, 'location_dest_id': dest.id}
        transfer = self.env['stock.picking'].create({
            'picking_type_id': picking_type.id, 'origin': 'Rack Tidy-up %s' % self.x_name, **places,
            'move_ids': [(0, 0, {'name': product.display_name, 'product_id': product.id, 'product_uom': product.uom_id.id,
                                 'product_uom_qty': qty, **places}) for product, qty in demand.items()]})
        move_of = {move.product_id: move.id for move in transfer.move_ids}
        self.env['stock.move.line'].create([{
            'move_id': move_of[quant.product_id], 'picking_id': transfer.id, 'product_id': quant.product_id.id,
            'product_uom_id': quant.product_uom_id.id, 'lot_id': quant.lot_id.id, 'quantity': quant.quantity, 'picked': True,
            **places} for quant in quants])
        count = len(quants)
        transfer.with_context(skip_backorder=True).button_validate()
        if transfer.state != 'done':
            raise UserError('Transfer %s could not be validated (status %s). Nothing was moved.' % (transfer.name, transfer.state))
        # A user without e-mail can not post otherwise.
        sender = self.env.user.email_formatted or self.env.company.email_formatted or 'odoo@localhost'
        transfer.message_post(author_id=self.env.user.partner_id.id, email_from=sender, body='Rack Tidy-up by %s: %d roll(s) to %s.' % (
            self.env.user.name, count, dest.complete_name))
        return transfer
