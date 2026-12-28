from odoo.tools.sql import column_exists, rename_column

RENAMES = [
    ('res_partner', 'x_pakai_harga_valas', 'x_is_valas_price'),
    ('res_partner', 'x_mata_uang_valas_id', 'x_valas_currency_id'),
    ('purchase_order', 'x_mata_uang_valas_id', 'x_valas_currency_id'),
    ('purchase_order_line', 'x_harga_valas', 'x_valas_price'),
]


def migrate(cr, version):
    """Keep the data when the fields take the names used on live."""
    for table, old, new in RENAMES:
        if column_exists(cr, table, old) and not column_exists(cr, table, new):
            rename_column(cr, table, old, new)
