from odoo import fields, models


class AccountPayment(models.Model):
    _inherit = "account.payment"

    # Stored like live, to group and filter. They follow the contact: old payments move along when its salesperson changes.
    x_sales_contact = fields.Many2one(related="partner_id.user_id", string="Salesperson (Contact)", store=True)
    x_team_contact = fields.Many2one(related="partner_id.team_id", string="Sales Team (Contact)", store=True)


class AccountMoveLine(models.Model):
    _inherit = "account.move.line"

    x_contact_ref = fields.Char(related="partner_id.ref", string="Contact ID")
    x_sales_team_id = fields.Many2one(related="partner_id.team_id", string="Sales Team")
