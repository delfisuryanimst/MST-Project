{
    "name": "MST Free Stock on Quotations",
    "version": "17.0.1.0.0",
    "summary": "Free Stock in the Availability popup of quotation lines: same number as the Forecasted report",
    "category": "Sales/Sales",
    "author": "Delf",
    "license": "LGPL-3",
    "depends": ["sale_stock"],
    "data": ["views/sale_order_views.xml"],
    "assets": {"web.assets_backend": ["mst17_free_stock/static/src/qty_at_date_popover.xml"]},
    "installable": True,
}
