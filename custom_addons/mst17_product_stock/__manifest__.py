{
    "name": "MST Product Stock Numbers",
    "version": "17.0.1.0.0",
    "summary": "Ready to Sell, Stock on QC, samples and open subcon qty per product, Booking Forecast and two Dymo labels",
    "description": "Code version of the live UI fields on product.product, the columns typed into the Stock report, the Booking "
                   "Forecast list and the labels Print Label + Qty. On live the base modules are imp17_subcon and imp17_booking: "
                   "change depends and migrate the UI fields before installing there.",
    "category": "Inventory/Inventory",
    "author": "Delf",
    "license": "LGPL-3",
    "depends": ["tama_subcon", "mst17_sales_booking"],
    "data": ["views/product_views.xml", "report/product_labels.xml"],
    "installable": True,
}
