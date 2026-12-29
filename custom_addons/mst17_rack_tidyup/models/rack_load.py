import re

from odoo import api, fields, models
from odoo.exceptions import UserError

RACK = re.compile(r'([A-Z]+)\.R(\d+)\.B(\d+)\.([A-Z]+)(\d+)')  # A.R01.B02.C1: area, rack, beam, level, position
PALLET = re.compile(r'(AU-\d+)(?:\.(\d+))?')  # AU-01.2


class RackLoad(models.TransientModel):
    """Make the bins and the dashboard card of a warehouse area from its locations."""
    _name = 'x_rapi_load'
    _description = 'Rack Tidy-up - Load Bins'

    x_root_id = fields.Many2one('stock.location', 'Warehouse Area', required=True, domain=[('usage', '=', 'internal'), ('child_ids', '!=', False)])
    x_session = fields.Char('Scan Session', compute='_compute_x_session', store=True, readonly=False,
                            help='Must be the same as the session name in MST Mobile.')

    @api.depends('x_root_id')
    def _compute_x_session(self):
        month = fields.Date.context_today(self).strftime('%Y-%m')
        for load in self:
            load.x_session = load.x_root_id and 'RAPI-%s/%s' % (load.x_root_id.name, month)

    def action_x_load(self):
        """Only adds: bins that already exist in the session stay as they are."""
        self.ensure_one()
        Bin, Session = self.env['x_rapi_zone'], self.env['x_rapi_session']
        Bin._x_check_group('mst17_stock_opname.group_opname_coordinator')
        root, name = self.x_root_id, (self.x_session or '').strip()
        if not name:
            raise UserError('Fill in the scan session.')
        session = Session.search([('x_session', '=', name)], limit=1)
        if session and session.x_root_id != root:
            raise UserError('Scan session %s is already used for %s.' % (name, session.x_name))
        locations = root.child_ids.filtered(lambda l: l.usage == 'internal' and l.name != 'DICARI')
        if not locations:
            raise UserError('%s has no bins.' % root.complete_name)
        new = locations - Bin.search([('x_session', '=', name)]).x_location_id
        Bin.create([{'x_name': location.name, 'x_location_id': location.id, 'x_session': name, 'x_gudang': root.name,
                     **self._x_parse(location.name)} for location in new])
        if not session:
            last = Session.search([], order='x_sequence desc', limit=1)
            Session.create({'x_name': root.name, 'x_session': name, 'x_root_id': root.id, 'x_sequence': last.x_sequence + 1})
        Bin._x_refresh()
        return {'type': 'ir.actions.client', 'tag': 'display_notification', 'params': {
            'title': 'Load Bins', 'type': 'success', 'message': '%s: %d bin(s) added, %d already there.' % (
                root.name, len(new), len(locations) - len(new)),
            'next': self.env['ir.actions.act_window']._for_xml_id('mst17_rack_tidyup.action_rack_dashboard')}}

    @api.model
    def _x_parse(self, name):
        """Type, rack, beam and sort key from the bin name."""
        rack, pallet = RACK.fullmatch(name), PALLET.fullmatch(name)
        if rack:
            area, rack_no, beam_no, level, position = rack.groups()
            kind, group, beam = 'rack', '%s.R%s' % (area, rack_no), '%s.R%s.B%s' % (area, rack_no, beam_no)
            sort = '0|%s|%03d|%03d|%s|%s' % (area, int(rack_no), int(beam_no), level, position)
        elif pallet:
            kind, group, beam = 'au', 'AU', pallet[1]
            sort = '1|%s|%03d|000||0' % (beam, int(pallet[2] or 0))
        else:
            kind, group, number = ('gbl', 'GBL', 2) if name.startswith('GBL-') else ('corridor', 'LORONG', 3) \
                if name.startswith('LORONG') else ('other', 'Other', 4)
            beam, sort = name, '%d|%s|000|000||0' % (number, name)
        return {'x_jenis': kind, 'x_rack': group, 'x_beam': beam, 'x_sort': sort}
