from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

PARETO = [("pareto", "Pareto"), ("non_pareto", "Non Pareto")]
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
MONTH_FIELDS = ["m%02d" % i for i in range(1, 13)]


def check_manager(env):
    if not env.user.has_group("sales_team.group_sale_manager"):
        raise UserError("Only a Sales Manager can do this.")


class DpGroup(models.Model):
    _name = "mst.dp.group"
    _description = "Demand Planner Group"
    _order = "code"

    name = fields.Char("Group Name", required=True)
    code = fields.Char("Group Code", required=True)
    group_type = fields.Selection([("internal", "Internal"), ("agency", "Agency")])
    relationship = fields.Selection([("principal", "Principal"), ("agency_of_mst", "Agency of MST")])
    manager_id = fields.Many2one("res.users", "Group Manager")
    team_ids = fields.Many2many("crm.team", string="Sales Teams")
    note = fields.Text("Notes")
    active = fields.Boolean(default=True)

    @api.constrains("team_ids", "active")
    def _check_team(self):
        for rec in self.filtered("active"):
            clash = self.search([("id", "!=", rec.id), ("team_ids", "in", rec.team_ids.ids)], limit=1)
            if clash:
                teams = ", ".join((rec.team_ids & clash.team_ids).mapped("name"))
                raise ValidationError("Sales Team %s is already in active group %s." % (teams, clash.name))


class DpCustomerPareto(models.Model):
    _name = "mst.dp.customer.pareto"
    _description = "Demand Planner Customer Pareto"
    _order = "year desc, user_id, sequence, id"

    sequence = fields.Integer()
    year = fields.Integer("Budget Year", required=True, default=lambda s: fields.Date.today().year)
    user_id = fields.Many2one("res.users", "Salesperson", required=True, ondelete="restrict")
    tag_id = fields.Many2one("res.partner.category", "Customer / Brand Tag", required=True, ondelete="restrict")
    name = fields.Char(related="tag_id.name")
    actual = fields.Float("Actual YTD (Delivered)", readonly=True)
    contribution = fields.Float(readonly=True)
    pareto_class = fields.Selection(PARETO, default="non_pareto")
    active = fields.Boolean(default=True)


class DpProductPareto(models.Model):
    _name = "mst.dp.product.pareto"
    _description = "Demand Planner Product Pareto"
    _order = "year desc, group_id, sequence, id"

    sequence = fields.Integer()
    year = fields.Integer("Budget Year", required=True, default=lambda s: fields.Date.today().year)
    group_id = fields.Many2one("mst.dp.group", "Demand Planner Group", required=True, ondelete="cascade")
    name = fields.Char("Product Tag / Group", required=True)
    actual = fields.Float("Actual YTD (Delivered)", readonly=True)
    contribution = fields.Float(readonly=True)
    pareto_class = fields.Selection(PARETO, default="non_pareto")
    active = fields.Boolean(default=True)


class DpProductMap(models.Model):
    _name = "mst.dp.product.map"
    _description = "Demand Planner Product Tag Mapping"
    _order = "name, tag_id"

    group_id = fields.Many2one("mst.dp.group", "Demand Planner Group", required=True, ondelete="cascade")
    tag_id = fields.Many2one("product.tag", "Source Product Tag", required=True, ondelete="cascade")
    name = fields.Char("Reporting Group", required=True)
    map_type = fields.Selection([("odoo_tag", "Odoo Tags"), ("new_product", "New Product (NPC_)")], "Type", default="odoo_tag")
    date_from = fields.Date("Effective From")
    date_to = fields.Date("Effective To")
    active = fields.Boolean(default=True)


class DpExclusion(models.Model):
    _name = "mst.dp.exclusion"
    _description = "Demand Planner Exclusion"

    user_id = fields.Many2one("res.users", "Salesperson", help="Empty = all salespeople")
    rule_type = fields.Selection([("customer_tag", "Customer Tag"), ("picking_note", "Picking Note"),
                                  ("product_tag", "Product Tag")], "Type", required=True, default="customer_tag")
    value = fields.Char(required=True, help="Customer/Product Tag: exact name. Picking Note: contains this text.")
    name = fields.Char("Reason")
    active = fields.Boolean(default=True)
