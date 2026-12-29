{
    "name": "MST Partner Ageing",
    "version": "17.0.1.0.0",
    "summary": "Receivable and payable balances as of a date, split by days overdue, per document and per partner",
    "description": "Code version of the UI-built Partner Ageing (MST) (x_partner_ageing*), same technical model and field names. "
                   "Group Name and Credit Balance come from the Impact credit limit module and stay empty without it.",
    "category": "Accounting/Accounting",
    "author": "Delf",
    "license": "LGPL-3",
    "depends": ["account", "sales_team"],
    "data": [
        "security/ir.model.access.csv",
        "views/partner_ageing_views.xml",
        "views/menus.xml",
    ],
    "installable": True,
}
