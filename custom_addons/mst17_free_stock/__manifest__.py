{
    "name": "MST Booking Forecast on Quotations",
    "version": "17.0.2.0.0",
    "summary": "Booking Forecast numbers and Free Stock under the standard Availability popup of quotation lines",
    "description": "The standard rows of the popup stay as they are. The numbers below them are the ones of the Booking Forecast list, "
                   "plus the Free Stock of the Forecasted report. "
                   "On live the booking module is imp17_booking: change the base modules before installing there.",
    "category": "Sales/Sales",
    "author": "Delf",
    "license": "LGPL-3",
    "depends": ["mst17_product_stock"],
    "data": ["views/sale_order_views.xml"],
    "assets": {"web.assets_backend": ["mst17_free_stock/static/src/*"]},
    "installable": True,
}
