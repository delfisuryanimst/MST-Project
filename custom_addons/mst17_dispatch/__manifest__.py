{
    "name": "MST Dispatch (Perintah Kirim)",
    "version": "17.0.1.0.0",
    "summary": "Dispatch WH/OUT, WH/RES and WH/RTN: split, add to an existing picking, revert, backorder and SO qty guard",
    "description": "Code version of the UI-built Dispatch on live, same technical field and model names.",
    "category": "Inventory/Inventory",
    "author": "Delf",
    "license": "LGPL-3",
    "depends": ["sale_stock"],
    "data": [
        "security/dispatch_security.xml",
        "security/ir.model.access.csv",
        "views/dispatch_wizard_views.xml",
        "views/stock_picking_views.xml",
    ],
    "installable": True,
}
