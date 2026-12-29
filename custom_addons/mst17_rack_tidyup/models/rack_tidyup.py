from odoo import fields, models
from odoo.exceptions import AccessError

GSHEET_KINDS = ('gs_missing', 'gs_extra')


class RackBin(models.Model):
    _name = 'x_rapi_zone'
    _description = 'Rack Tidy-up - Bin'
    _order = 'x_sort, id'
    _rec_name = 'x_name'

    x_name = fields.Char('Bin')
    x_location_id = fields.Many2one('stock.location', 'Location', index=True, ondelete='restrict')
    x_session = fields.Char('Scan Session', index=True)
    x_gudang = fields.Char('Warehouse Area')
    x_rack = fields.Char('Rack')
    x_beam = fields.Char('Beam', index=True)
    x_jenis = fields.Selection([
        ('rack', 'Rack Cell'), ('au', 'AU Pallet'), ('gbl', 'GBL Zone'), ('corridor', 'Corridor'), ('other', 'Other')], 'Type')
    x_sort = fields.Char('Sort Key')
    x_state = fields.Selection([
        ('todo', 'Not Scanned'), ('scanning', 'Scanning'), ('issue', 'Discrepancy'), ('rescan', 'Rescan Needed'),
        ('ok', 'Matched')], 'Status')
    x_note = fields.Char('Note')
    x_scan_date = fields.Datetime('Scan Finished')
    x_device = fields.Char('Device')
    x_refresh = fields.Datetime('Last Refresh')
    x_line_ids = fields.One2many('x_rapi_line', 'x_zone_id', 'Rolls to Fix', domain=[('x_kind', 'not in', GSHEET_KINDS)])

    x_roll_odoo = fields.Integer('Rolls in Odoo')
    x_qty_odoo = fields.Float('Qty in Odoo')
    x_roll_scan = fields.Integer('Rolls Scanned')
    x_roll_match = fields.Integer('Matched Rolls')
    x_not_found = fields.Integer('Not Found')
    x_wrong = fields.Integer('Wrong Location')
    x_nostock = fields.Integer('No Stock in Odoo')
    x_arrived = fields.Integer('Arrived After Scan')
    x_moved = fields.Integer('Moved Out After Scan')
    x_n_ok = fields.Integer('Matched Bins')
    x_n_open = fields.Integer('Bins to Act On')

    # Result of the old GSheet project, information only
    x_gs_status = fields.Char('GSheet Status')
    x_gs_kat = fields.Selection([
        ('verified', 'Matches Odoo'), ('empty', 'Empty, Nothing Scanned'), ('changed', 'Scan Does Not Match Odoo'),
        ('not_verified', 'Not Verified'), ('missing', 'Not Scanned in GSheet')], 'GSheet Check')
    x_gs_nosn = fields.Integer('GSheet Rows Without Serial')
    x_gs_n_missing = fields.Integer('GSheet: in Odoo, Not Scanned')
    x_gs_n_extra = fields.Integer('GSheet: Scanned, Not in Odoo Here')
    x_gs_line_ids = fields.One2many('x_rapi_line', 'x_zone_id', 'GSheet Problem Rolls', domain=[('x_kind', 'in', GSHEET_KINDS)])

    x_plan = fields.Selection([
        ('1', '1 Scan First'), ('2', '2 Scan Next'), ('3', '3 Check Carefully'), ('4', '4 Scan Later'), ('5', '5 Empty Check')],
        'Scan Priority')
    x_plan_reason = fields.Char('Reason')
    x_plan_beam = fields.Integer('Scan First Bins in Beam')
    x_last_move = fields.Datetime('Last Movement')
    x_reserved = fields.Integer('Reserved Rolls')

    def _x_check_group(self, group):
        """Object buttons can be called by any user, and the refresh works with sudo."""
        if not (self.env.su or self.env.user.has_group(group)):
            raise AccessError('You are not allowed to use this Rack Tidy-up button.')

    def action_x_refresh(self):
        self._x_check_group('stock.group_stock_user')
        self._x_refresh()

    def action_x_rescan(self):
        """Open the bins again in MST Mobile: the old scan lines become inactive, the bin status Reopened."""
        self._x_check_group('mst17_stock_opname.group_opname_coordinator')
        for rack_bin in self:
            scans = [('x_name', '=', rack_bin.x_session), ('x_mode', '=', 'rak'), ('x_location_id', '=', rack_bin.x_location_id.id)]
            self.env['x_stock_opname_line'].search(scans + [('x_aktif', '=', True)]).write({'x_aktif': False})
            self.env['x_stock_opname_lokasi'].search(scans, order='id desc', limit=1).write(
                {'x_state': 'dibuka', 'x_alasan': 'Rescan from Rack Tidy-up by %s' % self.env.user.name})
        self._x_refresh(self.ids)


