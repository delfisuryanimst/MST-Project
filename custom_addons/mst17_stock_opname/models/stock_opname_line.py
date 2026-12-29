from odoo import fields, models


class StockOpnameLokasi(models.Model):
    _name = 'x_stock_opname_lokasi'
    _description = 'Stock Opname - Location Status'
    _order = 'id'
    _rec_name = 'x_name'

    x_name = fields.Char('Sessions', required=True, index=True)
    x_location_id = fields.Many2one('stock.location', 'Location', index=True)
    x_area = fields.Char('Area')
    x_state = fields.Selection([('berjalan', 'In Progress'), ('selesai', 'Done'), ('dibuka', 'Reopened')], 'Status')
    x_device = fields.Char('Device')
    x_jumlah = fields.Integer('Number of Rolls')
    x_alasan = fields.Char('Recount Reason')
    x_mode = fields.Selection([('rak', 'Per Rack'), ('area', 'Per Area')], 'Mode')


class StockOpnameLine(models.Model):
    _name = 'x_stock_opname_line'
    _description = 'Stock Opname - Result'
    _order = 'id'
    _rec_name = 'x_name'

    x_name = fields.Char('Sessions', required=True, index=True)
    x_uuid = fields.Char('UUID', index=True)
    x_location_id = fields.Many2one('stock.location', 'Count Location', index=True)
    x_lot_id = fields.Many2one('stock.lot', 'Lot/Serial Number', index=True)
    x_lot_name = fields.Char('Lot Name (read)')
    x_product_id = fields.Many2one('product.product', 'Product')
    x_epc = fields.Char('EPC')
    x_qty_label = fields.Float('Qty Label')
    x_qty_count = fields.Float('Counted Qty')
    x_potongan = fields.Boolean('Cut Roll')
    x_catatan = fields.Char('Notes')
    x_cara = fields.Selection([('rfid', 'RFID'), ('qr', 'QR'), ('manual', 'Manual')], 'Read Method')
    x_device = fields.Char('Device')
    x_waktu = fields.Datetime('Count Time')
    x_aktif = fields.Boolean('Used in Summary')
    x_location_odoo_id = fields.Many2one('stock.location', 'Odoo Location')
    x_qty_odoo = fields.Float('Qty Odoo')
    x_status = fields.Selection([
        ('cocok', 'Matched'), ('selisih', 'Qty Difference'), ('label', 'Label Qty ≠ Odoo'),
        ('salah_lokasi', 'Wrong Location'), ('tidak_ditemukan', 'Not Found'), ('tidak_ada_stok', 'No Stock in Odoo'),
        ('ganda', 'Counted Twice'), ('terbaca', 'Read (area)'), ('tidak_terbaca', 'Not Read (area)'),
        ('area_lain', 'Read, Stock in Another Area'), ('duplikat', 'Re-read (ignored)')], 'Status')
    x_mode = fields.Selection([('rak', 'Per Rack'), ('area', 'Per Area')], 'Mode')
    x_cek_qty = fields.Selection([
        ('sesuai', 'Matched'), ('beda_satuan', 'Matched (different UoM yd/m)'), ('beda', 'Qty Differs')], 'Label Qty Check')
    x_kategori_tag = fields.Selection([
        ('titipan', 'Customer Consignment (already delivered)'), ('terkirim', 'Already Delivered to Customer'), ('stok_lain', 'Stock in Another Location'),
        ('stok_0', 'Lot Exists, Zero Stock'), ('retur', 'Returned to Vendor'), ('virtual', 'Moved Out to Virtual Location'),
        ('tidak_ada', 'Lot Not in Odoo')], 'Tag Category')
    x_ket_tag = fields.Char('Tag Remarks')
    x_lot_label = fields.Char('Lot on Label')


class StockOpnameProduk(models.Model):
    _name = 'x_stock_opname_produk'
    _description = 'Stock Opname - Summary per Product'
    _order = 'id'
    _rec_name = 'x_name'

    x_name = fields.Char('Sessions', required=True, index=True)
    x_product_id = fields.Many2one('product.product', 'Product', index=True)
    x_kode = fields.Char('Internal Reference')
    x_uom = fields.Char('UoM')
    x_roll_odoo = fields.Integer('Odoo Rolls (count area)')
    x_qty_odoo = fields.Float('Odoo Qty (count area)')
    x_roll_ada = fields.Integer('Counted Rolls')
    x_qty_ada = fields.Float('Counted Qty')
    x_qty_selisih = fields.Float('Qty Difference')
    x_qty_lain = fields.Float('Other Warehouse Qty (Odoo)')
    x_lain = fields.Char('Other Warehouse Details')
