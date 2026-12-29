{
    "name": "MST Rack Tidy-up",
    "version": "17.0.1.1.0",
    "summary": "Compare the MST Mobile rack scans with the Odoo stock per bin, and fix the differences",
    "description": "Code version of the UI-built Rack Tidy-up (x_rapi_*), same technical model and field names. "
                   "Refresh only reads stock; rolls are moved only with the two Move buttons.",
    "category": "Inventory/Inventory",
    "author": "Delf",
    "license": "LGPL-3",
    "depends": ["mst17_stock_opname"],
    "data": [
        "security/ir.model.access.csv",
        "views/rack_bin_views.xml",
        "views/rack_line_views.xml",
        "views/rack_session_views.xml",
        "views/rack_load_views.xml",
        "views/menus.xml",
        "data/server_actions.xml",
        "data/config_cron.xml",
    ],
    "installable": True,
}
