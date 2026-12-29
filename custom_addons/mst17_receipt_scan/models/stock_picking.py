from odoo import _, api, fields, models
from odoo.exceptions import UserError

COORDINATOR = 'mst17_receipt_scan.group_coordinator'


class StockPicking(models.Model):
    _inherit = 'stock.picking'

    x_scan_info = fields.Char('Scan Check', compute='_compute_x_scan_info')
    x_scan_action_id = fields.Integer('Scan Action ID (MST Mobile)', compute='_compute_x_scan_action_id')
    # Not copied: a backorder or return needs its own scan or permission.
    x_scan_izin = fields.Boolean('Allowed without Scan', readonly=True, copy=False)
    x_scan_izin_by = fields.Many2one('res.users', 'Allowed by', readonly=True, copy=False)
    x_scan_izin_at = fields.Datetime('Allowed on', readonly=True, copy=False)
    x_scan_alasan = fields.Text('Reason without Scan', copy=False)

    def _x_scan_lines(self):
        return self.move_line_ids.filtered(lambda line: line.lot_id or line.lot_name)

    @api.depends('move_line_ids.x_scan_ok', 'move_line_ids.lot_id', 'move_line_ids.lot_name', 'picking_type_code')
    def _compute_x_scan_info(self):
        for picking in self:
            lines = picking.picking_type_code == 'incoming' and picking._x_scan_lines()
            picking.x_scan_info = lines and _('%(ok)s / %(total)s rolls scanned', ok=len(lines.filtered('x_scan_ok')),
                                              total=len(lines))

    def _compute_x_scan_action_id(self):
        self.x_scan_action_id = self.env.ref('mst17_receipt_scan.action_scan_receipt').id

    def _x_scan_receipt(self, tags, via):
        """Mark the scanned rolls. A tag is an EPC, a lot name or the QR text <product id>-<lot name>.
        MST Mobile reads the result, so its keys stay Indonesian."""
        self.ensure_one()
        if self.picking_type_code != 'incoming' or self.state in ('done', 'cancel'):
            raise UserError(_('%s is not an open receipt.', self.name))
        lines, by_tag = self._x_scan_lines(), {}
        for line in lines:
            # One roll can be on several lines. Readers may drop the zeros around an EPC.
            epc = (line.lot_id.x_epc or '').upper().strip('0')
            for key in {(line.lot_id.name or line.lot_name).upper(), epc and 'EPC ' + epc} - {''}:
                by_tag[key] = by_tag.get(key, line.browse()) | line
        new, already, others, now = lines.browse(), 0, [], fields.Datetime.now()
        for tag in tags:
            tag = (tag or '').strip().upper()
            product_id, dash, rest = tag.partition('-')
            name = rest if dash and product_id.isdigit() else tag
            found = tag and (by_tag.get('EPC ' + tag.strip('0')) or by_tag.get(name))
            if not found:
                others += [(tag, name)] if tag else []
            elif found <= new or all(found.mapped('x_scan_ok')):
                already += 1
            else:
                new |= found
        new.sudo().write({'x_scan_ok': True, 'x_scan_by': self.env.uid, 'x_scan_at': now, 'x_scan_via': via})
        known = {}
        for lot in others and self.env['stock.lot'].sudo().search(
                ['|', ('x_epc', 'in', [tag for tag, name in others]), ('name', 'in', [name for tag, name in others])]):
            known.update({lot.name: lot.name, lot.x_epc: lot.name})
        return {
            'picking': self.name, 'baru': len(new), 'sudah': already, 'total': len(lines),
            'lain': [known.get(tag) or known[name] for tag, name in others if tag in known or name in known],
            'tidak_dikenal': [tag for tag, name in others if tag not in known and name not in known],
            'terverifikasi': len(lines.filtered('x_scan_ok')),
            'belum': [line.lot_id.name or line.lot_name for line in lines if not line.x_scan_ok][:50]}

    def action_x_allow_without_scan(self):
        self.ensure_one()
        if not self.env.user.has_group(COORDINATOR):
            raise UserError(_('Only the warehouse Coordinator and Group Leaders can allow this.'))
        reason = (self.x_scan_alasan or '').strip()
        if len(reason) < 5:
            raise UserError(_('Write the reason in "Reason without Scan" first, then click the button again.'))
        missing = [line.lot_id.name or line.lot_name for line in self._x_scan_lines() if not line.x_scan_ok]
        self.sudo().write({'x_scan_izin': True, 'x_scan_izin_by': self.env.uid, 'x_scan_izin_at': fields.Datetime.now()})
        self.sudo().message_post(author_id=self.env.ref('base.partner_root').id, body=_(
            'Allowed without scan by %(user)s. Reason: %(reason)s. Rolls not scanned (%(count)s): %(rolls)s',
            user=self.env.user.name, reason=reason, count=len(missing), rolls=', '.join(missing[:30])))
