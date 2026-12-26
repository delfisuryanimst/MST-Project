from odoo import api, fields, models
from odoo.exceptions import UserError

from .config import MONTH_FIELDS, check_manager

STATES = [("draft", "Draft"), ("submitted", "Submitted"), ("approved", "Approved")]


class DpMonthMixin(models.AbstractModel):
    _name = "mst.dp.month.mixin"
    _description = "Demand Planner 12 Months"

    tag_id = fields.Many2one("res.partner.category", "Customer / Brand Tag", required=True, ondelete="restrict")
    product_id = fields.Many2one("mst.dp.product.pareto", "Product Tag / Group", required=True, ondelete="restrict")
    m01 = fields.Float("Jan")
    m02 = fields.Float("Feb")
    m03 = fields.Float("Mar")
    m04 = fields.Float("Apr")
    m05 = fields.Float("May")
    m06 = fields.Float("Jun")
    m07 = fields.Float("Jul")
    m08 = fields.Float("Aug")
    m09 = fields.Float("Sep")
    m10 = fields.Float("Oct")
    m11 = fields.Float("Nov")
    m12 = fields.Float("Dec")
    total = fields.Float(compute="_compute_total", store=True)

    @api.depends(*MONTH_FIELDS)
    def _compute_total(self):
        for r in self:
            r.total = sum(r[f] for f in MONTH_FIELDS)


class DpSalespersonMixin(models.AbstractModel):
    _name = "mst.dp.salesperson.mixin"
    _description = "Demand Planner Salesperson, Team and Group"

    year = fields.Integer("Budget Year", required=True, default=lambda s: fields.Date.today().year)
    user_id = fields.Many2one("res.users", "Salesperson", required=True, ondelete="restrict", default=lambda s: s.env.user)
    team_id = fields.Many2one("crm.team", "Sales Team")
    group_id = fields.Many2one("mst.dp.group", "Demand Planner Group")
    state = fields.Selection(STATES, "Status", default="draft", required=True, copy=False)
    note = fields.Text("Notes")

    @api.model_create_multi
    def create(self, vals_list):
        recs = super().create(vals_list)
        recs._fill_team_group()
        return recs

    def write(self, vals):
        res = super().write(vals)
        if {"user_id", "team_id"} & set(vals):
            self._fill_team_group()
        return res

    def _fill_team_group(self):
        for r in self:
            team = r.team_id or r.user_id.sale_team_id
            vals = {}
            if not r.team_id and team:
                vals["team_id"] = team.id
            if not r.group_id and team:
                vals["group_id"] = self.env["mst.dp.group"].search([("team_ids", "in", team.ids)], limit=1).id
            if vals:
                r.write(vals)

    def _budget(self):
        return self.env["mst.dp.budget"].search([("year", "=", self.year), ("user_id", "=", self.user_id.id)], limit=1)

    def action_approve(self):
        check_manager(self.env)
        self.filtered(lambda r: r.state == "submitted").write({"state": "approved"})

    def action_draft(self):
        check_manager(self.env)
        self.write({"state": "draft"})


class DpBudget(models.Model):
    _name = "mst.dp.budget"
    _inherit = "mst.dp.salesperson.mixin"
    _description = "Demand Planner Master Budget"
    _order = "year desc, user_id"

    name = fields.Char("Reference", compute="_compute_name", store=True)
    target = fields.Float("Assigned Annual Target (Yard)")
    line_ids = fields.One2many("mst.dp.budget.line", "budget_id", "Customer & Product Breakdown")
    total = fields.Float("Budget Breakdown Total", compute="_compute_total")
    unallocated = fields.Float("Unallocated Target", compute="_compute_total")

    _sql_constraints = [("year_user_uniq", "unique(year, user_id)", "This salesperson already has a Master Budget for this year.")]

    @api.depends("year", "user_id")
    def _compute_name(self):
        for r in self:
            r.name = "MB/%s/%s" % (r.year or "", r.user_id.name or "")

    @api.depends("target", "line_ids.total")
    def _compute_total(self):
        for r in self:
            r.total = sum(r.line_ids.mapped("total"))
            r.unallocated = r.target - r.total

    def action_submit(self):
        for r in self.filtered(lambda x: x.state == "draft"):
            if not r.line_ids:
                raise UserError("Add at least one Customer x Product line.")
            if abs(r.unallocated) > 0.01:
                raise UserError("Budget total (%s) must equal the Assigned Annual Target (%s)." % (r.total, r.target))
            r.state = "submitted"


class DpBudgetLine(models.Model):
    _name = "mst.dp.budget.line"
    _inherit = "mst.dp.month.mixin"
    _description = "Demand Planner Master Budget Line"

    budget_id = fields.Many2one("mst.dp.budget", "Master Budget", required=True, ondelete="cascade", index=True)
