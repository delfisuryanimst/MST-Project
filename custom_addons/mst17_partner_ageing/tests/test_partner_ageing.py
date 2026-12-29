from datetime import date, timedelta

from odoo.exceptions import AccessError, UserError
from odoo.tests import new_test_user, tagged

from odoo.addons.account.tests.common import AccountTestInvoicingCommon

from ..models import ageing_core as core

AS_OF = date(2020, 10, 31)


@tagged('post_install', '-at_install')
class TestPartnerAgeing(AccountTestInvoicingCommon):

    @classmethod
    def setUpClass(cls, chart_template_ref=None):
        super().setUpClass(chart_template_ref=chart_template_ref)
        cls.partner = cls.env['res.partner'].create({'name': 'Ageing Customer', 'ref': 'AG01', 'user_id': cls.env.user.id})
        cls.accountant = new_test_user(cls.env, 'ag_accountant', groups='account.group_account_user')
        cls.billing = new_test_user(cls.env, 'ag_billing', groups='account.group_account_invoice')

    def _invoice(self, amount, due, move_type='out_invoice', ref=False):
        move = self.init_invoice(move_type, partner=self.partner, invoice_date='2020-01-01', amounts=[amount])
        move.write({'invoice_payment_term_id': False, 'invoice_date_due': due, 'ref': ref})
        move.action_post()
        return move

    def _pay(self, move, amount, day):
        self.env['account.payment.register'].with_context(active_model='account.move', active_ids=move.ids).create({
            'amount': amount, 'payment_date': day})._create_payments()

    def _report(self, jenis='piutang'):
        report = self.env['x_partner_ageing'].with_user(self.accountant).create({'x_jenis': jenis, 'x_tanggal': AS_OF})
        report.action_x_calculate()
        return report

    def _mine(self, records):
        return records.filtered(lambda r: r.x_partner_id == self.partner)

    def test_01_receivable(self):
        paid_later = self._invoice(1000, '2020-10-01', ref='PO-1')
        self._pay(paid_later, 400, '2020-10-15')
        self._pay(paid_later, 600, '2020-11-15')
        paid = self._invoice(500, '2020-10-01')
        self._pay(paid, 500, '2020-10-20')
        self._invoice(200, '2020-12-01')
        report = self._report()
        lines = self._mine(report.x_line_ids)
        self.assertEqual([(l.x_amount, l.x_bucket, l.x_hari) for l in lines], [(600, '0_30', 30), (200, 'not_due', -31)])
        self.assertEqual(lines[0].x_name.count('PO-1'), 1)
        total = self._mine(report.x_rekap_ids)
        self.assertEqual((total.x_amount, total.x_b_0_30, total.x_overdue, total.x_jumlah_dok), (800, 600, 600, 2))
        self.assertEqual((total.x_contact_ref, total.x_user_id), ('AG01', self.env.user))
        self.assertEqual(report.x_name, 'Receivable as of 31/10/2020')
        self.assertAlmostEqual(report.x_total, sum(report.x_rekap_ids.mapped('x_amount')))
        report.action_x_calculate()
        self.assertEqual(len(self._mine(report.x_line_ids)), 2)

    def test_02_payable(self):
        self._invoice(300, '2020-06-01', 'in_invoice')
        self._invoice(100, '2020-12-01')
        total = self._mine(self._report('hutang').x_rekap_ids)
        self.assertEqual((total.x_amount, total.x_b_121_180, total.x_user_id.id, total.x_credit_limit), (300, 300, False, 0))

    def test_03_buckets(self):
        for days, key in [(-5, 'not_due'), (0, 'not_due'), (1, '0_30'), (31, '0_30'), (32, '31_60'), (61, '31_60'), (62, '61_90'),
                          (91, '61_90'), (92, '91_120'), (121, '91_120'), (122, '121_180'), (181, '121_180'), (182, '180'), (999, '180')]:
            self.assertEqual(core.bucket(days), key, days)

    def test_04_core(self):
        partners = {1: {'id': 1, 'ref': False, 'user_id': False, 'team_id': (7, 'T'), 'group_credit_limit_id': (3, 'Grup A')}}
        line = {'move_id': (9, 'INV/1 (R)'), 'ref': 'R', 'date': AS_OF - timedelta(days=40), 'date_maturity': False, 'partner_id': (1, 'A')}
        lines = [{**line, 'id': 1, 'balance': 100.0}, {**line, 'id': 2, 'balance': -30.0, 'ref': 'Z'}, {**line, 'id': 3, 'balance': 50.0}]
        partials = [{'debit_move_id': 3, 'credit_move_id': 2, 'amount': 10.0}, {'debit_move_id': 3, 'credit_move_id': 99, 'amount': 40.0}]
        rows = core.compute(lines, partials, partners, AS_OF, True)
        self.assertEqual([(r['x_amount'], r['x_bucket'], r['x_name']) for r in rows],
                         [(100, '31_60', 'INV/1 (R)'), (-20, '31_60', 'INV/1 (R) (Z)')])
        total, = core.summary(rows, {1: 'A'})
        self.assertEqual((total['x_amount'], total['x_b_31_60'], total['x_group_name'], total['x_team_id']), (80, 80, 'Grup A', 7))

    def test_05_access(self):
        report = self._report()
        self.assertTrue(report.with_user(self.billing).x_name)
        with self.assertRaises(AccessError):
            report.with_user(self.billing).action_x_calculate()
        with self.assertRaises(UserError):
            self.env['x_partner_ageing'].with_user(self.accountant).new({'x_jenis': 'piutang'}).action_x_calculate()
