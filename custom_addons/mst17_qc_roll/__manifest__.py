{
    "name": "QC Roll",
    "version": "17.0.1.7.0",
    "summary": "QC per roll: one Validate creates the Scrap / Simplified MO, the lot name never changes",
    "description": """
QC - ID Roll
====================
Built from the FDD "QC ID Roll" (IT Development Request Form v1, mockup 9 boards), in its own menu.
The old Quality Control flow (Quality Alert > Execute) is not changed: both menus run side by side.

* ID Roll: from the company's start date a new receipt lot is named R26-000123 (EPC v4 when the lot
  has the live field x_epc). Roll data (Lot Warna, No. Pcs, PO, K3L, Nama ASI) are lot fields, with a
  roll history (received, sent to QC, moved, QC results, sent to customer).
* QC fills the result per roll; a QC Koordinator / Group Leader presses Validate. Odoo writes the data,
  makes the Simplified MO (qty correction, split, product change A to A, downgrade; same lot name)
  and the Scrap, all done, and an automatic read only QC Roll Alert.

* Mass Lot Warna: one Lot Warna for many rolls by scan or typed ID Roll (also callable by MST Mobile).
* A reserved roll can be validated: its reservation is released first and given back from the result lots.
* Label reprint flags: a lot remembers what its last label showed; a transfer lists only the rolls
  whose qty, Lot Warna or product changed, and new pieces.
* Qty correction value rule decided by Finance (company): Carry (value stays) or Tolerance.
* Cancel QC Result while the roll is still in the QC location (reverses the Simplified MO and Scrap).
* QC Qty Difference report per vendor / product / month (Finance can read it).
* Old rolls (P02470.03043003.01.0001.08093): when the Lot Warna, qty or product changes, Odoo makes the
  new lot with the same name format. A nonstandard name is not guessed, that roll keeps its lot name.
""",
    "category": "Inventory/Quality",
    "author": "Delf",
    "license": "LGPL-3",
    "depends": ["purchase_stock", "mail", "quality_control"],
    "data": [
        "security/mst_qc_roll_security.xml",
        "security/ir.model.access.csv",
        "data/mst_qc_roll_sequence.xml",
        "wizard/mst_qc_lot_warna_views.xml",
        "views/mst_qc_inspection_views.xml",
        "views/mst_qc_alert_views.xml",
        "views/mst_roll_history_views.xml",
        "views/stock_lot_views.xml",
        "views/res_company_views.xml",
        "views/mst_qc_difference_report_views.xml",
        "wizard/mst_qc_load_rolls_views.xml",
        "views/mst_qc_roll_menus.xml",
    ],
    "application": True,
    "installable": True,
}
