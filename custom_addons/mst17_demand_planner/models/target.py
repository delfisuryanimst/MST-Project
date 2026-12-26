from odoo import api, fields, models
from odoo.exceptions import UserError

from .config import check_manager


class DpTarget(models.Model):
    _name = "mst.dp.target"
    _description = "Demand Planner Group Target"
    _order = "year desc, group_id"

    name = fields.Char("Reference", compute="_compute_name", store=True)
    year = fields.Integer("Budget Year", required=True, default=lambda s: fields.Date.today().year)
    group_id = fields.Many2one("mst.dp.group", "Demand Planner Group", required=True, ondelete="cascade")
    amount = fields.Float("Annual Group Target (Yard)")
    state = fields.Selection([("draft", "Draft"), ("locked", "Approved & Locked")], "Status", default="draft", required=True, copy=False)
    note = fields.Text("Notes")
    group_type = fields.Selection(related="group_id.group_type")
    manager_id = fields.Many2one(related="group_id.manager_id")
    team_line_ids = fields.One2many("mst.dp.target.team", "target_id", "Sales Team Breakdown")
    user_line_ids = fields.One2many("mst.dp.target.user", "target_id", "Individual Sales Breakdown")
    team_total = fields.Float("Sales Team Allocation", compute="_compute_totals")
    user_total = fields.Float("Individual Allocation", compute="_compute_totals")
    balance = fields.Float("Allocation Balance to Group", compute="_compute_totals")

    _sql_constraints = [("year_group_uniq", "unique(year, group_id)", "This group already has a target for this year.")]

    @api.depends("year", "group_id.code")
    def _compute_name(self):
        for r in self:
            r.name = "TA/%s/%s" % (r.year or "", r.group_id.code or "")

    @api.depends("amount", "team_line_ids.amount", "user_line_ids.amount")
    def _compute_totals(self):
        for r in self:
            r.team_total = sum(r.team_line_ids.mapped("amount"))
            r.user_total = sum(r.user_line_ids.mapped("amount"))
            r.balance = r.amount - r.team_total

    def action_load(self):
        check_manager(self.env)
        for r in self:
            if r.state != "draft":
                raise UserError("Reset the allocation to draft first.")
            have_t = r.team_line_ids.team_id
            have_u = {(u.team_id.id, u.user_id.id) for u in r.user_line_ids}
            self.env["mst.dp.target.team"].create([{"target_id": r.id, "team_id": t.id}
                                                   for t in r.group_id.team_ids if t not in have_t])
            self.env["mst.dp.target.user"].create([{"target_id": r.id, "team_id": t.id, "user_id": u.id}
                                                   for t in r.group_id.team_ids for u in t.member_ids
                                                   if (t.id, u.id) not in have_u])

    def action_lock(self):
        check_manager(self.env)
        Budget = self.env["mst.dp.budget"]
        for r in self:
            if abs(r.balance) > 0.01:
                raise UserError("Sales Team allocation (%s) must equal the Annual Group Target (%s)." % (r.team_total, r.amount))
            for tl in r.team_line_ids:
                if abs(tl.user_total - tl.amount) > 0.01:
                    raise UserError("Individual targets in %s (%s) must equal the team target (%s)." % (
                        tl.team_id.name, tl.user_total, tl.amount))
            per_user = {}
            for ul in r.user_line_ids.filtered("amount"):
                per_user.setdefault(ul.user_id, [0.0, ul.team_id])[0] += ul.amount
            for user, (amount, team) in per_user.items():
                bud = Budget.search([("year", "=", r.year), ("user_id", "=", user.id)], limit=1) or Budget.create(
                    {"year": r.year, "user_id": user.id, "team_id": team.id, "group_id": r.group_id.id})
                if bud.state == "draft":
                    bud.target = amount
                elif abs(bud.target - amount) > 0.01:
                    raise UserError("Master Budget %s is already submitted/approved with target %s. Reset it to draft first." % (
                        bud.name, bud.target))
            r.state = "locked"

    def action_draft(self):
        check_manager(self.env)
        self.write({"state": "draft"})


class DpTargetTeam(models.Model):
    _name = "mst.dp.target.team"
    _description = "Demand Planner Team Target"

    target_id = fields.Many2one("mst.dp.target", "Group Target", required=True, ondelete="cascade", index=True)
    team_id = fields.Many2one("crm.team", "Sales Team (Odoo)", required=True, ondelete="restrict")
    amount = fields.Float("Allocated Target (Yard)")
    user_total = fields.Float("Individual Total", compute="_compute_user_total")
    percent = fields.Float("Allocation %", compute="_compute_user_total")

    @api.depends("amount", "team_id", "target_id.amount", "target_id.user_line_ids.amount", "target_id.user_line_ids.team_id")
    def _compute_user_total(self):
        for r in self:
            r.user_total = sum(r.target_id.user_line_ids.filtered(lambda u: u.team_id == r.team_id).mapped("amount"))
            r.percent = r.target_id.amount and r.amount / r.target_id.amount or 0.0


class DpTargetUser(models.Model):
    _name = "mst.dp.target.user"
    _description = "Demand Planner Individual Target"
    _order = "team_id, id"

    target_id = fields.Many2one("mst.dp.target", "Group Target", required=True, ondelete="cascade", index=True)
    team_id = fields.Many2one("crm.team", "Sales Team", required=True, ondelete="restrict")
    user_id = fields.Many2one("res.users", "Salesperson (Odoo)", required=True, ondelete="restrict")
    amount = fields.Float("Individual Target (Yard)")
    actual = fields.Float("Actual YTD (Delivered)", compute="_compute_actual")

    @api.depends("user_id", "target_id.year")
    def _compute_actual(self):
        res = self.env["mst.dp.perf"]._read_group(
            [("year", "in", self.target_id.mapped("year")), ("user_id", "in", self.user_id.ids)],
            ["year", "user_id"], ["actual:sum"])
        act = {(y, u.id): v for y, u, v in res}
        for r in self:
            r.actual = act.get((r.target_id.year, r.user_id.id), 0.0)
