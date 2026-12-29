{
    "name": "MST Receipt Scan",
    "version": "17.0.1.0.0",
    "summary": "MST Mobile scans the rolls of a WH/IN (RFID or QR); a receipt with rolls not scanned cannot be validated",
    "description": "Code version of the UI trial on tama_uji (.38, 5 Nov 2026); it was never on live. MST Mobile runs the server action "
                   "'Scan WH/IN (MST Mobile)': its name, context keys and result keys must stay. The check on Validate only works for "
                   "receipts made after the date in System Parameter x_scan_wajib_sejak (2999 = off).",
    "category": "Inventory/Inventory",
    "author": "Delf",
    "license": "LGPL-3",
    "depends": ["mst17_label_epc"],
    "data": ["security/scan_groups.xml", "data/scan_data.xml", "views/stock_views.xml"],
    "installable": True,
}
