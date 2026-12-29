from odoo.tests import tagged
from odoo.tests.common import TransactionCase

REPORT = 'mst17_credit_note.report_credit_note_'


@tagged('post_install', '-at_install')
class TestCreditNote(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.partner = cls.env['res.partner'].create({
            'name': 'CN Customer', 'street': 'CN Office', 'l10n_id_tax_name': 'CN TAX NAME', 'l10n_id_tax_address': 'CN TAX ADDRESS'})
        cls.shipping = cls.env['res.partner'].create({
            'name': 'CN Warehouse', 'type': 'delivery', 'parent_id': cls.partner.id, 'street': 'CN Delivery Street'})
        cls.move = cls.env['account.move'].create({
            'move_type': 'out_refund', 'partner_id': cls.partner.id, 'partner_shipping_id': cls.shipping.id,
            'narration': '<p><br></p><p>&nbsp;</p><p>First note</p><p>Second note</p>'})

    def _html(self, name):
        html = self.env['ir.qweb']._render(REPORT + name, {
            'docs': self.move, 'env': self.env, 'company': self.env.company, 'res_company': self.env.company, 'web_base_url': ''})
        return str(html)

    def test_01_without_address(self):
        html = self._html('without_address')
        self.assertIn('CREDIT NOTE', html)
        self.assertEqual(html.count('CN TAX ADDRESS'), 1)
        self.assertNotIn('Alamat Pengiriman', html)

    def test_02_tax_address(self):
        html = self._html('tax_address')
        self.assertIn('Alamat Pengiriman', html)
        self.assertEqual(html.count('CN TAX ADDRESS'), 2)
        self.assertNotIn('CN Delivery Street', html)

    def test_03_delivery_address(self):
        html = self._html('delivery_address')
        self.assertEqual(html.count('CN TAX ADDRESS'), 1)
        self.assertIn('CN Warehouse', html)
        self.assertIn('CN Delivery Street', html)

    def test_04_narration_without_empty_paragraphs(self):
        self.assertEqual(self.move._x_print_narration(), '<p>First note</p><p>Second note</p>')
        self.move.narration = False
        self.assertEqual(self.move._x_print_narration(), '')

    def test_05_in_print_menu(self):
        reports = self.env['ir.actions.report'].search([('report_name', '=like', REPORT + '%')])
        self.assertEqual(len(reports), 3)
        self.assertEqual(set(reports.binding_model_id.mapped('model')), {'account.move'})
        self.assertEqual(set(reports.paperformat_id.mapped('margin_bottom')), {40})
