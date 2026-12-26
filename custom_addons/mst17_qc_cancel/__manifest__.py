{
    "name": "MST Cancel QC",
    "version": "17.0.1.0.0",
    "summary": "Cancel a QC Check that is still To Do (kept as Cancelled, reason required) so the roll can be requested again",
    "description": "Code version of the UI-built Cancel QC on live (server actions 1132/1133/1137/1139, group 132), "
                   "same technical field names. On live the base module is imp17_quality: change depends before installing there.",
    "category": "Inventory/Quality",
    "author": "Delf",
    "license": "LGPL-3",
    "depends": ["tama_quality"],
    "data": [
        "security/cancel_qc_security.xml",
        "security/ir.model.access.csv",
        "views/cancel_qc_dialog_views.xml",
        "views/quality_check_line_views.xml",
        "views/stock_move_line_views.xml",
    ],
    "installable": True,
}
