{
    "name": "MST Fill Secondary Unit on PO",
    "version": "17.0.1.0.0",
    "summary": "Action on PO: fill empty Secondary UoM / Secondary Qty on the lines from the product's secondary unit",
    "description": "Code version of the UI server action 'x_Fill Secondary Unit' (.38 dupp 3276). Works with the secondary "
                   "unit module whatever its name (live imp17_secondary_unit, .38 tama_secondary_unit): it checks the fields.",
    "category": "Inventory/Purchase",
    "author": "Delf",
    "license": "LGPL-3",
    "depends": ["purchase"],
    "data": ["data/server_actions.xml"],
    "installable": True,
}
