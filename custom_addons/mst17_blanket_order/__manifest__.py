{
    "name": "MST Blanket Order",
    "version": "17.0.1.4.0",
    "summary": "Sales and Purchase Blanket Orders set up like the live system, with Book Stock on the blanket",
    "description": """
Blanket Order
=============
* Sales > Orders > Blanket Orders (OCA sale_blanket_order): customer field shows customers only,
  no Tags field, menu open to Sales Users too (live: Sales Administrator + User Own Documents).
* Purchase > Orders > Blanket Orders: standard Purchase Agreements (purchase_requisition).

Book Stock on a blanket order
-----------------------------
* "Book Stock" on an open blanket order makes one BOOK/ per line for the qty not ordered yet
  (blanket booking), same rules as Book Stock on a quotation (short stock waits for incoming goods).
* A quotation line linked to that blanket line takes its qty from the blanket booking at once
  (order booking, its own BOOK/). Qty changes, line delete, release or cancel move the qty back,
  so the same stock is never held twice. Confirm uses the order booking as usual.
* More qty than the blanket booking still has: the rest can be booked with Book Stock on the quotation.
* Lines without a blanket keep the normal Book Stock on the quotation.
* Blanket cancelled or expired: what is left of the blanket booking is released.

Inventory > Reporting > Stock has a Blanket PO column before Incoming: qty agreed in a confirmed
Purchase Blanket Order without a confirmed PO yet (no WH/IN). Blanket PO -> Incoming -> On Hand.
""",
    "category": "Sales/Sales",
    "author": "Delf",
    "license": "LGPL-3",
    "depends": ["sale_blanket_order", "purchase_requisition_stock", "purchase_requisition_sale",
                "mst17_sales_booking"],
    "data": [
        "data/menu_data.xml",
        "views/sale_blanket_order_views.xml",
        "views/stock_reservation_views.xml",
        "views/product_views.xml",
    ],
    "installable": True,
}
