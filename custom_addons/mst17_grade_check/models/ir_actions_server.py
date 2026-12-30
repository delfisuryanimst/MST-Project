from odoo import models


class IrActionsServer(models.Model):
    _inherit = 'ir.actions.server'

    def run(self):
        """Validate in the Action menu of the transfer list: check the grades first. The standard action itself is not changed."""
        validate = self.env.ref('stock.action_validate_picking', raise_if_not_found=False)
        ctx = self.env.context
        if validate and validate in self and ctx.get('active_model') == 'stock.picking':
            ids = ctx.get('active_ids') or [ctx.get('active_id')]
            self.env['stock.picking'].browse(filter(None, ids))._x_check_grades()
        return super().run()
