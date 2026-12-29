from datetime import date

from odoo import Command
from odoo.exceptions import AccessError
from odoo.tests import Form, TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestHelpdeskDeliveryDate(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.partner = cls.env["res.partner"].create({"name": "Ticket Customer"})
        cls.invoice = cls.env["account.move"].create({
            "move_type": "out_invoice", "partner_id": cls.partner.id, "delivery_date": date(2026, 11, 26)})
        cls.ticket = cls.env["ticket.helpdesk"].create({"subject": "Wrong color", "move_id": cls.invoice.id})

    def test_text_follows_invoice(self):
        self.assertEqual(self.ticket.x_invoice_delivery_date, "26 Nov 2026")
        self.invoice.delivery_date = date(2026, 5, 3)
        self.assertEqual(self.ticket.x_invoice_delivery_date, "3 Mei 2026")
        self.invoice.delivery_date = False
        self.assertFalse(self.ticket.x_invoice_delivery_date)
        self.ticket.move_id = False
        self.assertFalse(self.ticket.x_invoice_delivery_date)

    def test_user_without_invoice_access(self):
        user = self.env["res.users"].with_context(no_reset_password=True).create({
            "name": "Ticket User", "login": "ticket_user",
            "groups_id": [Command.set([self.env.ref("base.group_user").id])]})
        with self.assertRaises(AccessError):
            self.invoice.with_user(user).read(["delivery_date"])
        self.assertEqual(self.ticket.with_user(user).x_invoice_delivery_date, "26 Nov 2026")

    def test_form_updates_when_invoice_is_chosen(self):
        with Form(self.env["ticket.helpdesk"]) as form:
            form.subject = "New"
            self.assertFalse(form.x_invoice_delivery_date)
            form.move_id = self.invoice
            self.assertEqual(form.x_invoice_delivery_date, "26 Nov 2026")
