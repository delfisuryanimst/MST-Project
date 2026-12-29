{
    "name": "MST Order Lines",
    "version": "17.0.1.0.0",
    "summary": "List of confirmed order lines with stock, delivery status, expected arrival and vendor status",
    "description": "Code version of the live UI fields on sale.order.line, view x_order_lines_kolom_mst and the menus Order Lines "
                   "and Order Lines (Admin). Subcon documents and the vendor status of POs are used when their module is "
                   "installed (live imp17_subcon). On live the fields already exist as UI fields: migrate before installing there.",
    "category": "Sales/Sales",
    "author": "Delf",
    "license": "LGPL-3",
    "depends": ["sale_stock", "purchase_stock"],
    "data": ["views/sale_order_line_views.xml"],
    "installable": True,
}
