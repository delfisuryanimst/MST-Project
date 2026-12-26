from datetime import datetime, time, timedelta

from markupsafe import Markup

from odoo import api, fields, models
from odoo.exceptions import UserError

from .stock_picking import CLOSED, WIB, esc, fmt_date, fmt_qty, html_message, product_list


class DispatchWizard(models.TransientModel):
    _name = 'x_perintah_kirim_wiz'
    _description = 'Dispatch Order (dialog)'
    _rec_name = 'x_name'

    x_name = fields.Char('Name')
    x_picking_id = fields.Many2one('stock.picking', 'Delivery Order', ondelete='set null')
    x_mode = fields.Selection([('perintah', 'Perintah Kirim'), ('ubah', 'Ubah Tanggal Kirim')], 'Mode', default='perintah')
    x_kirim_ke = fields.Selection([('baru', 'New picking'), ('ada', 'Existing picking')], 'Dispatch to', default='baru')
    x_gabung_ke_id = fields.Many2one('stock.picking', 'Picking', ondelete='set null')
    x_gabung_jadwal = fields.Datetime('Scheduled Date of that picking', related='x_gabung_ke_id.scheduled_date')
    x_tanggal = fields.Date('Scheduled Date')
    x_alasan = fields.Selection([('customer', 'Customer asked to move the date'), ('stok', 'Stock not ready'),
                                 ('armada', 'Fleet / courier'), ('bayar', 'Payment'), ('lain', 'Other')], 'Reason')
    x_catatan = fields.Char('Note')
    x_group_id = fields.Many2one(related='x_picking_id.group_id', string='SO group')
    x_picking_type_id = fields.Many2one(related='x_picking_id.picking_type_id', string='Operation type')
    x_origin = fields.Char(related='x_picking_id.origin', string='Source Document')
    x_picking_state = fields.Selection(related='x_picking_id.state', string='Picking State')
    x_jml_wh_out_ada = fields.Integer('Open dispatched pickings of this SO', compute='_compute_x_jml_wh_out_ada')
    x_perlu_konfirmasi = fields.Boolean('Warehouse confirmation needed', compute='_compute_x_perlu_konfirmasi')
    x_extra_line_ids = fields.One2many('x_dispatch_extra_line_wiz', 'x_wiz_id', 'Additional Quantities')

    @api.depends('x_picking_id')
    def _compute_x_jml_wh_out_ada(self):
        for rec in self:
            rec.x_jml_wh_out_ada = self.env['stock.picking'].search_count(rec._x_same_order_domain()) if rec.x_picking_id else 0

    @api.depends('x_mode', 'x_kirim_ke', 'x_gabung_ke_id')
    def _compute_x_perlu_konfirmasi(self):
        # adding to a dispatched picking whose Detailed Operations are already filled
        for rec in self:
            t = rec.x_gabung_ke_id if rec.x_mode == 'perintah' and rec.x_kirim_ke == 'ada' else False
            rec.x_perlu_konfirmasi = bool(t) and any(l.quantity > 0 for l in t.move_line_ids)

    def _x_same_order_domain(self):
        p = self.x_picking_id
        domain = [('picking_type_id', '=', p.picking_type_id.id), ('x_status_kirim', '=', 'perintah'),
                  ('state', 'not in', CLOSED), ('id', '!=', p.id)]
        if p.group_id:
            return domain + [('group_id', '=', p.group_id.id)]
        if p.origin:
            return domain + [('group_id', '=', False), ('origin', '=', p.origin)]
        return [('id', '=', 0)]

    def action_x_process_confirm(self):
        self.ensure_one()
        return self.env['x_dispatch_confirm'].create({
            'x_wiz_id': self.id, 'x_picking_id': self.x_picking_id.id,
            'x_pesan': '<p><b>Warehouse already prepared this.</b> Continue? Confirmed with warehouse?</p>',
        })._x_open('Dispatch')

    def action_x_process(self):
        self.ensure_one()
        pk = self.x_picking_id
        if not pk:
            raise UserError('Dispatch only works on a confirmed WH/OUT, WH/RES or WH/RTN (Gudang MST).')
        pk._x_check_dispatchable()
        if pk.state == 'done' and self.x_kirim_ke != 'baru':
            raise UserError('A completed picking can only create a new picking.')
        now = datetime.utcnow() + WIB
        today = now.date()
        existing = self.x_kirim_ke == 'ada'
        target_pk = self.x_gabung_ke_id if existing else self.env['stock.picking']
        if existing:
            same_order = (target_pk.group_id == pk.group_id) if pk.group_id else (
                not target_pk.group_id and bool(pk.origin) and target_pk.origin == pk.origin)
            if (not target_pk or target_pk == pk or not same_order or target_pk.picking_type_id != pk.picking_type_id
                    or target_pk.x_status_kirim != 'perintah' or target_pk.state in CLOSED):
                raise UserError('Choose an open dispatched picking of the same source document.')
            when = target_pk.scheduled_date
            day = (when + WIB).date()
        else:
            if not self.x_tanggal:
                raise UserError('Fill in the Scheduled Date.')
            if self.x_tanggal < today:
                raise UserError('Scheduled Date cannot be before today.')
            day = self.x_tanggal
            # keep the WIB time of the current Scheduled Date, change only the day
            when = datetime.combine(day, ((pk.scheduled_date or datetime.utcnow()) + WIB).time()) - WIB
        late = not existing and (day == today or (day == today + timedelta(days=1) and now.hour >= 15))
        user = esc(self.env.user.name)
        warning = Markup('<p><b>Warning:</b> given after the D-1 15:00 cut-off (%s WIB), please coordinate with the warehouse.</p>'
                   % now.strftime('%d/%m %H:%M')) if late else ''
        note = ('Note', esc(self.x_catatan)) if self.x_catatan else None
        over, twin = [], self.env['stock.picking']
        copy_vals = {'move_ids': [], 'move_line_ids': [], 'x_perintah_kirim_dari_id': pk.id,
                     'origin': pk.origin, 'group_id': pk.group_id.id, 'priority': '0'}

        if pk.state == 'done':
            if self.x_extra_line_ids.filtered(lambda l: l.x_qty_extra < -0.0001):
                raise UserError('Additional quantities cannot be negative.')
            extra = self.x_extra_line_ids.filtered(lambda l: l.x_qty_extra > 0.0001)
            if not extra:
                raise UserError('Enter an additional quantity for at least one product.')
            if extra.filtered(lambda l: l.x_source_move_id.picking_id != pk or l.x_source_move_id.state != 'done'):
                raise UserError('Additional quantities must refer to a completed move on this picking.')
            target = pk.copy(copy_vals)
            sent = self.env['stock.move']
            for line in extra:
                sent |= line.x_source_move_id.copy({
                    'picking_id': target.id, 'product_uom_qty': line.x_qty_extra, 'move_line_ids': [(5, 0, 0)],
                    'move_orig_ids': [(5, 0, 0)], 'move_dest_ids': [(5, 0, 0)]})
            sent._x_fix_secondary()
            sent._action_confirm(merge=False)
            target.write({'scheduled_date': when, 'x_status_kirim': 'perintah', 'printed': True,
                          'x_tgl_kirim_pertama': target.x_tgl_kirim_pertama or day})
            items = product_list(sent)
            target.message_post(body=html_message('Additional dispatch by %s' % user, [
                ('Scheduled Date', fmt_date(day)), ('Created from completed picking', pk.name), note,
                ('Additional products (%s)' % len(sent), items)]) + warning)
            pk.message_post(body=html_message('Additional dispatch by %s' % user, [
                ('New picking', target.name), ('Scheduled Date', fmt_date(day)),
                ('Additional products (%s)' % len(sent), items)]))
            msg = 'Created additional picking %s from completed %s.' % (target.name, pk.name)
        else:
            moves = pk.move_ids.filtered(lambda m: m.state not in CLOSED)
            if moves.filtered(lambda m: m.x_qty_kirim < 0):
                raise UserError('Dispatch cannot be negative.')
            filled = moves.filtered(lambda m: m.x_qty_kirim > 0)
            full = filled.filtered(lambda m: m.x_qty_kirim >= m.product_uom_qty - 0.0001)
            part = filled - full
            # more than Demand is allowed: Demand follows Dispatch
            for m in full.filtered(lambda m: m.x_qty_kirim - m.product_uom_qty > 0.0001):
                pct = round((m.x_qty_kirim - m.product_uom_qty) * 100.0 / m.product_uom_qty, 1) if m.product_uom_qty else 0
                over.append((m.product_id.display_name, fmt_qty(m.product_uom_qty), fmt_qty(m.x_qty_kirim), m.product_uom.name, pct))
                m.product_uom_qty = m.x_qty_kirim
            split = bool(part) or (bool(filled) and filled != moves)
            if pk.group_id and not existing:
                start = datetime.combine(day, time(0, 0)) - WIB
                twin = self.env['stock.picking'].search([
                    ('group_id', '=', pk.group_id.id), ('picking_type_id', '=', pk.picking_type_id.id),
                    ('x_status_kirim', '=', 'perintah'), ('scheduled_date', '>=', start),
                    ('scheduled_date', '<', start + timedelta(days=1)), ('state', 'not in', CLOSED), ('id', '!=', pk.id)], limit=1)
            sent, target, new = moves, pk, self.env['stock.move']
            if split:
                if filled.move_line_ids:
                    filled._do_unreserve()
                vals = []
                for m in part:
                    vals += m._split(m.x_qty_kirim)
                target = target_pk or pk.copy(copy_vals)
                new = self.env['stock.move'].create(vals) if vals else new
                sent = new | full
                sent.picking_id = target
                if new:
                    new._action_confirm(merge=False)
            elif target_pk:
                if moves.move_line_ids:
                    moves._do_unreserve()
                target = target_pk
                moves.picking_id = target
            (moves | new)._x_fix_secondary()
            sent.x_qty_kirim = 0
            items = product_list(sent)
            if target_pk:
                # same product + same SO line in one row
                target.move_ids.filtered(lambda m: m.state not in CLOSED)._merge_moves(merge_into=False)
            pk.move_ids.x_qty_kirim = 0
            # printed: new SO lines skip this picking and go to one that is not dispatched yet
            target.write({'scheduled_date': when, 'x_status_kirim': 'perintah', 'printed': True,
                          'x_tgl_kirim_pertama': target.x_tgl_kirim_pertama or day})
            target.message_post(body=html_message('Dispatched by %s' % user, [
                ('Scheduled Date', fmt_date(day)), note,
                ('Added', 'added to this picking by PPIC (from %s)' % pk.name) if target_pk
                else ('Split from', '%s (the rest stays there)' % pk.name) if split else ('Split', 'no, all quantities dispatched'),
                ('Products (%s)' % len(sent), items),
                ('More than Demand', '<ul>%s</ul>' % ''.join('<li>%s — Demand %s → dispatch %s %s (+%s%%)</li>' % (
                    esc(n), d, k, esc(u), p) for n, d, k, u, p in over)) if over else None,
            ]) + warning)
            rest = pk.move_ids.filtered(lambda m: m.state not in CLOSED)
            if target != pk:
                pk.message_post(body=html_message('Dispatched by %s' % user, [
                    ('Dispatched via', '%s (Scheduled Date %s)' % (target.name, fmt_date(day))),
                    ('Remaining on this picking, not dispatched (%s)' % len(rest), product_list(rest)) if rest
                    else ('Status', 'all lines moved, this picking is cancelled'),
                ]))
                if not rest:
                    pk.action_cancel()
            if target_pk:
                msg = 'Dispatch added to %s (Scheduled Date %s)%s.' % (
                    target.name, fmt_date(day), '' if rest else ', %s is empty and cancelled' % pk.name)
            else:
                msg = 'Dispatched %s on %s%s.' % (target.name, fmt_date(day),
                                                  ' (split from %s, the rest stays on %s)' % (pk.name, pk.name) if split else '')
        if twin:
            msg += ' NOTE: %s of the same SO already has Scheduled Date %s. Choose "Existing picking" next time to combine them.' % (
                twin.name, fmt_date(day))
        if over:
            msg += ' INFO: dispatching more than Demand - %s.' % '; '.join('%s: Demand %s → dispatch %s %s (+%s%%)' % r for r in over)
        if late:
            msg += ' WARNING: after the D-1 15:00 cut-off, please coordinate with the warehouse.'
        warn = bool(late or over or twin)
        return {'type': 'ir.actions.client', 'tag': 'display_notification',
                'params': {'title': 'Dispatch', 'message': msg, 'type': 'warning' if warn else 'success', 'sticky': warn,
                           'next': {'type': 'ir.actions.act_window', 'res_model': 'stock.picking', 'res_id': target.id,
                                    'view_mode': 'form', 'views': [(False, 'form')], 'target': 'current'}}}


