{
    "name": "MST Price Index",
    "version": "17.0.1.0.0",
    "summary": "Purchase and makloon prices of a period against the 2025 base price, per category and month",
    "description": "Code version of the UI-built Price Index (x_pi_*), same technical model and field names. "
                   "Base prices, kg conversion and exclusions are company data: import them, they are not in this module. "
                   "Makloon lines need the subcontracting.fee model (Impact subcon module) and are skipped without it.",
    "category": "Inventory/Purchase",
    "author": "Delf",
    "license": "LGPL-3",
    "depends": ["purchase_stock"],
    "data": [
        "security/security.xml",
        "security/ir.model.access.csv",
        "views/price_index_views.xml",
        "views/config_views.xml",
        "views/menus.xml",
    ],
    "installable": True,
}
