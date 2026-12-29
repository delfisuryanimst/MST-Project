from odoo import api, fields, models

VENDOR_REF = 'V00177'  # Hakatex, on the contact


class HakatexPo(models.Model):
    """Short list of Hakatex POs, so warehouse users can pick one without access to purchase orders."""
    _name = 'x_hakatex_po'
    _description = 'Hakatex Purchase Order'
    _order = 'x_po_date desc, x_name desc'
    _rec_name = 'x_name'

    x_name = fields.Char('PO Number')
    x_po_id = fields.Many2one('purchase.order', 'Purchase Order', ondelete='set null')
    x_po_date = fields.Date('PO Date')
    x_product_ids = fields.Many2many('product.product', string='Products')

    @api.model
    def _x_orders(self):
        vendors = self.env['res.partner'].sudo().with_context(active_test=False).search([('ref', '=', VENDOR_REF)])
        return self.env['purchase.order'].sudo().search(
            [('partner_id', 'in', vendors.ids), ('state', 'in', ['purchase', 'done'])], order='date_order, id')

    @api.model
    def _x_sync(self):
        known = {r.x_name: r for r in self.sudo().search([])}
        for po in self._x_orders():
            products = po.order_line.filtered(lambda l: not l.display_type).product_id
            vals = {'x_name': po.name, 'x_po_id': po.id, 'x_po_date': po.date_order and po.date_order.date(),
                    'x_product_ids': [(6, 0, products.ids)]}
            record = known.get(po.name)
            if not record:
                self.sudo().create(vals)
            elif record.x_po_id != po or record.x_product_ids != products:
                record.write(vals)

    @api.model
    def _x_open(self, action):
        self.check_access_rights('write')
        self._x_sync()
        return self.env['ir.actions.act_window']._for_xml_id('mst17_hakatex_shrinkage.' + action)

    @api.model
    def action_x_open_bgrade(self):
        return self._x_open('action_greige_bgrade')

    @api.model
    def action_x_open_manual(self):
        return self._x_open('action_greige_manual')
