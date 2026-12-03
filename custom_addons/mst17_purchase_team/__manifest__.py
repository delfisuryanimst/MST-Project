{
    "name": "MST Purchase Team",
    "version": "17.0.1.0.0",
    "summary": "Purchase teams: a vendor tagged with teams is visible only to the members of those teams",
    "category": "Inventory/Purchase",
    "author": "Delf",
    "license": "LGPL-3",
    "depends": ["purchase"],
    "data": [
        "security/ir.model.access.csv",
        "security/purchase_team_security.xml",
        "views/purchase_team_views.xml",
        "views/res_partner_views.xml",
    ],
    "installable": True,
}
