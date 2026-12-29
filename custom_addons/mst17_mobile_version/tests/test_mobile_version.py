from odoo.exceptions import AccessError, UserError
from odoo.tests import new_test_user, tagged
from odoo.tests.common import TransactionCase


@tagged('post_install', '-at_install')
class TestMobileVersion(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env['x_mst_mobile_device'].create([
            {'x_name': 'MV-OLD', 'x_version': '1.2', 'x_version_code': 12}, {'x_name': 'MV-NEW', 'x_version': '1.5', 'x_version_code': 15}])
        cls.wms = new_test_user(cls.env, 'mv_wms', groups='stock.group_stock_user,mst17_stock_opname.group_opname_wms')
        cls.coordinator = new_test_user(
            cls.env, 'mv_coordinator', groups='stock.group_stock_user,mst17_stock_opname.group_opname_coordinator')
        cls.Line = cls.env['x_stock_opname_line'].with_user(cls.wms)
        cls.Bin = cls.env['x_stock_opname_lokasi'].with_user(cls.wms)

    def _config(self, code=15):
        return self.env['x_mst_mobile_config'].create({'x_name': 'MV', 'x_min_code': code, 'x_min_name': '1.5', 'x_apk_url': 'https://apk'})

    def test_01_no_minimum_no_check(self):
        self.env['x_mst_mobile_config'].search([]).unlink()
        self.Line.create({'x_name': 'MV', 'x_device': 'MV-OLD'})
        self._config(0)
        self.Line.create({'x_name': 'MV', 'x_device': 'MV-OLD'})

    def test_02_old_and_unknown_refused(self):
        self._config()
        with self.assertRaisesRegex(UserError, r'MV-OLD is outdated \(v1\.2\)\. Install MST Mobile v1\.5 or newer: https://apk'):
            self.Line.create([{'x_name': 'MV', 'x_device': 'MV-NEW'}, {'x_name': 'MV', 'x_device': 'MV-OLD'}])
        with self.assertRaisesRegex(UserError, r'MV-UNKNOWN is outdated \(old version\)'):
            self.Bin.create({'x_name': 'MV', 'x_device': 'MV-UNKNOWN'})

    def test_03_new_and_no_device_allowed(self):
        self._config()
        self.assertEqual(len(self.Line.create([{'x_name': 'MV', 'x_device': 'MV-NEW'}, {'x_name': 'MV'}])), 2)

    def test_04_write_only_when_device_changes(self):
        status = self.Bin.create({'x_name': 'MV', 'x_device': 'MV-OLD', 'x_state': 'selesai'})
        self._config()
        status.with_user(self.coordinator).write({'x_state': 'dibuka', 'x_device': 'MV-OLD'})
        self.assertEqual(status.x_state, 'dibuka')
        status.x_device = 'MV-NEW'
        with self.assertRaises(UserError):
            status.x_device = 'MV-OLD'

    def test_05_newest_config_counts(self):
        self._config(99)
        self._config(10)
        self.Line.create({'x_name': 'MV', 'x_device': 'MV-OLD'})

    def test_06_rights(self):
        config = self._config()
        with self.assertRaises(AccessError):
            config.with_user(self.wms).x_min_code = 1
        config.with_user(self.coordinator).x_min_code = 16
        device = self.env['x_mst_mobile_device'].with_user(self.wms).create({'x_name': 'MV-3', 'x_version_code': 16})
        device.x_version_code = 17
        with self.assertRaises(AccessError):
            device.unlink()
