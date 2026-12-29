from datetime import date

from odoo import Command
from odoo.tests import Form, TransactionCase, tagged

P = "x_vendor_promise_date_subcon_2"
D1, D2, D3 = date(2027, 1, 5), date(2027, 1, 9), date(2027, 1, 20)


@tagged("post_install", "-at_install")
class TestSubconPromise(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.product = cls.env["product.product"].create({"name": "Subcon Fabric", "type": "product"})
        cls.vendor = cls.env["res.partner"].create({"name": "Subcon Vendor"})

    def _subcon(self, **line):
        return self.env["subcontracting"].create({
            "vendor_id": self.vendor.id, "order_date": D1,
            "subcon_line_ids": [Command.create({"product_id": self.product.id, "quantity": 10, **line})]})

    def test_follows_in_draft_then_keeps(self):
        subcon = self._subcon(expected_arrival_date=D1)
        line = subcon.subcon_line_ids
        self.assertEqual(line[P], D1)
        line.expected_arrival_date = D2
        self.assertEqual(line[P], D2)
        subcon.prepare_process()
        line.expected_arrival_date = D3
        self.assertEqual(line[P], D2)
        subcon.action_close_subcon()
        self.assertEqual(line[P], D2)

    def test_typed_date_is_kept(self):
        """The date typed together with the arrival date must survive the save (it does not with the UI field)."""
        line = self._subcon(**{"expected_arrival_date": D1, P: D3}).subcon_line_ids
        self.assertEqual(line[P], D3)
        line.write({"expected_arrival_date": D2, P: D1})
        self.assertEqual(line[P], D1)
        line.subcon_id.prepare_process()
        self.assertEqual(line[P], D1)

    def test_form(self):
        with Form(self.env["subcontracting"]) as form:
            form.vendor_id = self.vendor
            with form.subcon_line_ids.new() as row:
                row.product_id = self.product
                row.expected_arrival_date = D1
                self.assertEqual(row[P], D1)
                row[P] = D2
        subcon = form.record
        self.assertEqual(subcon.subcon_line_ids[P], D2)
        subcon.prepare_process()
        with self.assertRaises(AssertionError), Form(subcon) as form, form.subcon_line_ids.edit(0) as row:
            row[P] = D3

    def test_fill_old_only_fills_empty(self):
        empty, filled = self._subcon(expected_arrival_date=D1), self._subcon(expected_arrival_date=D1)
        (empty | filled).prepare_process()
        empty.subcon_line_ids[P] = False
        filled.subcon_line_ids[P] = D3
        self.env.ref("mst17_subcon_promise.action_fill_old_vendor_promise_date").with_context(
            active_model="subcontracting", active_ids=(empty | filled).ids).run()
        self.assertEqual((empty.subcon_line_ids[P], filled.subcon_line_ids[P]), (D1, D3))
