{
    "name": "MST Grade Check on WH/IN",
    "version": "17.0.1.1.0",
    "summary": "WH/IN Receipts: no Validate, in the form or the list, until the 6 grades of each lot line add up to Quantity",
    "description": "Code version of the UI-built grade check on live (fields x_grade_difference / x_grade_mismatch / "
                   "x_grade_mismatch_lines, view 3491; .38 reserve 4584). Validate from the list is stopped "
                   "with a message (code only, not on live). MST Mobile and batch transfers are not blocked (accepted). "
                   "On live the grade fields come from imp17_mst_stock: change depends there.",
    "category": "Inventory/Inventory",
    "author": "Delf",
    "license": "LGPL-3",
    "depends": ["tama_mst_stock"],
    "data": ["views/stock_picking_views.xml"],
    "installable": True,
}
