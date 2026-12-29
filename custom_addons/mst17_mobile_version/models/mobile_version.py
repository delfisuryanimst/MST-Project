from odoo import fields, models
from odoo.exceptions import UserError


class MobileConfig(models.Model):
    _name = 'x_mst_mobile_config'
    _description = 'MST Mobile Version'
    _order = 'id'
    _rec_name = 'x_name'

    x_name = fields.Char('Name')
    x_min_code = fields.Integer('Minimum Version Code')
    x_min_name = fields.Char('Minimum Version')
    x_apk_url = fields.Char('Download Link')
    x_note = fields.Text('Note')

    def _x_check_devices(self, names):
        """Raise when a device is unknown or older than the minimum version. The newest config counts; 0 or no config = no check.
        Old apps show this message to the user, so keep the text."""
        config = self.sudo().search([], order='id desc', limit=1)
        if not config.x_min_code:
            return
        for name in dict.fromkeys(filter(None, names)):
            device = self.env['x_mst_mobile_device'].sudo().search([('x_name', '=', name)], limit=1)
            if device.x_version_code < config.x_min_code:
                raise UserError(
                    'MST Mobile on device %s is outdated (%s). Install MST Mobile v%s or newer: %s  -  '
                    'Counts on this device are kept and sent after the update.' % (
                        name, 'v' + (device.x_version or '?') if device else 'old version',
                        config.x_min_name or config.x_min_code, config.x_apk_url or ''))


class MobileDevice(models.Model):
    _name = 'x_mst_mobile_device'
    _description = 'MST Mobile Device'
    _order = 'id'
    _rec_name = 'x_name'

    x_name = fields.Char('Device')
    x_version = fields.Char('App Version')
    x_version_code = fields.Integer('Version Code')
    x_user = fields.Char('Last User')
    x_last_seen = fields.Datetime('Last Seen')
