{
    "name": "MST Check & Fix Secondary Qty on Transfers",
    "version": "17.0.1.0.0",
    "summary": "Find and fix Dispatch transfers whose Secondary Qty no longer matches Demand / Quantity",
    "description": "Code version of the live server actions x_Check / x_Fix Secondary Qty (Transfer). Works with the secondary "
                   "unit module whatever its name (live imp17_secondary_unit, .38 tama_secondary_unit): it checks the fields.",
    "category": "Inventory/Inventory",
    "author": "Delf",
    "license": "LGPL-3",
    "depends": ["mst17_dispatch"],
    "data": ["data/server_actions.xml"],
    "installable": True,
}
