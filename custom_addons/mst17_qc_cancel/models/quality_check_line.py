from markupsafe import Markup

from odoo import fields, models
from odoo.exceptions import UserError

GROUP = 'mst17_qc_cancel.group_cancel_qc'
CLOSED = ('done', 'cancel')


class QualityCheckLine(models.Model):
    _inherit = 'sh.quality.check.line'

    x_cancelled = fields.Boolean('Cancelled', copy=False, readonly=True, tracking=True)
    x_cancel_reason = fields.Char('Cancel reason', copy=False, readonly=True)

    def write(self, vals):
        # live automation 'x Block edit of cancelled QC'
        if self.filtered('x_cancelled'):
            raise UserError('This QC is cancelled and cannot be changed. Request QC again on the roll.')
        return super().write(vals)

    def _x_rolls(self):
        return self.stock_move_line_id | self.qc_sml_lot_id

    def _x_transfer_done(self):
        return bool(self._x_rolls().filtered(lambda l: l.state in CLOSED)) or self.picking_id.state in CLOSED

    def _x_to_cancel(self):
        if not self.env.user.has_group(GROUP):
            raise UserError('Only the group "MST: Cancel QC" can cancel a QC.')
        checks = self.filtered(lambda c: not c.x_cancelled)
        if not checks:
            raise UserError('Nothing to cancel: the QC is already cancelled.')
        return checks

    def action_x_cancel_qc_open(self):
        """Cancel QC button: asks the reason in a pop-up."""
        checks = self._x_to_cancel()
        return {'type': 'ir.actions.act_window', 'name': 'Cancel QC', 'res_model': 'x_cancel_qc_dialog',
                'view_mode': 'form', 'views': [[False, 'form']], 'target': 'new',
                'context': {'default_x_check_ids': [(6, 0, checks.ids)]}}

    def _x_cancel_qc(self, reason):
        """Mark To Do checks Cancelled (record kept) and clear the QC request of the roll so it can be requested again.
        Refused when QC started, has a Quality Alert, or the transfer is done without a reason.
        Done transfer: only the QC Requested badge is cleared, the count is kept (blocks a new request)."""
        checks = self._x_to_cancel()
        reason = (reason or '').strip()
        errors = []
        for c in checks:
            if c.stage != 'draft' or c.pass_fail_type:
                errors.append('%s: QC already started (%s)' % (c.name, c.stage))
            elif c.sh_quality_alert_ids:
                errors.append('%s: has a Quality Alert, handle the alert first' % c.name)
            elif c._x_transfer_done() and not reason:
                errors.append('%s: the transfer is already done, enter the Cancel reason first' % c.name)
        if errors:
            raise UserError('Cannot cancel the QC:\n- ' + '\n- '.join(errors[:20]))
        # a user without email cannot be a chatter author: post as OdooBot, the name stays in the text
        author = {} if self.env.user.email else {'author_id': self.env.ref('base.partner_root').id}
        Check = self.env['sh.quality.check.line'].sudo()
        for c in checks:
            rolls = c._x_rolls()
            done = c._x_transfer_done()
            c.sudo().write({'x_cancelled': True, 'x_cancel_reason': reason or False})
            for l in rolls:
                if not Check.search_count([('x_cancelled', '=', False), '|', ('stock_move_line_id', '=', l.id),
                                           ('qc_sml_lot_id', '=', l.id)], limit=1):
                    vals = {'qc_request_status': False}
                    if l.state not in CLOSED:
                        vals['qc_request_count'] = 0
                    l.sudo().write(vals)
            info = Markup('<li>Reason: %s</li>') % reason if reason else Markup('')
            if done:
                info += Markup('<li>The transfer was already done: the QC Requested badge of the roll was cleared '
                               '(request count kept).</li>')
            roll = ', '.join(rolls.mapped(lambda l: l.lot_id.name or l.product_id.display_name)) or '-'
            who = self.env.user.name
            c.sudo().message_post(body=Markup('<p><b>QC cancelled by %s</b></p><ul><li>Roll: %s</li>%s</ul>') % (
                who, roll, info), **author)
            if c.picking_id:
                c.picking_id.sudo().message_post(body=Markup('<p><b>QC cancelled by %s</b></p><ul><li>%s (roll %s)</li>%s</ul>') % (
                    who, c.name, roll, info), **author)
        return checks
