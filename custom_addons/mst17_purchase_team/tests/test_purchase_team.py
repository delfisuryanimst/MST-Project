from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestPurchaseTeam(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        pu = cls.env.ref("purchase.group_purchase_user")
        pm = cls.env.ref("purchase.group_purchase_manager")

        def user(login, group):
            return cls.env["res.users"].create({
                "name": login, "login": login, "groups_id": [(6, 0, group.ids)]})

        cls.u1, cls.u2 = user("t_pt_u1", pu), user("t_pt_u2", pu)
        cls.mgr = user("t_pt_mgr", pm)
        Team = cls.env["mst.purchase.team"]
        cls.t1 = Team.create({"name": "T1", "user_ids": [(4, cls.u1.id)]})
        cls.t2 = Team.create({"name": "T2", "user_ids": [(4, cls.u2.id)]})
        Partner = cls.env["res.partner"]
        cls.free = Partner.create({"name": "V free"})
        cls.v1 = Partner.create({"name": "V t1", "purchase_team_ids": [(4, cls.t1.id)]})
        cls.v12 = Partner.create({"name": "V t1+t2", "purchase_team_ids": [(6, 0, (cls.t1 | cls.t2).ids)]})
        cls.v2 = Partner.create({"name": "V t2", "purchase_team_ids": [(4, cls.t2.id)]})
        cls.all = cls.free | cls.v1 | cls.v12 | cls.v2

    def _seen(self, user):
        return self.env["res.partner"].with_user(user).search([("id", "in", self.all.ids)])

    def test_member_sees_own_teams_and_free(self):
        self.assertEqual(self._seen(self.u1), self.free | self.v1 | self.v12)
        self.assertEqual(self._seen(self.u2), self.free | self.v12 | self.v2)

    def test_manager_sees_all(self):
        self.assertEqual(self._seen(self.mgr), self.all)

    def test_user_keeps_own_partner(self):
        self.t1.user_ids = False
        self.u1.partner_id.purchase_team_ids = self.t2
        self.assertIn(self.u1.partner_id, self.u1.partner_id.with_user(self.u1).exists())
