{
    "name": "MST Label & EPC",
    "version": "17.0.1.0.0",
    "summary": "Roll input or Excel upload on WH/IN: makes the lots, their EPC (RFID) and the label data for BarTender",
    "description": "Code version of the UI trial on tama_uji (.38, 4-6 Nov 2026); it was never on live, where only the empty "
                   "field stock.lot.x_epc exists. K3L and the Simplified MO come from quality_control and the grades from "
                   "tama_mst_stock (live: imp17_mst_stock and simplified.mo): change those before installing there.",
    "category": "Inventory/Inventory",
    "author": "Delf",
    "license": "LGPL-3",
    "depends": ["purchase_stock", "base_import", "quality_control", "tama_mst_stock"],
    "data": [
        "security/ir.model.access.csv",
        "data/label_data.xml",
        "views/label_views.xml",
        "views/stock_views.xml",
    ],
    "installable": True,
}
