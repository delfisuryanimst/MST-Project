from odoo import api, fields, models

from .config import PARETO


class DpRisk(models.Model):
    _name = "mst.dp.risk"
    _description = "Demand Planner Risk Profile"
    _order = "id desc"

    name = fields.Char(compute="_compute_name", store=True)
    user_id = fields.Many2one("res.users", "Salesperson", required=True, ondelete="restrict", default=lambda s: s.env.user)
    year = fields.Integer(required=True, default=lambda s: fields.Date.today().year)
    month = fields.Integer("YTD up to Month", required=True, default=12)
    basis = fields.Selection([("actual", "Actual (Delivered)"), ("plan", "Plan (Master Budget YTD)")], default="actual", required=True)
    threshold = fields.Selection([("average", "Matrix Average"), ("fixed", "Fixed (H >= 62%, V >= 22%)")],
                                 "Green Cell Threshold", default="average", required=True)
    h_min = fields.Float("Horizontal Threshold", readonly=True)
    v_min = fields.Float("Vertical Threshold", readonly=True)
    total = fields.Float("Total Qty", readonly=True)
    green_qty = fields.Float("Green Cell Qty", readonly=True)
    concentration = fields.Float("Green Concentration", readonly=True)
    green_count = fields.Integer("Green Cells", readonly=True)
    summary = fields.Text(readonly=True)
    line_ids = fields.One2many("mst.dp.risk.cell", "risk_id", "Cells")

    @api.depends("user_id", "year", "month", "basis")
    def _compute_name(self):
        for r in self:
            r.name = "Profil Risiko %s %s YTD %02d (%s)" % (r.user_id.name or "", r.year or "", r.month or 0, r.basis or "")

    def action_compute(self):
        """H = cell / product total, V = cell / customer total; green = both above the threshold."""
        for r in self:
            res = self.env["mst.dp.perf"]._read_group(
                [("year", "=", r.year), ("user_id", "=", r.user_id.id), ("month", "<=", r.month)],
                ["tag_id", "product_id", "customer_pareto", "product_pareto"], ["%s:sum" % r.basis])
            cell, cp, pp = {}, {}, {}
            for t, p, cpar, ppar, v in res:
                k = (t.id, p.id)
                cell[k] = cell.get(k, 0.0) + v
                cp[t.id], pp[p.id] = cpar, ppar
            cell = {k: v for k, v in cell.items() if v > 0.0001}
            row, col = {}, {}
            for (t, p), v in cell.items():
                row[p] = row.get(p, 0.0) + v
                col[t] = col.get(t, 0.0) + v
            total = sum(cell.values())
            hv = {k: (v / row[k[1]], v / col[k[0]]) for k, v in cell.items()}
            fixed = r.threshold == "fixed"
            if fixed:
                hmin, vmin = 0.62, 0.22
            else:
                hmin = hv and sum(x[0] for x in hv.values()) / len(hv) or 0.0
                vmin = hv and sum(x[1] for x in hv.values()) / len(hv) or 0.0
            green = [k for k, (h, v) in hv.items() if (h >= hmin and v >= vmin if fixed else h > hmin and v > vmin)]
            r.line_ids.unlink()
            self.env["mst.dp.risk.cell"].create([{
                "risk_id": r.id, "tag_id": k[0], "product_id": k[1], "qty": v, "h": hv[k][0], "v": hv[k][1], "green": k in green,
                "customer_pareto": cp.get(k[0]) or "non_pareto", "product_pareto": pp.get(k[1]) or "non_pareto",
            } for k, v in cell.items()])
            gq = sum(cell[k] for k in green)
            gc = self.env["res.partner.category"].browse({k[0] for k in green})
            gp = self.env["mst.dp.product.pareto"].browse({k[1] for k in green})
            lines = ["%s of %s customers: %s" % (len(gc), len(col), ", ".join(gc.mapped("name"))),
                     "  Pareto customers: %s" % (", ".join(c.name for c in gc if cp.get(c.id) == "pareto") or "-"),
                     "%s of %s products: %s" % (len(gp), len(row), ", ".join(gp.mapped("name"))),
                     "  Pareto products: %s" % (", ".join(p.name for p in gp if pp.get(p.id) == "pareto") or "-")]
            r.write({"h_min": hmin, "v_min": vmin, "total": total, "green_qty": gq, "green_count": len(green),
                     "concentration": total and gq / total or 0.0, "summary": "\n".join(lines)})

    def action_open_matrix(self):
        return {"type": "ir.actions.act_window", "name": self[:1].name, "res_model": "mst.dp.risk.cell",
                "view_mode": "pivot,tree", "domain": [("risk_id", "in", self.ids)],
                "context": {"pivot_row_groupby": ["product_id"], "pivot_column_groupby": ["tag_id"], "pivot_measures": ["qty"]}}


class DpRiskCell(models.Model):
    _name = "mst.dp.risk.cell"
    _description = "Demand Planner Risk Profile Cell"
    _order = "green desc, qty desc"

    risk_id = fields.Many2one("mst.dp.risk", "Risk Profile", required=True, ondelete="cascade", index=True)
    tag_id = fields.Many2one("res.partner.category", "Customer")
    product_id = fields.Many2one("mst.dp.product.pareto", "Product")
    qty = fields.Float()
    h = fields.Float("Horizontal")
    v = fields.Float("Vertical")
    green = fields.Boolean("Green Cell")
    customer_pareto = fields.Selection(PARETO)
    product_pareto = fields.Selection(PARETO)
