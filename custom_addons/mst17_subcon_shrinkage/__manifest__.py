{
    "name": "MST Subcon Shrinkage",
    "version": "17.0.1.0.0",
    "summary": "Shrinkage per subcontracting line: raw material used, finish received per grade, QC result and returns",
    "description": "FDD Susut Subcon v2, 10 Dec 2026. "
                   "R-04 (no Validate while the grades do not add up) is in mst17_grade_check.",
    "category": "Inventory/Purchase",
    "author": "Delf",
    "license": "LGPL-3",
    "depends": ["mst17_hakatex_shrinkage", "tama_subcon"],
    "data": [
        "security/subcon_shrinkage_security.xml",
        "security/ir.model.access.csv",
        "views/subcon_shrinkage_views.xml",
        "views/subcon_input_views.xml",
        "views/menus.xml",
    ],
    "installable": True,
}
