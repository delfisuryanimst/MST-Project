{
    "name": "MST Credit Note Prints",
    "version": "17.0.1.0.0",
    "summary": "Three Credit Note layouts: without delivery address, with the tax address, with the real delivery address",
    "description": "Code version of the three UI-built reports of 22 Dec 2026, same names in the Print menu. "
                   "The tax name and tax address of the customer come from the standard module l10n_id_efaktur.",
    "category": "Accounting/Accounting",
    "author": "Delf",
    "license": "LGPL-3",
    "depends": ["account", "l10n_id_efaktur"],
    "data": [
        "report/credit_note_templates.xml",
        "report/credit_note_reports.xml",
    ],
    "installable": True,
}
