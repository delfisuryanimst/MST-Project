from odoo import api, fields, models
from odoo.exceptions import UserError

from .config import MONTH_FIELDS, check_manager

PERIODS = [("%02d" % i, "Rolling %s" % n) for i, n in enumerate(
    ["February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"], 2)]


class DpRolling(models.Model):
    _name = "mst.dp.rolling"
    _inherit = "mst.dp.salesperson.mixin"
    _description = "Demand Planner Rolling Forecast"
    _order = "year desc, user_id, period desc, version desc"

    name = fields.Char("Reference", compute="_compute_name", store=True)
    period = fields.Selection(PERIODS, "Rolling Version", required=True)
    version = fields.Integer(readonly=True, copy=False)
    line_ids = fields.One2many("mst.dp.rolling.line", "rolling_id", "Customer & Product Forecast", copy=True)
    recovery_ids = fields.One2many("mst.dp.recovery", "rolling_id", "GAP Recovery")
    total = fields.Float("Forecast Total", compute="_compute_total")

    @api.depends("year", "period", "version", "user_id")
    def _compute_name(self):
        for r in self:
            r.name = "RF/%s/%s/%s-v%s" % (r.year or "", r.user_id.name or "", r.period or "", r.version or 1)

    @api.depends("line_ids.total")
    def _compute_total(self):
        for r in self:
            r.total = sum(r.line_ids.mapped("total"))

    def _fill_team_group(self):
        for r in self.filtered(lambda x: not x.version):
            last = self.search([("id", "!=", r.id), ("year", "=", r.year), ("user_id", "=", r.user_id.id),
                                ("period", "=", r.period)], order="version desc", limit=1)
            r.version = last.version + 1
        return super()._fill_team_group()

    def _check_draft(self):
        if self.filtered(lambda r: r.state != "draft"):
            raise UserError("Only a draft Rolling Forecast can be changed.")

    def _actuals(self, by_month):
        """Actual per (customer, product[, month]) before the rolling month."""
        self.ensure_one()
        groupby = ["tag_id", "product_id"] + (["month"] if by_month else [])
        res = self.env["mst.dp.perf"]._read_group(
            [("year", "=", self.year), ("user_id", "=", self.user_id.id), ("month", "<", int(self.period))],
            groupby, ["actual:sum"])
        return {(t.id, p.id) + tuple(rest[:-1]): rest[-1] for t, p, *rest in res}

    def action_copy_previous(self):
        self._check_draft()
        for r in self:
            prev = self.search([("id", "!=", r.id), ("year", "=", r.year), ("user_id", "=", r.user_id.id),
                                ("period", "<=", r.period)], order="period desc, version desc")
            prev = prev.filtered(lambda x: x.period < r.period or x.version < r.version)[:1]
            src = prev.line_ids or (not prev and r._budget().line_ids)
            if not src:
                raise UserError("No previous Rolling Forecast or Master Budget to copy.")
            act, p0 = r._actuals(True), int(r.period)
            r.line_ids.unlink()
            vals = []
            for l in src:
                v = {"rolling_id": r.id, "tag_id": l.tag_id.id, "product_id": l.product_id.id}
                for m, f in enumerate(MONTH_FIELDS, 1):
                    v[f] = act.get((l.tag_id.id, l.product_id.id, m), 0.0) if m < p0 else l[f]
                vals.append(v)
            self.env["mst.dp.rolling.line"].create(vals)

    def action_allocate_recovery(self):
        self._check_draft()
        for r in self:
            p0 = int(r.period)
            plan = {}
            for l in r._budget().line_ids:
                k = (l.tag_id.id, l.product_id.id)
                plan[k] = plan.get(k, 0.0) + sum(l[f] for f in MONTH_FIELDS[:p0 - 1])
            act = r._actuals(False)
            r.recovery_ids.unlink()
            vals = []
            for k, pv in plan.items():
                gap = act.get(k, 0.0) - pv
                if gap < -0.01:
                    need = round(-gap)
                    half = need if p0 == 12 else int(need / 2)
                    vals.append({"rolling_id": r.id, "tag_id": k[0], "product_id": k[1], "budget_ytd": pv,
                                 "actual_ytd": act.get(k, 0.0), "gap": gap, "rec1": half, "rec2": need - half})
            self.env["mst.dp.recovery"].create(vals)

    def action_submit(self):
        for r in self.filtered(lambda x: x.state == "draft"):
            if not r.line_ids:
                raise UserError("Add lines first, e.g. with Copy Previous Rolling.")
            allowed = {(l.tag_id.id, l.product_id.id) for l in r._budget().line_ids}
            for l in r.line_ids:
                if (l.tag_id.id, l.product_id.id) not in allowed:
                    raise UserError("%s x %s is not in the Master Budget. Use Demand Revision for new demand." % (
                        l.tag_id.name, l.product_id.name))
            r.state = "submitted"


class DpRollingLine(models.Model):
    _name = "mst.dp.rolling.line"
    _inherit = "mst.dp.month.mixin"
    _description = "Demand Planner Rolling Forecast Line"

    rolling_id = fields.Many2one("mst.dp.rolling", "Rolling Forecast", required=True, ondelete="cascade", index=True)


class DpRecovery(models.Model):
    _name = "mst.dp.recovery"
    _description = "Demand Planner GAP Recovery"

    name = fields.Char(compute="_compute_name", store=True)
    rolling_id = fields.Many2one("mst.dp.rolling", "Rolling Forecast", required=True, ondelete="cascade", index=True)
    tag_id = fields.Many2one("res.partner.category", "Customer", required=True, ondelete="restrict")
    product_id = fields.Many2one("mst.dp.product.pareto", "Product", required=True, ondelete="restrict")
    budget_ytd = fields.Float("Budget YTD", readonly=True)
    actual_ytd = fields.Float("Actual YTD", readonly=True)
    gap = fields.Float("GAP", readonly=True)
    rec1 = fields.Float("Recovery Month 1")
    rec2 = fields.Float("Recovery Month 2")
    remaining = fields.Float(compute="_compute_remaining", store=True)
    user_id = fields.Many2one(related="rolling_id.user_id", store=True)
    state = fields.Selection(related="rolling_id.state", string="Status")

    @api.depends("rolling_id.name", "tag_id", "product_id")
    def _compute_name(self):
        for r in self:
            r.name = "%s: %s x %s" % (r.rolling_id.name or "", r.tag_id.name or "", r.product_id.name or "")

    @api.depends("gap", "rec1", "rec2")
    def _compute_remaining(self):
        for r in self:
            r.remaining = r.gap + r.rec1 + r.rec2

    def action_create_pica(self):
        check_manager(self.env)
        Pica = self.env["mst.dp.pica"]
        done = set(Pica.search([("recovery_id", "in", self.ids)]).recovery_id.ids)
        new = Pica.create([{
            "year": r.rolling_id.year, "period": "YTD before %s" % r.rolling_id.name, "user_id": r.rolling_id.user_id.id,
            "tag_id": r.tag_id.id, "product_id": r.product_id.id, "gap": r.gap, "recovery_id": r.id,
            "pic_id": r.rolling_id.user_id.id,
            "problem": "Actual %.0f vs Budget %.0f yard (GAP %.0f)." % (r.actual_ytd, r.budget_ytd, r.gap),
        } for r in self if r.gap < 0 and r.id not in done])
        if not new:
            raise UserError("No new PICA: the selected lines have no negative GAP or already have a PICA.")
        return {"type": "ir.actions.act_window", "name": "PICA", "res_model": "mst.dp.pica",
                "view_mode": "tree,form", "domain": [("id", "in", new.ids)]}
