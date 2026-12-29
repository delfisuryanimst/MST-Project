{
    "name": "MST Hakatex Shrinkage",
    "version": "17.0.1.0.0",
    "summary": "Shrinkage per Hakatex PO line: greige sent, finish received per grade, QC result and returns",
    "description": "Code version of the UI-built Hakatex report (x_hakatex_*, x_greige_*), same technical model and field names. "
                   "tama_mst_stock gives the receipt grades and tama_mst_qc the QC quantities (Impact modules).",
    "category": "Inventory/Purchase",
    "author": "Delf",
    "license": "LGPL-3",
    "depends": ["purchase_stock", "sale_stock", "tama_mst_stock", "tama_mst_qc"],
    "data": [
        "security/ir.model.access.csv",
        "views/shrinkage_views.xml",
        "views/greige_views.xml",
        "data/server_actions.xml",
        "views/menus.xml",
    ],
    "installable": True,
}
