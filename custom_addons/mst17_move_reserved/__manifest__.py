{
    "name": "MST Move Reserved Rolls",
    "version": "17.0.1.0.0",
    "summary": "Move the reserved rolls of a delivery to another bin, they stay reserved for that delivery",
    "description": "Code version of the UI-built Move Reserved Rolls (x_move_reserved), same technical model and field names. "
                   "The group MST Mobile: WMS comes from the Stock Opname module.",
    "category": "Inventory/Inventory",
    "author": "Delf",
    "license": "LGPL-3",
    "depends": ["stock", "mst17_stock_opname"],
    "data": [
        "security/ir.model.access.csv",
        "views/move_reserved_views.xml",
        "data/server_actions.xml",
    ],
    "installable": True,
}
