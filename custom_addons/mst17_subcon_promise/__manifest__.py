{
    "name": "MST Subcon Vendor Promise Date",
    "version": "17.0.1.0.0",
    "summary": "Date promised by the vendor on each subcon line, kept when the arrival date changes later",
    "description": "Code version of the live field x_vendor_promise_date_subcon_2, view x_subcontracting_form_vendor_promise_mst, "
                   "list Subcontracting Line and server action Fill Old Vendor Promise Date. "
                   "On live the base module is imp17_subcon: change depends and the view references before installing there.",
    "category": "Inventory/Purchase",
    "author": "Delf",
    "license": "LGPL-3",
    "depends": ["tama_subcon"],
    "data": ["views/subcontracting_views.xml"],
    "installable": True,
}
