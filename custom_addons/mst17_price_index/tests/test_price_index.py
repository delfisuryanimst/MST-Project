from datetime import date, datetime

from odoo.exceptions import AccessError, UserError
from odoo.tests import new_test_user, tagged
from odoo.tests.common import TransactionCase

from ..models import price_index_core as core


@tagged('post_install', '-at_install')
class TestPriceIndex(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.idr = cls.env.ref('base.IDR')
        cls.idr.active = True
        cls.vendor = cls.env['res.partner'].create({'name': 'PI Vendor'})
        cls.uom = cls.env['uom.uom'].create({'name': 'y', 'category_id': cls.env.ref('uom.product_uom_categ_unit').id, 'uom_type': 'smaller', 'ratio': 1})
        cls.fabric = cls._product('P/D PI Fabric;100;58"')
        cls.greige = cls._product('Grg PI Raw;100;58"')
        cls.user = new_test_user(cls.env, 'pi_user', groups='base.group_user,mst17_price_index.group_price_index')
        cls.admin = new_test_user(cls.env, 'pi_admin', groups='base.group_user,mst17_price_index.group_price_index_admin')
        cls._base('gp_item', 'FG', 'p/dpifabric', 100, proses='P/D')
        cls._base('gp_item', 'Greige', 'piraw', 50)

    @classmethod
    def _product(cls, name):
        return cls.env['product.product'].create({'name': name, 'type': 'product', 'uom_id': cls.uom.id, 'uom_po_id': cls.uom.id})

    @classmethod
    def _base(cls, tipe, kat, key, price, vendor='pi vendor', uom='y', proses=False, **kw):
        return cls.env['x_pi_base'].create({'x_tipe': tipe, 'x_kategori': kat, 'x_kunci': key, 'x_vendor': vendor, 'x_uom': uom,
                                            'x_harga': price, 'x_proses': proses, 'x_n': 1, **kw})

    def _receive(self, lines, when):
        po = self.env['purchase.order'].create({
            'partner_id': self.vendor.id, 'currency_id': self.idr.id,
            'order_line': [(0, 0, {'product_id': p.id, 'product_qty': 10, 'price_unit': price, 'product_uom': self.uom.id}) for p, price in lines]})
        po.button_confirm()
        picking = po.picking_ids
        picking.move_ids.quantity = 10
        picking.move_ids.picked = True
        picking._action_done()
        picking.date_done = when
        return po

    def _report(self, user=None):
        return self.env['x_pi_report'].with_user(user or self.user).create({'x_date_from': '2020-10-01', 'x_date_to': '2020-10-31'})

    def _find(self, base=(), conv=(), **line):
        row = dict.fromkeys(('x_jasa', 'x_proses', 'x_sumber', 'x_konv'), False)
        base = [{**row, 'x_n': 1, 'x_urutan': i, **b} for i, b in enumerate(base)]
        line = {'vendor': 'V', 'proc': '', 'jasa': None, 'uom': 'y', 'prod': line['kunci'], **line}
        return core.BasePrices(base, [{'x_kunci': k, 'x_faktor': f} for k, f in conv]).find(line)

    def test_01_calculate(self):
        self._receive([(self.fabric, 120), (self.greige, 45)], datetime(2020, 10, 15, 3))
        report = self._report()
        report.action_x_calculate()
        self.assertEqual((report.x_state, report.x_n_line, report.x_n_hit), ('done', 2, 2))
        self.assertAlmostEqual(report.x_pi_fg, 1.2)
        self.assertAlmostEqual(report.x_pi_greige, 0.9)
        self.assertAlmostEqual(report.x_pi_avg, 1.05)
        self.assertEqual(report.x_month_ids.x_bulan, '2020-10')
        self.assertEqual(report.x_dihitung_by, self.user)
        report.action_x_calculate()
        self.assertEqual(len(report.x_line_ids), 2, 'recalculating replaces the lines')
        self.assertEqual(report.action_x_lines()['domain'], [('x_report_id', '=', report.id)])

    def test_02_month_is_last_receipt_in_wib(self):
        inside = self._receive([(self.fabric, 120)], datetime(2020, 9, 30, 17, 30))
        self._receive([(self.fabric, 120)], datetime(2020, 10, 31, 17, 30))
        report = self._report()
        report.action_x_calculate()
        self.assertEqual(report.x_line_ids.x_purchase_id, inside)
        self.assertEqual(report.x_line_ids.x_tgl, date(2020, 10, 1))

    def test_03_not_counted(self):
        new = self._product('P/D PI Unknown;100;58"')
        other = self._product('PI Spare Part')
        po = self._receive([(self.fabric, 120), (self.greige, 45), (new, 10), (other, 10), (self.greige, 0)], datetime(2020, 10, 15, 3))
        self.env['x_pi_exclude'].create({'x_ref': po.name, 'x_harga': 45, 'x_alasan': 'typo'})
        report = self._report()
        report.action_x_calculate()
        self.assertEqual((report.x_n_line, report.x_n_hit, report.x_n_new), (3, 1, 1))
        self.assertIn('Excluded: typo', report.x_line_ids.mapped('x_alasan'))
        self.assertIn('price/qty 0: 1', report.x_skip)
        self.assertIn('not a category', report.x_skip)

    def test_04_access(self):
        report = self._report()
        with self.assertRaises(AccessError):
            self.env['x_pi_base'].with_user(self.user).create({'x_tipe': 'used', 'x_kunci': 'a', 'x_harga': 1})
        self.env['x_pi_base'].with_user(self.admin).create({'x_tipe': 'used', 'x_kunci': 'a', 'x_harga': 1})
        other = new_test_user(self.env, 'pi_other', groups='base.group_user,purchase.group_purchase_manager')
        with self.assertRaises(AccessError):
            report.with_user(other).action_x_calculate()
        report.x_date_to = '2020-09-01'
        with self.assertRaises(UserError):
            report.action_x_calculate()

    def test_05_base_price_order(self):
        used = {'x_tipe': 'used', 'x_kategori': 'FG', 'x_kunci': 'Art', 'x_vendor': 'V', 'x_uom': 'y', 'x_proses': 'P/D', 'x_harga': 10, 'x_sumber': 'Jan'}
        pareto = {'x_tipe': 'pareto', 'x_kategori': 'FG', 'x_kunci': 'ART', 'x_vendor': 'v', 'x_uom': '', 'x_harga': 20}
        gp = {'x_tipe': 'gp_item', 'x_kategori': 'FG', 'x_kunci': 'art', 'x_vendor': 'v', 'x_uom': 'm', 'x_proses': 'P/D', 'x_harga': 30}
        line = {'kat': 'FG', 'kunci': 'Art', 'proc': 'P/D'}
        self.assertEqual(self._find([used, pareto, gp], **line)[:2], (10, 'Jan'))
        self.assertEqual(self._find([used, pareto, gp], **{**line, 'proc': 'PRN'})[:2], (20, 'Pareto Accounting'), 'FG must have the same process')
        self.assertAlmostEqual(self._find([gp], **line)[0], 30 * 0.9144, msg='meter price converted to yard')
        self.assertIsNone(self._find([gp], **{**line, 'uom': 'kg'})[0])

    def test_06_makloon_kg(self):
        gp = {'x_tipe': 'gp_makloon', 'x_kategori': 'Makloon', 'x_kunci': 'artp/d', 'x_vendor': 'v', 'x_uom': 'm', 'x_harga': 30}
        line = {'kat': 'Makloon', 'kunci': 'Art P/D', 'proc': 'P/D', 'uom': 'kg', 'prod': 'P/D Art;200 (x);50"'}
        price, _source, factor, source = self._find([gp], **line)
        self.assertEqual(price, 30)
        self.assertAlmostEqual(factor, 200 * 50 * 0.0254 / 1000)
        self.assertTrue(source.startswith('SKU Odoo'))
        self.assertEqual(self._find([gp], conv=[('Art P/D', 0.3)], **line)[2:], (0.3, 'tabel Accounting'))
        self.assertIsNone(self._find([gp], **{**line, 'prod': 'P/D Art'})[0], 'no factor, no base price')

    def test_07_makloon_fee_and_denim_b(self):
        product = lambda i, name: {'id': i, 'name': name, 'categ_id': [1, 'All / FG'], 'product_tag_ids': []}
        fee = {'product_id': [1, 'Jasa Makloon Dyeing'], 'fg_product_id': [1, 'x'], 'subcon_id': [5, 'SUB1'], 'vendor_id': [2, 'V'],
               'price_unit': 33, 'quantity': 1, 'uom_id': [1, 'm']}
        when = datetime(2020, 10, 15)
        base = {'x_vendor': 'v', 'x_uom': 'm', 'x_harga': 30, 'x_n': 1, 'x_urutan': 1, 'x_jasa': False, 'x_proses': False, 'x_sumber': False, 'x_konv': False}
        rows, skip = core.compute({
            'products': {1: product(1, 'P/D Art;200;50"'), 2: product(2, 'Denim Foo;10;60";Blue B')}, 'tags': {}, 'conv': [], 'exclude': [],
            'base': [{**base, 'x_tipe': 'gp_makloon', 'x_kategori': 'Makloon', 'x_kunci': 'artp/d'},
                     {**base, 'x_tipe': 'pareto', 'x_kategori': 'Denim', 'x_kunci': 'Denim Foo'}],
            'fees': [fee, {**fee, 'product_id': [2, 'Jasa Sueding']}], 'subcon_last': {5: when}, 'last': {9: when},
            'orders': {9: {'id': 9, 'name': 'P9', 'partner_ref': False, 'origin': 'SO1'}},
            'lines': [{'product_id': [2, 'x'], 'price_unit': 30, 'product_qty': 1, 'currency_id': [1, 'IDR'], 'order_id': [9, 'P9'],
                       'partner_id': [2, 'V'], 'product_uom': [1, 'm']}]})
        denim, makloon = rows
        self.assertEqual((denim['po'], denim['hit'], denim['grade']), ('P9 (SO1)', False, 'B'))
        self.assertAlmostEqual(makloon['pi'], 1.1)
        self.assertEqual(skip, {'additional service: Jasa Sueding': 1})
