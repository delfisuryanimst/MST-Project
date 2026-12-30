from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    """The scope is now a setting of the operation type: tick the Receipts of the main warehouse."""
    api.Environment(cr, SUPERUSER_ID, {})["stock.picking.type"]._set_default_receipt_monitor()
