import io
import json
from datetime import timedelta

from openpyxl import load_workbook
from lxml.html import fromstring

from odoo import fields, http
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import new_test_user, tagged
from odoo.tests.common import HttpCase, TransactionCase


@tagged('post_install', '-at_install')
class TestQcKpi(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        g = 'base.group_user,mst17_qc_kpi.group_qc_'
        cls.inspector = new_test_user(cls.env, 'kpi_inspect', groups=g + 'inspect')
        cls.roller = new_test_user(cls.env, 'kpi_rolling', groups=g + 'rolling')
        cls.manager = new_test_user(cls.env, 'kpi_manager', groups=g + 'manager')
        cls.product = cls.env['product.product'].create({'name': 'KPI Fabric', 'type': 'product', 'tracking': 'lot'})
        cls.Line = cls.env['sh.quality.check.line']
        cls.Act = cls.env['x_qc_roll_activity']
        cls.Kpi = cls.env['x_qc_roll_kpi']

    def _line(self, roll_type='rp', lot='P0001.01.003.007.10000'):
        lot = self.env['stock.lot'].create({'name': lot, 'product_id': self.product.id})
        return self.Line.create({'name': 'QC KPI', 'product_id': self.product.id, 'lot_id': lot.id, 'x_roll_type': roll_type})

    def _acts(self, line, **kw):
        return self.Act.search([('x_line_id', '=', line.id)] + [(k, '=', v) for k, v in kw.items()])

    def _back(self, line, minutes=60):
        """Pretend the running work started `minutes` ago."""
        act = self._acts(line, x_state='berjalan')
        act.write({'x_tgl_mulai': fields.Datetime.now() - timedelta(minutes=minutes)})
        return act

    def _as(self, user, line):
        return line.with_user(user)

    def test_01_new_document_queues_inspect(self):
        line = self._line()
        act = self._acts(line)
        self.assertEqual((act.x_tahap, act.x_state), ('inspect', 'antre'))
        self.assertEqual(line.x_insp_state, 'antre')

    def test_02_rolling_type_required(self):
        line = self._line(roll_type=False)
        with self.assertRaises(UserError):
            self._as(self.inspector, line).action_x_start_inspect()

    def test_03_rolling_to_platter_flow(self):
        line = self._line('rp')
        self._as(self.inspector, line).action_x_start_inspect()
        self._back(line)
        with self.assertRaises(UserError):
            self._as(self.inspector, line).action_x_finish_inspect()
        line.yard_counter_qty = 120
        self._as(self.inspector, line).action_x_finish_inspect()
        self.assertEqual(self._acts(line, x_tahap='rolling').x_state, 'antre')
        self.assertTrue(line.x_roll_open)
        self.assertEqual(line.x_flow, 'rolling')

        self._as(self.roller, line).action_x_start_rolling()
        self.assertTrue(self._as(self.roller, line).x_locked)
        self.assertFalse(self._as(self.manager, line).x_locked)
        self._back(line, 30)
        self._as(self.roller, line).action_x_finish_rolling()
        line.action_validate()

        insp = self._acts(line, x_tahap='inspect')
        self.assertEqual(insp.x_hasil, 'pass')
        self.assertEqual(line.x_flow, 'pass')
        self.assertAlmostEqual(line.x_roll_qty, 120)
        kpi = self.Kpi.search([('x_user_id', '=', self.inspector.id), ('x_periode', '=', 'harian')])
        self.assertEqual((kpi.x_tahap, kpi.x_roll), ('inspect', 1))
        self.assertAlmostEqual(kpi.x_mph, 120, delta=1)
        kpi_r = self.Kpi.search([('x_user_id', '=', self.roller.id), ('x_periode', '=', 'harian')])
        self.assertAlmostEqual(kpi_r.x_mph, 240, delta=2)
        self.assertEqual(len(self.Kpi.search([('x_user_id', '=', self.inspector.id)])), 3)

    def test_04_rolling_to_rolling_is_one_pass(self):
        line = self._line('rr')
        self._as(self.inspector, line).action_x_start_inspect_rolling()
        self.assertEqual(line.x_roll_state, 'na')
        self.assertEqual(line.x_flow_gab, 'todo')
        line.yard_counter_qty = 50
        self._as(self.inspector, line).action_x_finish_inspect()
        self.assertFalse(self._acts(line, x_tahap='rolling'))
        self.assertEqual(self._acts(line).x_tahap, 'gabungan')
        self.assertEqual(line.x_progress, 100)

    def test_05_validate_while_inspect_runs(self):
        line = self._line()
        self._as(self.inspector, line).action_x_start_inspect()
        with self.assertRaises(UserError):
            self._as(self.inspector, line).action_validate()
        self._as(self.manager, line).action_validate()
        act = self._acts(line, x_tahap='inspect')
        self.assertEqual((act.x_state, act.x_hasil), ('selesai', 'pass'))
        self.assertFalse(self.Kpi.search([('x_user_id', '=', self.inspector.id)]), 'qty 0 is not counted')

    def test_06_one_running_work_per_operator(self):
        a, b = self._line(), self._line(lot='LOT-B')
        self._as(self.inspector, a).action_x_start_inspect()
        with self.assertRaises(UserError):
            self._as(self.inspector, b).action_x_start_inspect()

    def test_07_pause_and_finish_while_paused(self):
        line = self._line()
        self._as(self.inspector, line).action_x_start_inspect()
        act = self._back(line, 60)
        self._as(self.inspector, line).action_x_pause()
        mine = self._as(self.inspector, line)
        self.assertTrue(mine.x_is_paused and mine.x_can_resume and not mine.x_can_pause)
        pause = act.x_pause_ids
        pause.x_mulai = fields.Datetime.now() - timedelta(minutes=20)
        self._as(self.inspector, line).action_x_resume()
        self.assertAlmostEqual(act.x_pause_min, 20, delta=0.5)

        line2 = self._line(lot='LOT-P2')
        line2.yard_counter_qty = 10
        line.yard_counter_qty = 100
        self._as(self.inspector, line).action_x_finish_inspect()
        self.assertAlmostEqual(act.x_durasi, 40, delta=0.5)

        self._as(self.inspector, line2).action_x_start_inspect()
        self._as(self.inspector, line2).action_x_pause()
        self._as(self.inspector, line2).action_x_finish_inspect()
        act2 = self._acts(line2, x_tahap='inspect')
        self.assertTrue(act2.x_end_paused)
        self.assertTrue(act2.x_pause_ids.x_selesai)
        self.assertTrue(line2.x_end_paused)
        kpi = self.Kpi.search([('x_user_id', '=', self.inspector.id), ('x_periode', '=', 'harian')])
        self.assertEqual(kpi.x_roll, 1, 'work finished while paused is not counted')

    def test_08_reset_to_draft(self):
        line = self._line()
        self._as(self.inspector, line).action_x_start_inspect()
        line.yard_counter_qty = 80
        self._as(self.inspector, line).action_x_finish_inspect()
        line.action_validate()
        line.action_reset_to_draft()
        self.assertEqual(len(self._acts(line, x_state='batal', x_reset_no=1)), 2)
        self.assertEqual(self._acts(line, x_state='antre').x_tahap, 'inspect')
        self.assertEqual(line.x_reset_count, 1)
        self.assertIn('Reset #1', line.message_ids[0].body)
        self.assertFalse(self.Kpi.search([('x_user_id', '=', self.inspector.id)]), 'reset work drops out of KPI')

    def test_08b_pause_history_after_reset(self):
        line = self._line()
        self._as(self.inspector, line).action_x_start_inspect()
        self._as(self.inspector, line).action_x_pause()
        self._as(self.inspector, line).action_x_resume()
        line.yard_counter_qty = 80
        self._as(self.inspector, line).action_x_finish_inspect()
        line.action_validate()
        line.action_reset_to_draft()
        self._as(self.inspector, line).action_x_start_inspect()
        self._as(self.inspector, line).action_x_pause()
        old, new = line.x_pause_ids.sorted('id')
        self.assertEqual((old.x_reset_no, old.x_act_state), (1, 'batal'))
        self.assertEqual((new.x_reset_no, new.x_act_state), (0, 'berjalan'))

    def test_09_cancel_qc_cancels_work(self):
        line = self._line()
        line.x_cancelled = True
        self.assertEqual(self._acts(line).x_state, 'batal')

    def test_10_rolling_needs_finished_inspect(self):
        line = self._line()
        with self.assertRaises(ValidationError):
            self.Act.create({'x_line_id': line.id, 'x_tahap': 'rolling', 'x_state': 'berjalan'})
        with self.assertRaises(ValidationError):
            self.Act.create({'x_line_id': line.id, 'x_tahap': 'inspect', 'x_state': 'antre'})

    def test_11_lot_parts(self):
        line = self._line()
        self.assertEqual((line.x_lot_no, line.x_no_pcs), ('3', '7'))
        other = self._line(lot='ABC-1')
        self.assertEqual((other.x_lot_no, other.x_no_pcs), ('', ''))

    def test_12_recalculate_matches_instant(self):
        line = self._line()
        self._as(self.inspector, line).action_x_start_inspect()
        self._back(line, 30)
        line.yard_counter_qty = 60
        self._as(self.inspector, line).action_x_finish_inspect()
        before = self.Kpi.search_read([('x_user_id', '=', self.inspector.id)], ['x_periode', 'x_roll', 'x_qty'], order='x_periode')
        self.Kpi.search([('x_user_id', '=', self.inspector.id)]).unlink()
        self.Kpi._x_recalculate(60)
        after = self.Kpi.search_read([('x_user_id', '=', self.inspector.id)], ['x_periode', 'x_roll', 'x_qty'], order='x_periode')
        strip = lambda rows: [(r['x_periode'], r['x_roll'], r['x_qty']) for r in rows]
        self.assertEqual(strip(before), strip(after))

    def test_12b_recalculate_menu_rights(self):
        menu = self.env.ref('mst17_qc_kpi.action_recalculate_kpi')
        self.assertEqual(menu.with_user(self.manager).run()['tag'], 'display_notification')
        with self.assertRaises(AccessError):
            menu.with_user(self.inspector).run()

    def test_13_print_customer(self):
        line = self._line()
        line.yard_counter_qty = 99
        partner = self.env['res.partner'].create({'name': 'Customer KPI', 'customer_rank': 1})
        wiz = self.env['x_qc_print_customer'].with_user(self.inspector).create({'x_partner_id': partner.id, 'x_line_ids': [(6, 0, line.ids)]})
        action = wiz.action_x_print()
        self.assertEqual(action['report_name'], 'mst17_qc_kpi.report_inspect_customer')
        html = self.env['ir.actions.report']._render_qweb_html(
            'mst17_qc_kpi.report_inspect_customer', line.ids, data=action['data'])[0].decode()
        self.assertIn('Customer KPI', html)
        self.assertIn('LAPORAN INSPECTING KAIN', html)

    def test_14_print_pass_qty(self):
        """Pass Qty sits next to Yds/Mtr, and every row keeps the same columns (with and without defects)."""
        plain, defects = self._line(), self._line(lot='P0001.01.003.008.10000')
        (plain | defects).write({'yard_counter_qty': 99, 'pass_qty': 95.5})
        defects.detail_ids = [(0, 0, {'yard_ke': 10, 'no_cacat': 1, 'nilai_poin': 2, 'remarks': 'Bolong'}),
                              (0, 0, {'yard_ke': 40, 'no_cacat': 4, 'nilai_poin': 3})]
        html = self.env['ir.actions.report']._render_qweb_html(
            'mst17_qc_kpi.report_inspect_customer', (plain | defects).ids)[0].decode()
        rows = [[(td.text or '').strip() for td in tr.findall('td')]
                for tr in fromstring(html).xpath("//table[contains(@class, 'table-bordered')]//tr")]
        self.assertEqual(rows[0][:4], ['No Pcs', 'Yds/Mtr', 'Pass Qty', 'Lot'])
        self.assertEqual([len(row) for row in rows], [11] * len(rows))
        self.assertEqual([row[1:3] for row in rows[1:]], [['99', '95.5'], ['99', '95.5'], ['', '']])
        self.assertEqual([row[-1] for row in rows], ['Keterangan', '', '', ''])  # left blank on purpose


@tagged('post_install', '-at_install')
class TestQcKpiExport(HttpCase):

    def test_export_template(self):
        """The template opens in the export dialog and gives one Excel row per defect, in CAB 3 order."""
        product = self.env['product.product'].create({'name': 'KPI Export', 'default_code': 'KX1', 'tracking': 'lot'})
        lot = self.env['stock.lot'].create({'name': 'P0001.01.003.007.10000', 'product_id': product.id})
        line = self.env['sh.quality.check.line'].create({
            'name': 'QC X', 'product_id': product.id, 'lot_id': lot.id, 'x_roll_type': 'rp', 'yard_counter_qty': 100, 'pass_qty': 95,
            'lebar_inch': 58, 'akumulasi_poin': 5, 'nilai_grading': 3.1, 'detail_ids': [
                (0, 0, {'yard_ke': 10, 'no_cacat': 1, 'nilai_poin': 2, 'remarks': 'Bolong'}),
                (0, 0, {'yard_ke': 40, 'no_cacat': 4, 'nilai_poin': 3, 'remarks': 'Kotor'})]})
        template = self.env.ref('mst17_qc_kpi.export_inspect_customer')
        new_test_user(self.env, 'kpi_export', groups=(
            'base.group_user,base.group_allow_export,stock.group_stock_user,mst17_qc_kpi.group_qc_manager'))
        self.authenticate('kpi_export', 'kpi_export')
        columns = self.url_open('/web/export/namelist', data=json.dumps({'params': {
            'model': line._name, 'export_id': template.id}}), headers={'Content-Type': 'application/json'}).json()['result']
        names = [c['name'] for c in columns]
        self.assertEqual(len(names), len(set(names)))
        expected = template.export_fields.mapped('name')
        if 'purchase_ids_char' not in lot._fields:  # field of the Impact module
            expected.remove('lot_id/purchase_ids_char')
        self.assertEqual(names, expected)
        self.assertFalse({'description', 'detail_ids/remarks'} & set(names), 'QC notes stay out of the customer file')

        response = self.url_open('/web/export/xlsx', data={'csrf_token': http.Request.csrf_token(self), 'data': json.dumps({
            'model': line._name, 'ids': line.ids, 'domain': [], 'fields': columns, 'import_compat': False, 'groupby': []})})
        response.raise_for_status()
        rows = [list(r) for r in load_workbook(io.BytesIO(response.content)).active.iter_rows(values_only=True)]
        table = names.index('x_no_pcs')
        self.assertEqual([[str(v) if v else '' for v in r[table:]] for r in rows[1:]], [
            ['7', '100', '95', '3', '58', '10', '1', '2', '5', '3.1'],
            ['', '', '', '', '', '40', '4', '3', '', '']])
