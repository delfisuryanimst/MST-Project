from odoo import api, models


class StockOpnameLokasi(models.Model):
    _inherit = 'x_stock_opname_lokasi'

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        self.env['x_mst_mobile_config']._x_check_devices(records.mapped('x_device'))
        return records

    def write(self, vals):
        """Only when the device changes, so a coordinator can still reopen a bin counted with an old app."""
        changed = self.filtered(lambda r: r.x_device != vals['x_device']) if 'x_device' in vals else self.browse()
        result = super().write(vals)
        self.env['x_mst_mobile_config']._x_check_devices(changed.mapped('x_device'))
        return result


class StockOpnameLine(models.Model):
    _inherit = 'x_stock_opname_line'

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        self.env['x_mst_mobile_config']._x_check_devices(records.mapped('x_device'))
        return records
