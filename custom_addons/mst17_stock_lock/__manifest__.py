{
    "name": "MST Lock (On Hand & Counted Qty)",
    "version": "17.0.1.0.0",
    "summary": "On Hand Quantity is read-only in the stock list; Counted Quantity and Set/Clear only for "
               "Physical Inventory Counter",
    "description": "Code version of the UI change on live 11 Dec 2026 (group 133, views 3513 / 3514). "
                   "Apply stays with Inventory / Administrator (standard).",
    "category": "Inventory/Inventory",
    "author": "Delf",
    "license": "LGPL-3",
    "depends": ["stock"],
    "data": [
        "security/stock_lock_security.xml",
        "views/stock_quant_views.xml",
    ],
    "installable": True,
}
