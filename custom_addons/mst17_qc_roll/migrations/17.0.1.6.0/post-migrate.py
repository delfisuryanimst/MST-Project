from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    """Rolls that already wait for QC: read Lot Warna, No. Pcs and PO from the old lot name."""
    env = api.Environment(cr, SUPERUSER_ID, {})
    env["mst.qc.inspection"].search([("result_state", "=", "draft")]).lot_id._mst_fill_old_data()
