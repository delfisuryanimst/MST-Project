from odoo import models
from odoo.exceptions import UserError


class PurchaseOrder(models.Model):
    _inherit = 'purchase.order'

    def action_x_fill_secondary_unit(self):
        """Empty secondary unit on a PO line happens when the product got its secondary unit after the line was made.
        Fill it from Quantity when both UoMs are in the same category; lines of cancelled POs are left alone."""
        Line = self.env['purchase.order.line']
        if 'sh_sec_uom' not in Line._fields:
            raise UserError('The secondary unit module is not installed.')
        done, skipped, rows = 0, [], []
        for l in self.filtered(lambda o: o.state != 'cancel').order_line:
            sec = l.product_id.sh_secondary_uom
            if l.display_type or l.sh_sec_uom or not l.product_id.sh_is_secondary_unit or not sec:
                continue
            if not l.product_uom or l.product_uom.category_id != sec.category_id:
                skipped.append('%s/%s' % (l.order_id.name, l.product_id.default_code or l.product_id.name))
                continue
            rows.append((sec.id, round(l.product_uom._compute_quantity(l.product_qty, sec, round=False), 2), l.id))
        if rows:
            # SQL on purpose: an ORM write of sh_sec_qty makes the module recompute Quantity from it
            Line.flush_model(['sh_sec_uom', 'sh_sec_qty'])
            for sec_id, qty, line_id in rows:
                self.env.cr.execute('UPDATE purchase_order_line SET sh_sec_uom = %s, sh_sec_qty = %s '
                                    'WHERE id = %s AND sh_sec_uom IS NULL', (sec_id, qty, line_id))
                done += self.env.cr.rowcount
            Line.invalidate_model(['sh_sec_uom', 'sh_sec_qty'])
        msg = '%s line(s) filled, %s skipped (UoM category differs)%s' % (
            done, len(skipped), (': ' + ', '.join(skipped[:20])) if skipped else '')
        return {'type': 'ir.actions.client', 'tag': 'display_notification', 'params': {
            'title': 'Fill Secondary Unit', 'message': msg, 'type': 'warning' if skipped else 'success',
            'sticky': bool(skipped), 'next': {'type': 'ir.actions.client', 'tag': 'soft_reload'}}}
