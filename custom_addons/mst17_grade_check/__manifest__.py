{
    "name": "MST Grade Check on WH/IN",
    "version": "17.0.1.0.0",
    "summary": "WH/IN Receipts: Validate stays grey until the 6 grades of each lot line add up to Quantity",
    "description": "Code version of the UI-built grade check on live (fields x_grade_difference / x_grade_mismatch / "
                   "x_grade_mismatch_lines, view 3491; .38 reserve 4584). Form only: list mass validate and MST Mobile "
                   "are not blocked (accepted). On live the grade fields come from imp17_mst_stock: change depends there.",
    "category": "Inventory/Inventory",
    "author": "Delf",
    "license": "LGPL-3",
    "depends": ["tama_mst_stock"],
    "data": ["views/stock_picking_views.xml"],
    "installable": True,
}
