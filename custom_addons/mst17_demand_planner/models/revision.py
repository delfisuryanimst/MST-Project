from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

from .config import MONTH_FIELDS, check_manager


class DpRevision(models.Model):
    _name = "mst.dp.revision"
    _description = "Demand Planner Demand Revision"
    _order = "id desc"

    name = fields.Char("Reference", readonly=True, copy=False)
    year = fields.Integer("Budget Year", required=True, default=lambda s: fields.Date.today().year)
    user_id = fields.Many2one("res.users", "Salesperson", required=True, ondelete="restrict", default=lambda s: s.env.user)
    budget_id = fields.Many2one("mst.dp.budget", "Master Budget", compute="_compute_budget", store=True, readonly=True)
    reason = fields.Selection([("new_demand", "New Demand"), ("increase", "Increase"), ("decrease", "Decrease"),
                               ("move_month", "Move Month"), ("cancel", "Cancel Demand"), ("other", "Other")])
    description = fields.Text("Explanation")
    state = fields.Selection([("draft", "Draft"), ("submitted", "Submitted"), ("approved", "Approved"), ("rejected", "Rejected")],
                             "Status", default="draft", required=True, copy=False)
    approved_by = fields.Many2one("res.users", "Decided By", readonly=True, copy=False)
    approved_date = fields.Datetime("Decided On", readonly=True, copy=False)
    reject_reason = fields.Char(copy=False)
    line_ids = fields.One2many("mst.dp.revision.line", "revision_id", "Changes", copy=True)
    total = fields.Float("Net Change", compute="_compute_total")

    @api.model_create_multi
    def create(self, vals_list):
        recs = super().create(vals_list)
        for r in recs:
            r.name = "DR/%s/%s" % (r.year, self.env["ir.sequence"].next_by_code("mst.dp.revision"))
        return recs

    @api.depends("year", "user_id")
    def _compute_budget(self):
        for r in self:
            r.budget_id = self.env["mst.dp.budget"].search([("year", "=", r.year), ("user_id", "=", r.user_id.id)], limit=1)

    @api.constrains("year", "user_id")
    def _check_budget(self):
        for r in self.filtered(lambda x: not x.budget_id):
            raise ValidationError("%s has no Master Budget for %s." % (r.user_id.name, r.year))

    @api.depends("line_ids.total")
    def _compute_total(self):
        for r in self:
            r.total = sum(r.line_ids.mapped("total"))

    def action_submit(self):
        for r in self.filtered(lambda x: x.state == "draft"):
            if not r.line_ids:
                raise UserError("Add at least one change line.")
            if not r.reason or not (r.description or "").strip():
                raise UserError("Fill in the Reason and Explanation.")
            r.state = "submitted"

    def action_approve(self):
        check_manager(self.env)
        for r in self.filtered(lambda x: x.state == "submitted"):
            bud = r.budget_id
            for l in r.line_ids:
                bl = bud.line_ids.filtered(lambda x: x.tag_id == l.tag_id and x.product_id == l.product_id)[:1]
                vals = {f: (bl[f] if bl else 0.0) + l[f] for f in MONTH_FIELDS}
                for m, f in enumerate(MONTH_FIELDS, 1):
                    if vals[f] < -0.01:
                        raise UserError("%s x %s would be below 0 in %s." % (l.tag_id.name, l.product_id.name, m))
                if bl:
                    bl.write(vals)
                else:
                    self.env["mst.dp.budget.line"].create(dict(vals, budget_id=bud.id, tag_id=l.tag_id.id, product_id=l.product_id.id))
            bud.write({"target": bud.target + r.total, "note": ("%s\n%s approved: %+.0f yard (%s)" % (
                bud.note or "", r.name, r.total, r.description or "")).strip()})
            r.write({"state": "approved", "approved_by": self.env.uid, "approved_date": fields.Datetime.now()})

    def action_reject(self):
        check_manager(self.env)
        for r in self.filtered(lambda x: x.state == "submitted"):
            if not r.reject_reason:
                raise UserError("Fill in the Reject Reason first.")
            r.write({"state": "rejected", "approved_by": self.env.uid, "approved_date": fields.Datetime.now()})

    def action_draft(self):
        if self.filtered(lambda r: r.state == "approved"):
            raise UserError("An approved revision is already in the Master Budget. Make a new revision to change it back.")
        self.write({"state": "draft", "approved_by": False, "approved_date": False})


class DpRevisionLine(models.Model):
    _name = "mst.dp.revision.line"
    _inherit = "mst.dp.month.mixin"
    _description = "Demand Planner Demand Revision Line"

    revision_id = fields.Many2one("mst.dp.revision", "Demand Revision", required=True, ondelete="cascade", index=True)


class DpPica(models.Model):
    _name = "mst.dp.pica"
    _description = "Demand Planner PICA"
    _order = "id desc"

    name = fields.Char("Reference", readonly=True, copy=False)
    year = fields.Integer(default=lambda s: fields.Date.today().year)
    period = fields.Char("GAP Period")
    user_id = fields.Many2one("res.users", "Salesperson", required=True, ondelete="restrict")
    tag_id = fields.Many2one("res.partner.category", "Customer")
    product_id = fields.Many2one("mst.dp.product.pareto", "Product")
    gap = fields.Float("GAP (Yard)")
    recovery_id = fields.Many2one("mst.dp.recovery", "From GAP Recovery", ondelete="set null")
    problem = fields.Text("Problem Identification")
    root_cause = fields.Text("Root Cause")
    corrective = fields.Text("Corrective Action")
    preventive = fields.Text("Preventive Action")
    result = fields.Text()
    pic_id = fields.Many2one("res.users", "PIC")
    due_date = fields.Date()
    state = fields.Selection([("open", "Open"), ("progress", "In Progress"), ("done", "Done"), ("cancel", "Cancelled")],
                             "Status", default="open", required=True, copy=False)

    @api.model_create_multi
    def create(self, vals_list):
        recs = super().create(vals_list)
        for r in recs:
            r.name = "PICA/%s/%s" % (r.year, self.env["ir.sequence"].next_by_code("mst.dp.pica"))
        return recs

    def action_start(self):
        self.filtered(lambda r: r.state == "open").write({"state": "progress"})

    def action_done(self):
        for r in self:
            if not (r.root_cause or "").strip() or not (r.corrective or "").strip():
                raise UserError("Fill in Root Cause and Corrective Action before Done.")
        self.write({"state": "done"})

    def action_cancel(self):
        check_manager(self.env)
        self.write({"state": "cancel"})

    def action_reopen(self):
        self.write({"state": "open"})
