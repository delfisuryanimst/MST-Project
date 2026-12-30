from odoo.tests import tagged
from odoo.tests.common import TransactionCase


@tagged('post_install', '-at_install')
class TestAutofill(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if 'title' not in cls.env['sh.quality.alert']._fields:
            cls.skipTest(cls, 'no title on the alert (install local_qc_alert locally)')

    def _alert_model(self, **check_vals):
        """Alert model with the context of the Quality Alerts button."""
        check = self.env['sh.quality.check.line'].create({'name': 'QC', **check_vals})
        return self.env['sh.quality.alert'].with_context(default_qc_line_id=check.id)

    def test_01_title(self):
        for title, vals in (
            ('RUBAH QTY', {'yard_asal': 50}),
            ('SCRAP DAN RUBAH QTY', {'yard_asal': 50, 'scrap_qty': 5}),
            ('DOWNGRADE', {'yard_asal': 50, 'down_qty': 50}),
            ('DOWNGRADE DAN RUBAH QTY', {'yard_asal': 50, 'down_qty': 20}),
            ('DOWNGRADE DAN SCRAP', {'yard_asal': 50, 'down_qty': 45, 'scrap_qty': 5}),
            ('DOWNGRADE, SCRAP DAN RUBAH QTY', {'yard_asal': 85.3, 'down_qty': 10, 'scrap_qty': 4.3}),
        ):
            self.assertEqual(self._alert_model(**vals).default_get(['title'])['title'], title)

    def test_02_typed_title_is_kept(self):
        Alert = self._alert_model(yard_asal=50, scrap_qty=5)
        self.assertEqual(Alert.create({'name': 'QA', 'title': 'POTONG ROLL'}).title, 'POTONG ROLL')
        alert = Alert.create({'name': 'QA'})
        self.assertEqual(alert.title, 'SCRAP DAN RUBAH QTY')
        alert.title = 'RUBAH LOT'
        self.assertEqual(alert.title, 'RUBAH LOT')
        self.assertEqual(Alert.with_context(default_title='X').default_get(['title']), {'title': 'X'})

    def test_03_quantities_of_the_button_are_kept(self):
        Alert = self._alert_model(yard_asal=54.68, scrap_qty=5.68, pass_qty=45).with_context(
            default_down_proposed_qty=45, default_scrap_proposed_qty=5.68)
        self.assertEqual(Alert.default_get(['title', 'down_proposed_qty', 'scrap_proposed_qty']), {
            'title': 'SCRAP DAN RUBAH QTY', 'down_proposed_qty': 45, 'scrap_proposed_qty': 5.68})

    def test_04_without_check(self):
        self.assertNotIn('title', self.env['sh.quality.alert'].default_get(['title']))
