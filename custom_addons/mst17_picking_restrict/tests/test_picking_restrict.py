from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestPickingRestrict(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        stock_user = cls.env.ref("stock.group_stock_manager")
        no_group = cls.env.ref("mst17_picking_restrict.group_no_delete_duplicate")
        allow_group = cls.env.ref("mst17_picking_restrict.group_allow_delete_duplicate")

        def user(login, groups):
            return cls.env["res.users"].create({
                "name": login, "login": login, "groups_id": [(6, 0, (stock_user | groups).ids)]})

        cls.ppic = user("t_ppic", no_group)
        cls.excepted = user("t_ppic_allowed", no_group | allow_group)
        cls.normal = user("t_normal", cls.env["res.groups"])
        wh = cls.env["stock.warehouse"].search([("company_id", "=", cls.env.company.id)], limit=1)
        cls.picking_type = wh.int_type_id

    def _picking(self):
        return self.env["stock.picking"].create({
            "picking_type_id": self.picking_type.id,
            "location_id": self.picking_type.default_location_src_id.id,
            "location_dest_id": self.picking_type.default_location_dest_id.id,
        })

    def _root_attrs(self, user, view_type):
        arch = self.env["stock.picking"].with_user(user).get_view(view_type=view_type)["arch"]
        root = arch[:arch.index(">")]
        return 'delete="0"' in root, 'duplicate="0"' in root

    def test_ppic_buttons_hidden(self):
        for view_type in ("form", "tree"):
            self.assertEqual(self._root_attrs(self.ppic, view_type), (True, True), view_type)

    def test_other_users_keep_buttons(self):
        for user in (self.excepted, self.normal):
            for view_type in ("form", "tree"):
                self.assertEqual(self._root_attrs(user, view_type), (False, False), (user.login, view_type))

    def test_ppic_cannot_delete(self):
        picking = self._picking()
        with self.assertRaises(UserError):
            picking.with_user(self.ppic).unlink()
        self.assertTrue(picking.exists())

    def test_other_users_can_delete(self):
        for user in (self.excepted, self.normal):
            picking = self._picking()
            picking.with_user(user).unlink()
            self.assertFalse(picking.exists())

    def test_ppic_copy_still_works_in_code(self):
        # Dispatch / Return use copy(): only the button is hidden.
        self.assertTrue(self._picking().with_user(self.ppic).copy())
