from odoo import api, fields, models

from .label_tools import B_GRADE

GRADE = [('a', 'A'), ('as', 'A*'), ('b', 'B'), ('a2', 'AO / A2'), ('a1', 'A Grey C / A1'), ('bs', 'BS')]


class LabelLine(models.Model):
    _name = 'x_label_line'
    _description = 'Label & EPC'
    _rec_name = 'x_name'
    _order = 'id'

    x_batch_id = fields.Many2one('x_label_batch', 'Batch', ondelete='cascade', index=True)
    x_picking_id = fields.Many2one(related='x_batch_id.x_picking_id', store=True, index='btree_not_null')
    x_name = fields.Char('Lot/Serial Number', index=True)
    x_status = fields.Selection([('ok', 'Ready'), ('warn', 'Warning'), ('pilih', 'Choose'), ('error', 'Error'),
                                 ('skip', 'Not Printed')], 'Status')
    x_pesan = fields.Char('Check')
    x_product_id = fields.Many2one('product.product', 'Product')
    x_lot_id = fields.Many2one('stock.lot', 'Lot', index='btree_not_null')
    x_template = fields.Selection([('nondenim', 'Non-Denim'), ('denim', 'Denim'), ('bgrade', 'B Grade')], 'Template')
    x_is_bgrade = fields.Boolean('B Grade', compute='_compute_x_is_bgrade')
    x_grade_kode = fields.Selection(GRADE, 'Grade')
    x_cetak = fields.Selection([('belum', 'Not Printed'), ('sudah', 'Printed'), ('ulang', 'Print Again')], 'Label')
    # Sample cut
    x_qty_sisa = fields.Float('Qty Left')
    x_aksi = fields.Selection([('ganti', 'New name + print'), ('ulang', 'Print again only'),
                               ('konversi', 'New lot (Simplified MO)')], 'Action')
    x_nama_baru = fields.Char('New Lot Name')
    # EPC
    x_epc = fields.Char('RFID Encode', index=True)
    x_epc_file = fields.Char('EPC in File')
    x_pakai_epc_file = fields.Boolean('Use EPC of File')
    # BarTender columns
    x_odoo_pid = fields.Char('Odoo Product ID')
    x_po = fields.Char('PO Number')
    x_item = fields.Char('Item Number')
    x_item_a = fields.Char('Item Number A')
    x_item_a_id = fields.Many2one('product.product', 'Item A (B Grade)')
    x_item_name = fields.Char('Item Name')
    x_no_lot = fields.Char('Lot No.')
    x_no_pcs = fields.Char('Pcs No.')
    x_qty = fields.Float('Qty')
    x_qty2 = fields.Float('Qty (2)')
    x_k3l = fields.Char('K3L')
    x_grade = fields.Char('Grade (file)')
    x_set = fields.Char('Set')
    x_beam = fields.Char('Beam')
    x_potong = fields.Char('Cut')
    x_serial_qr = fields.Char('Serial Number')

    @api.depends('x_product_id.default_code')
    def _compute_x_is_bgrade(self):
        for line in self:
            line.x_is_bgrade = (line.x_product_id.default_code or '').startswith(B_GRADE)
