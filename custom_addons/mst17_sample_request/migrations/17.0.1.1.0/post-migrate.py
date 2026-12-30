from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    """Qty (y) no longer contains kg: compute the stored totals again."""
    env = api.Environment(cr, SUPERUSER_ID, {})
    requests = env["mst.sample.request"].search([])
    env.add_to_compute(requests._fields["qty_total"], requests)
    requests.flush_recordset()
