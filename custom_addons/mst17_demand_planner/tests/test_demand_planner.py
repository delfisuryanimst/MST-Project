from odoo import fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import TransactionCase, tagged
from odoo.tools import mute_logger
from psycopg2 import IntegrityError


@tagged("post_install", "-at_install")
class TestDemandPlanner(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.year = fields.Date.today().year
        cls.month = fields.Date.today().month

        def user(login, group):
            return env["res.users"].create({"name": login, "login": login, "groups_id": [(6, 0, [env.ref(group).id])]})

        cls.sales = user("t_dp_sales", "sales_team.group_sale_salesman")
        cls.sales2 = user("t_dp_sales2", "sales_team.group_sale_salesman")
        cls.mgr = user("t_dp_mgr", "sales_team.group_sale_manager")
        cls.team = env["crm.team"].create({"name": "T DP Team", "member_ids": [(6, 0, (cls.sales | cls.sales2).ids)]})
        cls.group = env["mst.dp.group"].create({"name": "T Group", "code": "T-DP", "team_ids": [(6, 0, cls.team.ids)]})
        cls.ctag = env["res.partner.category"].create({"name": "T Brand"})
        cls.ctag2 = env["res.partner.category"].create({"name": "T Brand 2"})
        cls.partner = env["res.partner"].create({"name": "T Customer", "category_id": [(6, 0, cls.ctag.ids)]})
        cls.ptag = env["product.tag"].create({"name": "T Denim Tag"})
        env["mst.dp.product.map"].create({"group_id": cls.group.id, "tag_id": cls.ptag.id, "name": "Denim"})
        cls.denim = env["mst.dp.product.pareto"].create({"year": cls.year, "group_id": cls.group.id, "name": "Denim"})
        cls.twill = env["mst.dp.product.pareto"].create({"year": cls.year, "group_id": cls.group.id, "name": "Twill"})
        Product = env["product.product"]
        cls.p_yard = Product.create({"name": "T Denim", "type": "consu", "uom_id": env.ref("uom.product_uom_yard").id,
                                     "uom_po_id": env.ref("uom.product_uom_yard").id, "product_tag_ids": [(6, 0, cls.ptag.ids)]})
        cls.p_kg = Product.create({"name": "T Kain;200;150 CM;x", "type": "consu", "uom_id": env.ref("uom.product_uom_kgm").id,
                                   "uom_po_id": env.ref("uom.product_uom_kgm").id, "product_tag_ids": [(6, 0, cls.ptag.ids)]})

    def _deliver(self, lines, note=None):
        so = self.env["sale.order"].create({
            "partner_id": self.partner.id, "user_id": self.sales.id, "team_id": self.team.id,
            "order_line": [(0, 0, {"product_id": p.id, "product_uom_qty": q}) for p, q in lines]})
        so.action_confirm()
        pick = so.picking_ids
        if note:
            pick.note = note
        for m in pick.move_ids:
            m.write({"quantity": m.product_uom_qty, "picked": True})
        pick.button_validate()
        self.assertEqual(pick.state, "done")

    def _budget(self, user=None, m=100.0, state="approved"):
        user = user or self.sales
        vals = {"m%02d" % i: m for i in range(1, 13)}
        return self.env["mst.dp.budget"].create({
            "year": self.year, "user_id": user.id, "target": m * 12, "state": state,
            "line_ids": [(0, 0, dict(vals, tag_id=self.ctag.id, product_id=self.denim.id))]})

    def _perf(self, **dom):
        return self.env["mst.dp.perf"].search([("year", "=", self.year)] + [(k, "=", v) for k, v in dom.items()])

    def test_01_group_one_team(self):
        with self.assertRaises(ValidationError):
            self.env["mst.dp.group"].create({"name": "T2", "code": "T2", "team_ids": [(6, 0, self.team.ids)]})

    def test_02_actual_yard_kg_and_exclusion(self):
        self._deliver([(self.p_yard, 100), (self.p_kg, 10)])
        self._deliver([(self.p_yard, 50)], note="<p>Retur Admin WH/OUT</p>")
        self.env["mst.dp.exclusion"].create({"rule_type": "picking_note", "value": "Retur Admin"})
        msg = self.env["mst.dp.perf"]._refresh(self.year)
        rows = self._perf(user_id=self.sales.id, month=self.month)
        # 10 kg of 200 gsm x 150 cm = 10000 / (200 * 1.5) / 0.9144 yard
        self.assertAlmostEqual(sum(rows.mapped("actual")), 100 + 10000 / 300 / 0.9144, places=2)
        self.assertEqual(rows.tag_id, self.ctag)
        self.assertEqual(rows.product_id, self.denim)
        self.assertIn("1 excluded", msg)
        cp = self.env["mst.dp.customer.pareto"].search([("user_id", "=", self.sales.id), ("tag_id", "=", self.ctag.id)])
        self.assertAlmostEqual(cp.contribution, 1.0)

    def test_03_budget_submit_approve(self):
        bud = self._budget(state="draft")
        self.assertEqual(bud.team_id, self.team)
        self.assertEqual(bud.group_id, self.group)
        bud.target = 1300
        with self.assertRaises(UserError):
            bud.with_user(self.sales).action_submit()
        bud.target = 1200
        bud.with_user(self.sales).action_submit()
        with self.assertRaises(UserError):
            bud.with_user(self.sales).action_approve()
        bud.with_user(self.mgr).action_approve()
        self.assertEqual(bud.state, "approved")
        with self.assertRaises(IntegrityError), mute_logger("odoo.sql_db"), self.cr.savepoint():
            self._budget(state="draft")
        self.env["mst.dp.perf"]._refresh(self.year)
        self.assertAlmostEqual(sum(self._perf(user_id=self.sales.id).mapped("plan")), 1200)
        self.assertFalse(self.env["mst.dp.budget"].with_user(self.sales2).search([("id", "=", bud.id)]))

    def test_04_target_lock_pushes_budget(self):
        t = self.env["mst.dp.target"].create({"year": self.year, "group_id": self.group.id, "amount": 1000})
        t.with_user(self.mgr).action_load()
        self.assertEqual(len(t.user_line_ids), 2)
        t.team_line_ids.amount = 1000
        t.user_line_ids[0].amount = 600
        with self.assertRaises(UserError):
            t.with_user(self.mgr).action_lock()
        t.user_line_ids[1].amount = 400
        t.with_user(self.mgr).action_lock()
        self.assertEqual(t.state, "locked")
        budgets = self.env["mst.dp.budget"].search([("year", "=", self.year), ("user_id", "in", (self.sales | self.sales2).ids)])
        self.assertEqual(sorted(budgets.mapped("target")), [400, 600])

    def test_05_rolling_copy_recovery_submit(self):
        self._budget()
        self._deliver([(self.p_yard, 30)])
        self.env["mst.dp.perf"]._refresh(self.year)
        period = "%02d" % max(self.month, 2)
        rf = self.env["mst.dp.rolling"].create({"year": self.year, "user_id": self.sales.id, "period": period})
        self.assertEqual(rf.version, 1)
        self.assertEqual(rf.group_id, self.group)
        rf.action_copy_previous()
        p0 = int(period)
        self.assertEqual(rf.line_ids.m12, 100)
        self.assertEqual(rf.line_ids.m01, 30 if self.month == 1 else 0)
        rf.action_allocate_recovery()
        need = round(100 * (p0 - 1) - (30 if self.month < p0 else 0))
        self.assertEqual(rf.recovery_ids.rec1 + rf.recovery_ids.rec2, need)
        self.assertEqual(rf.recovery_ids.remaining, rf.recovery_ids.gap + need)
        rf2 = self.env["mst.dp.rolling"].create({"year": self.year, "user_id": self.sales.id, "period": period})
        self.assertEqual(rf2.version, 2)
        rf.line_ids.create({"rolling_id": rf.id, "tag_id": self.ctag2.id, "product_id": self.twill.id, "m12": 10})
        with self.assertRaises(UserError):
            rf.action_submit()
        rf.line_ids.filtered(lambda l: l.tag_id == self.ctag2).unlink()
        rf.action_submit()
        rf.with_user(self.mgr).action_approve()
        self.env["mst.dp.perf"]._refresh(self.year)
        row = self._perf(user_id=self.sales.id, month=p0)
        self.assertEqual(set(row.mapped("rolling_ref")), {rf.name})
        pica = rf.recovery_ids.with_user(self.mgr).action_create_pica()
        pica = self.env["mst.dp.pica"].search(pica["domain"])
        self.assertEqual(pica.gap, rf.recovery_ids.gap)
        pica.action_start()
        with self.assertRaises(UserError):
            pica.action_done()
        pica.write({"root_cause": "x", "corrective": "y"})
        pica.action_done()
        self.assertEqual(pica.state, "done")

    def test_06_revision(self):
        with self.assertRaises(ValidationError):
            self.env["mst.dp.revision"].create({"year": self.year, "user_id": self.sales.id})
        bud = self._budget()
        rev = self.env["mst.dp.revision"].create({
            "year": self.year, "user_id": self.sales.id, "reason": "new_demand", "description": "New order",
            "line_ids": [(0, 0, {"tag_id": self.ctag2.id, "product_id": self.twill.id, "m12": 500}),
                         (0, 0, {"tag_id": self.ctag.id, "product_id": self.denim.id, "m11": -50})]})
        self.assertEqual(rev.budget_id, bud)
        self.assertTrue(rev.name.startswith("DR/%s/" % self.year))
        rev.action_submit()
        rev.with_user(self.mgr).action_approve()
        self.assertEqual(bud.target, 1200 + 450)
        self.assertEqual(len(bud.line_ids), 2)
        self.assertEqual(bud.line_ids.filtered(lambda l: l.tag_id == self.ctag).m11, 50)
        with self.assertRaises(UserError):
            rev.action_draft()

    def test_07_risk_profile(self):
        bud = self._budget()
        bud.line_ids.create({"budget_id": bud.id, "tag_id": self.ctag2.id, "product_id": self.twill.id, "m01": 900})
        self.env["mst.dp.perf"]._refresh(self.year)
        risk = self.env["mst.dp.risk"].create({"user_id": self.sales.id, "year": self.year, "month": 12, "basis": "plan"})
        risk.action_compute()
        self.assertEqual(len(risk.line_ids), 2)
        self.assertAlmostEqual(risk.total, 2100)
        self.assertEqual(risk.green_count, 0)
        risk.threshold = "fixed"
        risk.action_compute()
        self.assertEqual(risk.green_count, 2)
        self.assertAlmostEqual(risk.concentration, 1.0)

    def test_08_salesman_access(self):
        with self.assertRaises(UserError):
            self.env["mst.dp.perf"].with_user(self.sales).action_refresh_actual()
        with self.assertRaises(AccessError):
            self.env["mst.dp.group"].with_user(self.sales).create({"name": "X", "code": "X"})
