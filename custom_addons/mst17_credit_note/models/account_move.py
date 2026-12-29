import re

from markupsafe import Markup

from odoo import models

EMPTY_PARAGRAPH = re.compile(r'<p[^>]*>(?:\s|&nbsp;|\xa0|<br\s*/?>)*</p>')


class AccountMove(models.Model):
    _inherit = 'account.move'

    def _x_print_narration(self):
        """Terms and conditions without empty paragraphs, so the text starts next to its label."""
        self.ensure_one()
        return Markup(EMPTY_PARAGRAPH.sub('', self.narration or '').strip())
