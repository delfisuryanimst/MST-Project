from odoo import api, fields, models, tools


class MstQcDifferenceReport(models.Model):
    """FDD R-15: QC qty difference per vendor / product / month, one row per validated roll."""

    _name = "mst.qc.difference.report"
    _description = "QC Qty Difference Report"
    _auto = False
    _order = "date desc"

    inspection_id = fields.Many2one("mst.qc.inspection", string="Roll Inspection", readonly=True)
    date = fields.Date(readonly=True)
    partner_id = fields.Many2one("res.partner", string="Vendor", readonly=True)
    product_id = fields.Many2one("product.product", readonly=True)
    lot_id = fields.Many2one("stock.lot", string="Roll", readonly=True)
    company_id = fields.Many2one("res.company", readonly=True)
    qty_test = fields.Float(string="Qty Tested", digits=(16, 2), readonly=True)
    qty_result = fields.Float(digits=(16, 2), readonly=True)
    qty_down = fields.Float(digits=(16, 2), readonly=True)
    qty_scrap = fields.Float(digits=(16, 2), readonly=True)
    qty_diff = fields.Float(string="Qty Difference", digits=(16, 2), readonly=True)
    diff_pct = fields.Float(string="Difference %", digits=(16, 2), readonly=True, group_operator=False)

    def init(self):
        tools.drop_view_if_exists(self.env.cr, self._table)
        self.env.cr.execute("""
            CREATE VIEW %s AS (
                SELECT i.id, i.id AS inspection_id, i.validated_date::date AS date,
                       COALESCE(c.partner_id, p.partner_id) AS partner_id, i.product_id, i.lot_id, i.company_id,
                       i.qty_before AS qty_test, k.kept AS qty_result,
                       COALESCE(i.qty_down, 0) AS qty_down, COALESCE(i.qty_scrap, 0) AS qty_scrap,
                       i.qty_before - k.kept - COALESCE(i.qty_down, 0) - COALESCE(i.qty_scrap, 0) AS qty_diff,
                       CASE WHEN i.qty_before > 0
                            THEN (i.qty_before - k.kept - COALESCE(i.qty_down, 0) - COALESCE(i.qty_scrap, 0))
                                 / i.qty_before * 100
                            ELSE 0 END AS diff_pct
                  FROM mst_qc_inspection i
                  JOIN stock_picking p ON p.id = i.picking_id
             LEFT JOIN qc_check c ON c.id = i.check_id
                 CROSS JOIN LATERAL (
                       SELECT COALESCE((SELECT SUM(qty) FROM mst_qc_piece WHERE inspection_id = i.id),
                                       COALESCE(i.qty_result, 0)) AS kept) k
                 WHERE i.result_state = 'validated'
            )""" % self._table)

    @api.model
    def read_group(self, domain, fields, groupby, offset=0, limit=None, orderby=False, lazy=True):
        """Difference % of a group = its total difference / its total tested qty (not an average)."""
        names = {f.split(":")[0] for f in fields}
        if "diff_pct" in names:
            fields = [f for f in fields if f.split(":")[0] != "diff_pct"]
            fields += [f"{name}:sum" for name in ("qty_test", "qty_diff") if name not in names]
        rows = super().read_group(domain, fields, groupby, offset=offset, limit=limit, orderby=orderby, lazy=lazy)
        if "diff_pct" in names:
            for row in rows:
                row["diff_pct"] = row["qty_diff"] / row["qty_test"] * 100 if row.get("qty_test") else 0.0
        return rows
