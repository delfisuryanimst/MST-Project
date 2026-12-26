import datetime
import logging

from odoo import api, fields, models

from .config import PARETO, check_manager

_logger = logging.getLogger(__name__)


class DpPerf(models.Model):
    _name = "mst.dp.perf"
    _description = "Demand Planner Performance"
    _order = "date, user_id"

    year = fields.Integer(index=True)
    month = fields.Integer("Month No.")
    date = fields.Date("Month")
    user_id = fields.Many2one("res.users", "Salesperson", index=True)
    group_id = fields.Many2one("mst.dp.group", "Demand Planner Group")
    tag_id = fields.Many2one("res.partner.category", "Customer")
    product_id = fields.Many2one("mst.dp.product.pareto", "Product")
    plan = fields.Float()
    actual = fields.Float()
    gap = fields.Float("GAP")
    plan_rolling = fields.Float("Plan (Rolling)")
    gap_rolling = fields.Float("GAP vs Rolling")
    rolling_ref = fields.Char("Rolling Version Used")
    planned = fields.Boolean("Planned Product")
    customer_pareto = fields.Selection(PARETO)
    product_pareto = fields.Selection(PARETO)

    def action_refresh_actual(self):
        check_manager(self.env)
        msg = self.sudo()._refresh(self.env.context.get("dp_year"))
        return {"type": "ir.actions.client", "tag": "display_notification",
                "params": {"title": "Demand Planner", "message": msg, "type": "success", "sticky": False}}

    @api.model
    def _cron_refresh(self):
        self._refresh()

    @api.model
    def _refresh(self, year=None):
        """Rebuild one year: Plan from approved Master Budgets, Plan (Rolling) from approved Rolling Forecasts,
        Actual = delivered yards (DO out only, returns not deducted, same as the Excel report)."""
        year = int(year or fields.Date.today().year)
        team_group = {t.id: g for g in self.env["mst.dp.group"].search([]) for t in g.team_ids}
        Pareto = self.env["mst.dp.product.pareto"].with_context(active_test=False)
        CustPareto = self.env["mst.dp.customer.pareto"].with_context(active_test=False)
        ppar = {(p.group_id.id, p.name.strip().lower()): p for p in Pareto.search([("year", "=", year)])}
        cpar = {(c.user_id.id, c.tag_id.id): c for c in CustPareto.search([("year", "=", year)])}
        data = {}

        def add(key, i, v):
            data.setdefault(key, [0.0, 0.0, 0.0])[i] += v

        planned = set()
        for b in self.env["mst.dp.budget"].search([("year", "=", year), ("state", "=", "approved")]):
            for ln in b.line_ids:
                planned.add((b.user_id.id, ln.tag_id.id, ln.product_id.id))
                for m in range(1, 13):
                    if ln["m%02d" % m]:
                        add((m, b.user_id.id, b.group_id.id, ln.tag_id.id, ln.product_id.id), 0, ln["m%02d" % m])
        roll_ref = self._add_rolling(year, add)
        for key, val in data.items():
            if (key[1], key[0]) not in roll_ref:
                val[2] = val[0]
        skipped = self._add_actual(year, team_group, ppar, cpar, add)

        prod_class = {p.id: p.pareto_class for p in ppar.values()}
        rows = [{
            "year": year, "month": m, "date": datetime.date(year, m, 1), "user_id": uid, "group_id": gid,
            "tag_id": tid or False, "product_id": pid or False, "plan": val[0], "actual": val[1], "gap": val[1] - val[0],
            "plan_rolling": val[2], "gap_rolling": val[1] - val[2], "rolling_ref": roll_ref.get((uid, m), "Master Budget"),
            "planned": (uid, tid, pid) in planned,
            "customer_pareto": cpar[(uid, tid)].pareto_class if (uid, tid) in cpar else "non_pareto",
            "product_pareto": prod_class.get(pid, "non_pareto"),
        } for (m, uid, gid, tid, pid), val in data.items()]
        self.search([("year", "=", year)]).unlink()
        self.create(rows)
        self._write_contribution(data, ppar, cpar)
        msg = "Year %s: %s rows. Skipped: %s other unit, %s excluded, %s outside groups." % (
            year, len(rows), skipped["uom"], skipped["excluded"], skipped["no_group"])
        _logger.info("Demand Planner refresh: %s", msg)
        return msg

    def _add_rolling(self, year, add):
        """MTD plan: latest approved Rolling Forecast for the month (+ GAP recovery)."""
        rolls = {}
        for rf in self.env["mst.dp.rolling"].search([("year", "=", year), ("state", "=", "approved")], order="period, version"):
            rolls.setdefault(rf.user_id.id, []).append(rf)
        roll_ref = {}
        for uid, lst in rolls.items():
            for m in range(1, 13):
                cur = ([rf for rf in lst if int(rf.period) <= m] or [False])[-1]
                if not cur:
                    continue
                roll_ref[(uid, m)] = cur.name
                p0 = int(cur.period)
                for ln in cur.line_ids:
                    if ln["m%02d" % m]:
                        add((m, uid, cur.group_id.id, ln.tag_id.id, ln.product_id.id), 2, ln["m%02d" % m])
                for rc in cur.recovery_ids:
                    v = (rc.rec1 if m == p0 else 0.0) + (rc.rec2 if m == p0 + 1 else 0.0)
                    if v:
                        add((m, uid, cur.group_id.id, rc.tag_id.id, rc.product_id.id), 2, v)
        return roll_ref

    def _add_actual(self, year, team_group, ppar, cpar, add):
        Uom = self.env["uom.uom"]
        yard = Uom.search([("name", "in", ["y", "yd", "Yds"])], limit=1)
        kg = Uom.search([("name", "=", "kg")], limit=1)
        excl = self.env["mst.dp.exclusion"].search([])
        maps = {}
        for mp in self.env["mst.dp.product.map"].search([]):
            maps.setdefault((mp.tag_id.id, mp.group_id.id), []).append(mp)
        skipped = {"uom": 0, "excluded": 0, "no_group": 0}
        res = self.env["stock.move"]._read_group(
            [("state", "=", "done"), ("date", ">=", "%s-01-01" % year), ("date", "<", "%s-01-01" % (year + 1)),
             ("location_dest_id.usage", "=", "customer"), ("picking_id.sale_id.team_id", "in", list(team_group))],
            groupby=["picking_id", "product_id", "product_uom", "date:month"], aggregates=["quantity:sum"])
        for picking, product, uom, month, qty in res:
            so = picking.sale_id
            user, grp = so.user_id, team_group.get(so.team_id.id)
            if not grp or not user:
                skipped["no_group"] += 1
                continue
            ctags, ptags = so.partner_id.commercial_partner_id.category_id, product.product_tag_ids
            if self._excluded(excl, user, ctags, ptags, (picking.note or "").lower()):
                skipped["excluded"] += 1
                continue
            q = self._to_yard(product, uom, qty, yard, kg)
            if not q:
                skipped["uom"] += 1
                continue
            md = datetime.date(month.year, month.month, 1)
            name = next((mp.name for t in ptags for mp in maps.get((t.id, grp.id), [])
                         if (not mp.date_from or mp.date_from <= md) and (not mp.date_to or mp.date_to >= md)),
                        ptags[:1].name or "(No Product Tag)").strip()
            pk = (grp.id, name.lower())
            if pk not in ppar:
                ppar[pk] = self.env["mst.dp.product.pareto"].create({
                    "year": year, "group_id": grp.id, "name": name, "sequence": 9999, "pareto_class": "non_pareto"})
            tag = next((t for t in ctags if (user.id, t.id) in cpar), ctags[:1])
            if tag and (user.id, tag.id) not in cpar:
                cpar[(user.id, tag.id)] = self.env["mst.dp.customer.pareto"].create({
                    "year": year, "user_id": user.id, "tag_id": tag.id, "sequence": 9999, "pareto_class": "non_pareto"})
            add((month.month, user.id, grp.id, tag.id, ppar[pk].id), 1, q)
        return skipped

    @staticmethod
    def _excluded(excl, user, ctags, ptags, note):
        cnames, pnames = [t.name.lower() for t in ctags], [t.name.lower() for t in ptags]
        for e in excl:
            if e.user_id and e.user_id != user:
                continue
            v = (e.value or "").strip().lower()
            if (e.rule_type == "customer_tag" and v in cnames) or (e.rule_type == "picking_note" and v in note) \
                    or (e.rule_type == "product_tag" and v in pnames):
                return True
        return False

    @staticmethod
    def _to_yard(product, uom, qty, yard, kg):
        if uom.category_id == yard.category_id:
            return uom._compute_quantity(qty, yard, round=False)
        if uom.category_id != kg.category_id:
            return 0.0
        # like the Excel report: gsm and width from the product name "Name;gsm;width;...", width range = average
        parts = (product.name or "").split(";")
        if len(parts) < 3:
            return 0.0
        gsm, wtxt = parts[1].strip(), parts[2].upper()
        nums = [x.strip() for x in wtxt.replace("CM", "").replace('"', "").replace("/", "-").split("-")]
        nums = [float(x) for x in nums if x.replace(".", "", 1).isdigit()]
        if not (gsm.replace(".", "", 1).isdigit() and float(gsm) and nums):
            return 0.0
        width_m = sum(nums) / len(nums) * (0.01 if "CM" in wtxt else 0.0254)
        return uom._compute_quantity(qty, kg, round=False) * 1000.0 / (float(gsm) * width_m) / 0.9144

    @staticmethod
    def _write_contribution(data, ppar, cpar):
        ua, pa = {}, {}
        for (m, uid, gid, tid, pid), val in data.items():
            ua[(uid, tid)] = ua.get((uid, tid), 0.0) + val[1]
            pa[pid] = pa.get(pid, 0.0) + val[1]
        utot, gtot = {}, {}
        for (u, t), v in ua.items():
            utot[u] = utot.get(u, 0.0) + v
        for p in ppar.values():
            gtot[p.group_id.id] = gtot.get(p.group_id.id, 0.0) + pa.get(p.id, 0.0)
        for (u, t), c in cpar.items():
            v = ua.get((u, t), 0.0)
            c.write({"actual": v, "contribution": utot.get(u) and v / utot[u] or 0.0})
        for p in ppar.values():
            v = pa.get(p.id, 0.0)
            g = gtot.get(p.group_id.id)
            p.write({"actual": v, "contribution": g and v / g or 0.0})
