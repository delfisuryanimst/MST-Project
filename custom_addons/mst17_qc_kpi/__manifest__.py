{
    "name": "MST QC Inspect & Rolling KPI",
    "version": "17.0.1.0.0",
    "summary": "Start/Finish/Pause for QC Inspect and Rolling on the QC document, yards per hour per operator, "
               "Laporan Inspect Customer PDF",
    "description": "Code version of the UI-built QC KPI on .38 (tama_master_dupp), same technical model and field names. "
                   "On live the base modules are named imp17_quality / imp17_mst_qc: change depends before installing there.",
    "category": "Inventory/Quality",
    "author": "Delf",
    "license": "LGPL-3",
    "depends": ["tama_mst_qc", "account"],
    "data": [
        "security/qc_kpi_security.xml",
        "security/ir.model.access.csv",
        "data/qc_kpi_data.xml",
        "views/quality_check_line_views.xml",
        "views/qc_kpi_views.xml",
        "report/report_inspect_customer.xml",
        "views/print_customer_views.xml",
    ],
    "installable": True,
}
