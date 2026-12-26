from odoo.exceptions import AccessError
from odoo.tests import new_test_user, tagged
from odoo.tests.common import TransactionCase


@tagged('post_install', '-at_install')
class TestApiKeyAdmin(TransactionCase):

    def _make_key(self, user):
        wiz = self.env['res.users.apikeys.description'].with_user(user).create({'name': 'test key'})
        # make_key asks for the password again (check_identity): call the inner part like the wizard does after it
        wiz.check_access_make_key()
        return self.env['res.users.apikeys'].with_user(user)._generate(None, wiz.name)

    def test_01_user_cannot_create_key(self):
        user = new_test_user(self.env, 'apikey_user', groups='base.group_user')
        with self.assertRaisesRegex(AccessError, 'Only administrators'):
            self._make_key(user)

    def test_02_admin_can_create_key(self):
        admin = new_test_user(self.env, 'apikey_admin', groups='base.group_user,base.group_system')
        self.assertTrue(self._make_key(admin))

    def test_03_section_hidden_for_users(self):
        user = new_test_user(self.env, 'apikey_user2', groups='base.group_user')
        admin = new_test_user(self.env, 'apikey_admin2', groups='base.group_user,base.group_system')
        view = self.env.ref('base.view_users_form_simple_modif')
        arch = lambda u: self.env['res.users'].with_user(u).get_views([(view.id, 'form')])['views']['form']['arch']
        self.assertNotIn('api_key_wizard', arch(user))
        self.assertIn('api_key_wizard', arch(admin))
