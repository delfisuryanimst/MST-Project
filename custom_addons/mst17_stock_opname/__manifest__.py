{
    "name": "MST Stock Opname",
    "version": "17.0.1.0.0",
    "summary": "Stock count sessions from RFID / QR scans, compared with the Odoo stock at the cut-off time",
    "description": "Code version of the UI-built Stock Opname (x_stock_opname*), same technical model and field names. "
                   "MST Mobile writes the scans; this module calculates the summary, fills Counted Qty and prints the reports. "
                   "The rack tidying (Perapihan) fields are not included, the WMS module replaced that part.",
    "category": "Inventory/Inventory",
    "author": "Delf",
    "license": "LGPL-3",
    "depends": ["stock"],
    "data": [
        "security/security.xml",
        "security/ir.model.access.csv",
        "views/stock_opname_views.xml",
        "views/menus.xml",
        "data/server_actions.xml",
        "report/reports.xml",
        "report/report_sesi.xml",
        "report/report_lokasi.xml",
        "report/report_area.xml",
        "report/report_produk.xml",
    ],
    "installable": True,
}