class DispatchExtraLine(models.TransientModel):
    _name = 'x_dispatch_extra_line_wiz'
    _description = 'Dispatch additional quantity line'
    _rec_name = 'x_name'

    x_name = fields.Char('Name')
    x_wiz_id = fields.Many2one('x_perintah_kirim_wiz', 'Dispatch Wizard', required=True, ondelete='cascade')
    x_source_move_id = fields.Many2one('stock.move', 'Source Move', required=True, ondelete='restrict')
    x_product_id = fields.Many2one(related='x_source_move_id.product_id', string='Product')
    x_product_uom_id = fields.Many2one(related='x_source_move_id.product_uom', string='Unit of Measure')
    x_demand_qty = fields.Float(related='x_source_move_id.product_uom_qty', string='Original Demand')
    x_qty_extra = fields.Float('Additional Qty')


class DispatchConfirm(models.TransientModel):
    _name = 'x_dispatch_confirm'
    _description = 'Dispatch confirmation (dialog)'
    _rec_name = 'x_name'

    x_name = fields.Char('Name')
    x_picking_id = fields.Many2one('stock.picking', 'Picking', ondelete='set null')
    x_move_ids = fields.Many2many('stock.move', string='Lines')
    x_semua = fields.Boolean('All lines')
    x_wiz_id = fields.Many2one('x_perintah_kirim_wiz', 'Dispatch dialog', ondelete='cascade')
    x_pesan = fields.Html('Message', sanitize=False)

    def _x_open(self, name):
        return {'type': 'ir.actions.act_window', 'name': name, 'res_model': self._name, 'res_id': self.id,
                'view_mode': 'form', 'views': [(False, 'form')], 'target': 'new'}

    def action_x_confirm(self):
        """Run after PPIC confirmed in the dialog (warehouse already prepared)."""
        self.ensure_one()
        if self.x_wiz_id:
            return self.x_wiz_id.action_x_process()
        if self.x_semua:
            return self.x_picking_id.action_x_revert_all()
        self.x_move_ids.action_x_revert()
        return {'type': 'ir.actions.client', 'tag': 'soft_reload'}
