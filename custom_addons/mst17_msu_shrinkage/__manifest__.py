{
    "name": "MST MSU Shrinkage",
    "version": "17.0.1.1.0",
    "summary": "Shrinkage per MSU PO line: greige used, finish received per grade, QC result and returns",
    "description": "FDD Susut MSU, 10 Dec 2026. The calculation extends mst17_hakatex_shrinkage. "
                   "R-04 (no Validate while the grades do not add up) is in mst17_grade_check.",
    "category": "Inventory/Purchase",
    "author": "Delf",
    "license": "LGPL-3",
    "depends": ["mst17_hakatex_shrinkage"],
    "data": [
        "security/msu_shrinkage_security.xml",
        "security/ir.model.access.csv",
        "views/msu_shrinkage_views.xml",
        "views/msu_input_views.xml",
        "views/menus.xml",
    ],
    "installable": True,
}
