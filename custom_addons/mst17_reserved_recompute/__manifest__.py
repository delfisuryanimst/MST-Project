{
    "name": "MST Recompute Reserved Quantity",
    "version": "17.0.1.0.0",
    "summary": "Preview, fix and revert quant Reserved that no longer matches the open move lines (reserved minus)",
    "description": "Code version of the UI server actions on .38 (dupp 3266 / 3272 / 3273, reserve 1750 / 1757 / 1758) "
                   "and the log model x_reserved_log. Settings only.",
    "category": "Inventory/Inventory",
    "author": "Delf",
    "license": "LGPL-3",
    "depends": ["stock"],
    "data": [
        "security/ir.model.access.csv",
        "views/reserved_log_views.xml",
        "data/server_actions.xml",
    ],
    "installable": True,
}
