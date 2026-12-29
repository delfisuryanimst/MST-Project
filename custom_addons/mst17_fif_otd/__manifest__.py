{
    "name": "MST Report FIF & OTD",
    "version": "17.0.1.0.0",
    "summary": "First-delivery fill rate (FIF) and on-time back orders (OTD) per sales order line",
    "description": "Code version of the UI-built Report FIF & OTD (x_fif_*), same technical model and field names.",
    "category": "Sales/Sales",
    "author": "Delf",
    "license": "LGPL-3",
    "depends": ["sale_stock"],
    "data": [
        "security/security.xml",
        "security/ir.model.access.csv",
        "views/fif_views.xml",
        "views/menus.xml",
    ],
    "installable": True,
}
