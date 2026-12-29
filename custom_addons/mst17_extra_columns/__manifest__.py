{
    "name": "MST Extra Columns",
    "version": "17.0.1.0.0",
    "summary": "Sales team on customer payments and the partner ledger, last receipt of a product, qty ordered per contact",
    "description": "Code version of small live UI fields, and of the columns typed into the standard Products and Contacts lists. "
                   "On live the subcon module is imp17_subcon: change depends and migrate the UI fields before installing there.",
    "category": "Sales/Sales",
    "author": "Delf",
    "license": "LGPL-3",
    "depends": ["sale_stock", "tama_subcon"],
    "data": ["views/account_views.xml", "views/partner_product_views.xml"],
    "installable": True,
}
