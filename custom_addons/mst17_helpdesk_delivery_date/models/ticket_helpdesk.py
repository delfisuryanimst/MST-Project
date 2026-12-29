from odoo import api, fields, models

MONTHS = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"]


class TicketHelpdesk(models.Model):
    _inherit = "ticket.helpdesk"

    x_invoice_delivery_date = fields.Char(string="Delivery Date", compute="_compute_x_invoice_delivery_date")

    @api.depends("move_id.delivery_date")
    def _compute_x_invoice_delivery_date(self):
        # sudo: helpdesk users may not read invoices.
        for ticket in self:
            day = ticket.sudo().move_id.delivery_date
            ticket.x_invoice_delivery_date = day and "%d %s %d" % (day.day, MONTHS[day.month - 1], day.year)
