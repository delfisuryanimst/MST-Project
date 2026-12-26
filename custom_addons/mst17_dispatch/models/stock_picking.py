from datetime import timedelta

from markupsafe import Markup

from odoo import api, fields, models
from odoo.exceptions import UserError

WIB = timedelta(hours=7)
CLOSED = ('done', 'cancel')
DISPATCH_CODES = ('OUT', 'RES', 'RTN')


def esc(text):
    return (text or '').replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def fmt_date(d):
    return d.strftime('%d/%m/%Y') if d else '-'


def fmt_qty(q):
    return '{:,.2f}'.format(q).rstrip('0').rstrip('.').replace(',', '#').replace('.', ',').replace('#', '.')


def product_list(moves):
    rows = ''.join('<li>%s — %s %s</li>' % (esc(m.product_id.display_name), fmt_qty(m.product_uom_qty), esc(m.product_uom.name))
                   for m in moves[:20])
    more = '<li>… and %s more products (see the Operations tab)</li>' % (len(moves) - 20) if len(moves) > 20 else ''
    return '<ul>%s%s</ul>' % (rows, more)


def html_message(title, rows):
    return Markup('<p><b>%s</b></p><ul>%s</ul>' % (title, ''.join('<li>%s: %s</li>' % r for r in rows if r)))


class StockPicking(models.Model):
    _inherit = 'stock.picking'

    x_status_kirim = fields.Selection(
        [('belum', 'Not dispatched'), ('perintah', 'Dispatched'), ('cancel', 'Cancelled')],
        string='Dispatch Status', copy=False, tracking=True)
    x_tgl_kirim_pertama = fields.Date('First Scheduled Date', copy=False)
    x_perintah_kirim_dari_id = fields.Many2one(
        'stock.picking', 'Dispatched From', copy=False, ondelete='set null',
        help='Source picking that was split by Dispatch. Used by Revert All and the ↺ line button to return lines.')
    x_kode_tipe = fields.Char('Operation Type Code', related='picking_type_id.sequence_code')
    x_pakai_dispatch = fields.Boolean('Uses Dispatch', compute='_compute_x_pakai_dispatch')
    x_sudah_disiapkan = fields.Boolean('Prepared by Warehouse', compute='_compute_x_sudah_disiapkan')
    x_sudah_reschedule = fields.Boolean('Rescheduled', compute='_compute_x_sudah_reschedule')

    @api.depends('picking_type_id')
    def _compute_x_pakai_dispatch(self):
        for rec in self:
            t = rec.picking_type_id
            rec.x_pakai_dispatch = t.sequence_code in DISPATCH_CODES and t.warehouse_id.code == 'WH'

    @api.depends('move_line_ids.quantity')
    def _compute_x_sudah_disiapkan(self):
        for rec in self:
            rec.x_sudah_disiapkan = any(l.quantity > 0 for l in rec.move_line_ids)

    @api.depends('scheduled_date', 'x_tgl_kirim_pertama')
    def _compute_x_sudah_reschedule(self):
        for rec in self:
            rec.x_sudah_reschedule = bool(rec.x_tgl_kirim_pertama and rec.scheduled_date
                                          and (rec.scheduled_date + WIB).date() != rec.x_tgl_kirim_pertama)

    @api.model_create_multi
    def create(self, vals_list):
        pickings = super().create(vals_list)
        pickings.filtered(lambda p: p.backorder_id.x_status_kirim == 'perintah' and not p.x_status_kirim
                          and p.picking_type_id.sequence_code in DISPATCH_CODES)._x_follow_parent()
        return pickings

    def _x_follow_parent(self):
        """Backorder of a dispatched picking stays Dispatched."""
        for rec in self:
            parent = rec.backorder_id
            rec.write({'x_status_kirim': 'perintah', 'printed': True, 'x_tgl_kirim_pertama': parent.x_tgl_kirim_pertama})
            rec.message_post(body=html_message('Backorder of %s' % parent.name, [
                ('Dispatch Status', 'Dispatched (follows %s)' % parent.name),
                ('Scheduled Date', fmt_date(rec.scheduled_date and (rec.scheduled_date + WIB).date())),
            ]))

    def _x_check_dispatchable(self):
        self.ensure_one()
        if self.state in ('draft', 'cancel') or self.picking_type_code != 'outgoing' or not self.x_pakai_dispatch:
            raise UserError('Dispatch only works on a confirmed WH/OUT, WH/RES or WH/RTN (Gudang MST).')

    def action_x_dispatch_open(self):
        self._x_check_dispatchable()
        action = {'type': 'ir.actions.act_window', 'name': 'Dispatch Order', 'res_model': 'x_perintah_kirim_wiz',
                  'view_mode': 'form', 'views': [(False, 'form')], 'target': 'new'}
        if self.state != 'done':
            action['context'] = {'default_x_picking_id': self.id, 'default_x_mode': 'perintah'}
            return action
        done = self.move_ids.filtered(lambda m: m.state == 'done')
        if not done:
            raise UserError('No completed product lines were found on this picking.')
        action['res_id'] = self.env['x_perintah_kirim_wiz'].create({
            'x_picking_id': self.id, 'x_mode': 'perintah', 'x_kirim_ke': 'baru',
            'x_extra_line_ids': [(0, 0, {'x_source_move_id': m.id}) for m in done],
        }).id
        return action

    def action_x_revert_all(self):
        self.ensure_one()
        moves = self.move_ids.filtered(lambda m: m.state not in CLOSED)
        if not moves:
            raise UserError('%s has no open lines to revert.' % self.name)
        return moves.with_context(x_semua=True).action_x_revert()

    def action_x_revert_all_confirm(self):
        self.ensure_one()
        return self.env['x_dispatch_confirm'].create({
            'x_picking_id': self.id, 'x_semua': True,
            'x_pesan': '<p><b>Warehouse already prepared this.</b> Revert all lines? Confirmed with warehouse?</p>',
        })._x_open('Revert')
