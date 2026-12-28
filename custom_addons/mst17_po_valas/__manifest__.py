{
    "name": "MST PO Valas (Harga Valas di PO)",
    "version": "17.0.1.1.0",
    "summary": "Supplier price in foreign currency on PO lines, shown only for vendors marked Use Foreign Currency Price, "
               "PO Valas print and Harga Valas report",
    "description": "Code version of the UI-built PO Valas on .38 dupp (views 4510/4511/4513, report 1733, "
                   "server actions 1747/2502, group 183). Field names and labels follow the live copy (tama_uji), not dupp.",
    "category": "Inventory/Purchase",
    "author": "Delf",
    "license": "LGPL-3",
    "depends": ["purchase"],
    "data": [
        "security/po_valas_security.xml",
        "views/res_partner_views.xml",
        "views/purchase_order_views.xml",
        "report/report_po_valas.xml",
        "data/server_actions.xml",
    ],
    "installable": True,
}