class RackLine(models.Model):
    _name = 'x_rapi_line'
    _description = 'Rack Tidy-up - Roll to Fix'
    _order = 'x_zone_id, x_kind, id'
    _rec_name = 'x_name'

    x_name = fields.Char('Roll')
    x_zone_id = fields.Many2one('x_rapi_zone', 'Bin', index=True, ondelete='cascade')
    x_kind = fields.Selection([
        ('not_found', 'Not Found (in Odoo, not scanned)'), ('wrong', 'Wrong Location (scanned here, Odoo elsewhere)'),
        ('nostock', 'No Stock in Odoo'), ('arrived', 'Arrived After Scan'), ('moved', 'Moved Out After Scan'),
        ('gs_missing', 'GSheet: in Odoo here, not scanned'), ('gs_extra', 'GSheet: scanned here, not in Odoo here')], 'Problem')
    x_lot_id = fields.Many2one('stock.lot', 'Lot/Serial', ondelete='set null')
    x_product_id = fields.Many2one('product.product', 'Product', ondelete='set null')
    x_qty = fields.Float('Qty')
    x_location_now_id = fields.Many2one('stock.location', 'Location in Odoo Now', ondelete='set null')


class RackSession(models.Model):
    _name = 'x_rapi_session'
    _description = 'Rack Tidy-up - Warehouse'
    _order = 'x_sequence, id'
    _rec_name = 'x_name'

    x_name = fields.Char('Warehouse Area')
    x_session = fields.Char('Scan Session')
    x_sequence = fields.Integer('Sequence')
    x_root_id = fields.Many2one('stock.location', 'Location', ondelete='restrict')
    x_n_bin = fields.Integer('Bins')
    x_n_todo = fields.Integer('Not Scanned')
    x_n_scanning = fields.Integer('Scanning')
    x_n_issue = fields.Integer('Discrepancy')
    x_n_rescan = fields.Integer('Rescan Needed')
    x_n_ok = fields.Integer('Matched')
    x_pct_scanned = fields.Float('Scanned %')
    x_pct_ok = fields.Float('Matched %')
    x_roll_odoo = fields.Integer('Rolls in Odoo')
    x_roll_scan = fields.Integer('Rolls Scanned')
    x_roll_match = fields.Integer('Matched Rolls')
    x_not_found = fields.Integer('Not Found')
    x_wrong = fields.Integer('Wrong Location')
    x_nostock = fields.Integer('No Stock in Odoo')
    x_n_beam = fields.Integer('Beams')
    x_n_beam_done = fields.Integer('Beams Done')
    x_gs_ok = fields.Integer('GSheet Matches Odoo')
    x_gs_bad = fields.Integer('GSheet Needs Attention')
    x_refresh = fields.Datetime('Last Refresh')

    def action_x_open_bins(self):
        """Bins of this warehouse; the dashboard numbers pass the status in the context."""
        self.ensure_one()
        state = self.env.context.get('rapi_state')
        domain, title = [('x_session', '=', self.x_session)], 'Bins'
        if state == 'act':
            domain, title = domain + [('x_state', 'in', ['issue', 'rescan'])], 'Needs Action'
        elif state == 'gs':
            domain, title = domain + [('x_gs_kat', '!=', 'verified')], 'GSheet Needs Attention'
        elif state:
            domain = domain + [('x_state', '=', state)]
            title = dict(self.env['x_rapi_zone']._fields['x_state'].selection).get(state, state)
        return {'type': 'ir.actions.act_window', 'name': '%s - %s' % (self.x_name, title), 'res_model': 'x_rapi_zone',
                'view_mode': 'tree,form', 'views': [(False, 'tree'), (False, 'form')], 'domain': domain,
                'context': {'group_by': ['x_beam']} if self.env.context.get('rapi_beam') else {}}
