{
    "name": "MST Perintah Kirim",
    "version": "17.0.1.0.0",
    "summary": "Perintah Kirim on sales deliveries: Qty Kirim stays, the rest moves to a delivery that waits for its "
               "order; delivery date changes with reason; backorder on validate only for missing stock",
    "category": "Inventory/Inventory",
    "author": "Delf",
    "license": "LGPL-3",
    "depends": ["sale_stock"],
    "data": [
        "security/delivery_request_security.xml",
        "security/ir.model.access.csv",
        "views/stock_picking_views.xml",
        "views/sale_order_views.xml",
        "wizard/delivery_order_views.xml",
        "wizard/stock_backorder_confirmation_views.xml",
    ],
    "installable": True,
}
