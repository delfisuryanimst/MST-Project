from datetime import date, datetime, timedelta

from odoo.exceptions import AccessError, UserError
from odoo.tests import new_test_user, tagged
from odoo.tests.common import TransactionCase

from ..models import fif_core as core

REQ = date(2020, 10, 10)


@tagged('post_install', '-at_install')
class TestFifOtd(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.product = cls.env['product.product'].create({'name': 'FIF Fabric', 'type': 'product'})
        cls.partner = cls.env['res.partner'].create({'name': 'FIF Customer'})
        cls.user = new_test_user(cls.env, 'fif_user', groups='base.group_user,mst17_fif_otd.group_fif_otd')

    def _order(self, deliveries, qty=100, team=False):
        """Order requested for 10 Oct 2020, delivered as [(datetime UTC, qty, note)]."""
        order = self.env['sale.order'].create({
            'partner_id': self.partner.id, 'team_id': team and team.id,
            'order_line': [(0, 0, {'product_id': self.product.id, 'product_uom_qty': qty})]})
        order.action_confirm()
        order.write({'date_order': datetime(2020, 10, 1, 3), 'commitment_date': datetime(2020, 10, 10, 3)})
        for done, delivered, note in deliveries:
            picking = order.picking_ids.filtered(lambda p: p.state not in ('done', 'cancel'))
            picking.move_ids.write({'quantity': delivered, 'picked': True})
            picking._action_done()
            picking.write({'date_done': done, 'note': note})
        return order

    def _report(self, group='mst'):
        return self.env['x_fif_report'].with_user(self.user).create({
            'x_date_from': '2020-10-01', 'x_date_to': '2020-10-31', 'x_kelompok': group})

    def _values(self, deliveries, qty=100.0, delivered=None, admin=False):
        """Line values for deliveries given as (days after the request date, qty)."""
        line = {'id': 1, 'product_id': (1, 'x'), 'product_uom_qty': qty,
                'qty_delivered': sum(d[1] for d in deliveries) if delivered is None else delivered}
        return core.line_values(line, [(REQ + timedelta(days=n), q) for n, q in deliveries], REQ, admin)

    def test_01_calculate(self):
        full = self._order([(datetime(2020, 10, 9, 3), 100, False)])
        late = self._order([(datetime(2020, 10, 9, 3), 40, False), (datetime(2020, 10, 15, 3), 60, False)])
        report = self._report()
        report.action_x_calculate()
        lines = {line.x_order_id: line for line in report.x_line_ids}
        self.assertEqual(lines[full].x_hasil, 'fif100')
        self.assertEqual((lines[late].x_hasil, lines[late].x_first_qty, lines[late].x_second_qty), ('otd1', 40, 60))
        self.assertEqual((report.x_total, report.x_fif100, report.x_bo, report.x_otd1), (2, 1, 1, 1))
        self.assertEqual((report.x_fif100_pct, report.x_otd1_pct, report.x_fif_qty_pct), (50, 100, 70))
        self.assertEqual((report.x_state, report.x_name), ('done', 'FIF MST - 01/10/2020 to 31/10/2020'))
        report.action_x_calculate()
        self.assertEqual(len(report.x_line_ids), 2)
        self.assertEqual(report.action_x_customers()['domain'], [('x_report_id', '=', report.id)])

    def test_02_groups_and_period(self):
        team = self.env['crm.team'].search([('name', '=', 'SL')], limit=1) or self.env['crm.team'].create({'name': 'SL'})
        agent = self._order([(datetime(2020, 10, 9, 3), 100, False)], team=team)
        # 31 Oct 18:00 UTC is already 1 Nov in WIB.
        self._order([(datetime(2020, 10, 31, 18), 100, False)])
        mst, sl = self._report(), self._report('sl')
        mst.action_x_calculate()
        sl.action_x_calculate()
        self.assertFalse(mst.x_line_ids)
        self.assertEqual(sl.x_line_ids.x_order_id, agent)

    def test_03_admin_return_left_out(self):
        order = self._order([(datetime(2020, 10, 9, 3), 40, '<p>Retur&nbsp;Admin</p>'), (datetime(2020, 10, 10, 3), 60, False)])
        report = self._report()
        report.action_x_calculate()
        line = report.x_line_ids.filtered(lambda l: l.x_order_id == order)
        self.assertEqual((line.x_first_qty, line.x_qty_delivered, line.x_hasil), (60, 100, 'selesai'))
        self.assertAlmostEqual(line.x_fif_final, 0.6)

    def test_04_stages(self):
        for deliveries, hasil in [
                ([(0, 100)], 'fif100'), ([(-1, 90)], 'selesai'), ([(1, 100)], 'otd1'), ([(7, 100)], 'otd1'), ([(8, 100)], 'otd2'),
                ([(14, 100)], 'otd2'), ([(15, 100)], 'otdlast'), ([(-3, 50), (4, 50)], 'otd1'), ([(-3, 50), (5, 50)], 'otd2'),
                ([(0, 50), (3, 20), (10, 30)], 'otd2'), ([(0, 50), (3, 20), (11, 30)], 'otdlast'), ([(0, 50), (3, 0)], 'bo0')]:
            self.assertEqual(self._values(deliveries)['x_hasil'], hasil, deliveries)
        vals = self._values([(0, 50), (3, 20), (11, 30)])
        self.assertEqual((vals['x_otd1_txt'], vals['x_otd2_txt'], vals['x_otdlast_txt'], vals['x_otd_final_txt']), ('0%', '0%', '100%', '33%'))

    def test_05_rounding(self):
        # Subtracting these quantities leaves 1e-14, which must not become a "last" delivery.
        vals = self._values([(0, 33.3), (2, 33.4), (3, 0.1), (9, 33.2)])
        self.assertEqual((vals['x_total_actual'], vals['x_hasil']), (0, 'otd2'))
        self.assertEqual(self._values([(0, 0.1), (0, 0.2)], qty=0.3)['x_hasil'], 'fif100')
        self.assertEqual(self._values([(0, 0.7), (0, 0.1)], qty=0.8)['x_hasil'], 'fif100')

    def test_06_extra_delivery_is_not_otd(self):
        rows = [self._values([(0, 105), (20, 10)]), self._values([(0, 50), (3, 50)])]
        self.assertEqual((rows[0]['x_hasil'], rows[0]['x_n_otdlast']), ('fif100', 0))
        total = core.totals(rows)
        self.assertEqual((total['x_bo'], total['x_otd1_pct'], total['x_otdlast_pct']), (1, 100, 0))

    def test_07_uom(self):
        when = datetime(2020, 10, 9, 3)
        order = {'id': 1, 'name': 'S1', 'partner_id': False, 'team_id': False, 'user_id': False, 'tag_ids': [], 'date_order': when, 'commitment_date': False}
        data = {
            'orders': [order], 'pickings': [{'id': 5, 'sale_id': (1, ''), 'date_done': when, 'note': False}],
            'moves': [{'picking_id': (5, ''), 'sale_line_id': (7, ''), 'product_id': (3, ''), 'quantity': 10, 'product_uom': (1, '')}],
            'lines': [{'id': 7, 'order_id': (1, ''), 'product_id': (3, ''), 'product_uom_qty': 120, 'qty_delivered': 120,
                       'display_type': False, 'product_uom': (2, '')}],
            'uoms': [{'id': 1, 'factor': 1.0}, {'id': 2, 'factor': 12.0}], 'tags': []}
        row, = core.compute(data, REQ - timedelta(days=9), REQ)
        self.assertEqual((row['x_first_qty'], row['x_hasil']), (120, 'fif100'))

    def test_08_access_and_period(self):
        report = self._report()
        other = new_test_user(self.env, 'fif_other', groups='base.group_user')
        with self.assertRaises(AccessError):
            report.with_user(other).action_x_calculate()
        report.x_date_to = '2020-09-01'
        with self.assertRaises(UserError):
            report.action_x_calculate()
