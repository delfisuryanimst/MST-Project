from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    """Partial admin returns no longer remove the whole delivery: work out the marks again."""
    api.Environment(cr, SUPERUSER_ID, {})["stock.picking"]._update_delivery_exclusion()
