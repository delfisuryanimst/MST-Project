from odoo.exceptions import AccessError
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
        self.u1.partner_id.purchase_team_ids = self.t2
        self.assertTrue(self.env["res.partner"].with_user(self.u1).search([("id", "=", self.u1.partner_id.id)]))

    def test_contact_follows_its_company(self):
        contacts = self.env["res.partner"].create([
            {"name": "C of t1", "parent_id": self.v1.id}, {"name": "C of t2", "parent_id": self.v2.id},
            {"name": "C of free", "parent_id": self.free.id}])
        seen = self.env["res.partner"].with_user(self.u1).search([("id", "in", contacts.ids)])
        self.assertEqual(set(seen.mapped("name")), {"C of t1", "C of free"})

    def test_wider_rule_of_another_group_does_not_open_vendors(self):
        group = self.env["res.groups"].create({"name": "All documents", "users": [(4, self.u1.id)]})
        self.env["ir.rule"].create({
            "name": "all partners", "model_id": self.env["ir.model"]._get_id("res.partner"),
            "domain_force": "[(1, '=', 1)]", "groups": [(4, group.id)]})
        self.assertEqual(self._seen(self.u1), self.free | self.v1 | self.v12)

    def test_user_without_purchase_sees_all(self):
        user = self.env["res.users"].create({
            "name": "t_pt_other", "login": "t_pt_other", "groups_id": [(6, 0, self.env.ref("base.group_user").ids)]})
        self.assertEqual(self._seen(user), self.all)

    def test_purchase_order_of_another_team(self):
        Order = self.env["purchase.order"]
        old = Order.create({"partner_id": self.v2.id})
        self.env.flush_all()
        self.env.invalidate_all()
        old_u1 = old.with_user(self.u1)
        self.assertEqual(old_u1.web_read({"partner_id": {"fields": {"display_name": {}}}})[0]["partner_id"]["display_name"], "V t2")
        self.env.invalidate_all()  # the name read for the order stays in cache
        with self.assertRaises(AccessError):
            self.v2.with_user(self.u1).read(["name"])
        # vendor choice on a new order
        found = [vendor_id for vendor_id, _name in self.env["res.partner"].with_user(self.u1).name_search("V t")]
        self.assertIn(self.v1.id, found)
        self.assertNotIn(self.v2.id, found)
        self.assertTrue(Order.with_user(self.u1).create({"partner_id": self.v1.id}))

    def test_new_order_for_another_team_is_refused(self):
        Order = self.env["purchase.order"]
        contact = self.env["res.partner"].create({"name": "C of t2", "parent_id": self.v2.id})
        for vendor in (self.v2, contact):
            with self.assertRaises(AccessError):
                Order.with_user(self.u1).create({"partner_id": vendor.id})
        order = Order.with_user(self.u1).create({"partner_id": self.v1.id})
        with self.assertRaises(AccessError):
            order.write({"partner_id": self.v2.id})
        for vendor in (self.free, self.v12):
            self.assertTrue(Order.with_user(self.u1).create({"partner_id": vendor.id}))

    def test_archived_team_still_restricts(self):
        self.t2.active = False
        self.assertNotIn(self.v2, self._seen(self.u1))
        self.assertIn(self.v2, self._seen(self.u2))
        with self.assertRaises(AccessError):
            self.env["purchase.order"].with_user(self.u1).create({"partner_id": self.v2.id})
        self.assertTrue(self.env["purchase.order"].with_user(self.u2).create({"partner_id": self.v2.id}))

    def test_old_order_editable_manager_and_system_not_restricted(self):
        Order = self.env["purchase.order"]
        old = Order.create({"partner_id": self.v2.id})
        old.with_user(self.u1).write({"notes": "changed"})
        self.assertTrue(Order.with_user(self.mgr).create({"partner_id": self.v2.id}))
        self.assertTrue(Order.with_user(self.u1).sudo().create({"partner_id": self.v2.id}), "scheduler and other sudo flows")
