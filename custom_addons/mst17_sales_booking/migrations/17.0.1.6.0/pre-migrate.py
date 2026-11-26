OLD, NEW = "mst.stock.reservation", "stock.reservation"
OLD_TABLE, NEW_TABLE = "mst_stock_reservation", "stock_reservation"


def migrate(cr, version):
    """The booking model is now named like live (stock.reservation): move the existing data to it."""
    cr.execute("SELECT to_regclass(%s)", (OLD_TABLE,))
    if not cr.fetchone()[0]:
        return  # a new database: nothing to move
    cr.execute('ALTER TABLE "%s" RENAME TO "%s"' % (OLD_TABLE, NEW_TABLE))
    cr.execute('ALTER SEQUENCE IF EXISTS "%s_id_seq" RENAME TO "%s_id_seq"' % (OLD_TABLE, NEW_TABLE))
    cr.execute("SELECT conname FROM pg_constraint WHERE conrelid = %s::regclass AND conname LIKE %s",
               (NEW_TABLE, OLD_TABLE + "%"))
    for (name,) in cr.fetchall():
        cr.execute('ALTER TABLE "%s" RENAME CONSTRAINT "%s" TO "%s"' % (NEW_TABLE, name, name.replace(OLD_TABLE, NEW_TABLE, 1)))
    cr.execute("SELECT indexname FROM pg_indexes WHERE tablename = %s AND indexname LIKE %s",
               (NEW_TABLE, OLD_TABLE + "%"))
    for (name,) in cr.fetchall():
        cr.execute('ALTER INDEX "%s" RENAME TO "%s"' % (name, name.replace(OLD_TABLE, NEW_TABLE, 1)))
    # Model and field records, so Odoo finds them under the new name instead of making new ones.
    cr.execute("UPDATE ir_model SET model = %s WHERE model = %s", (NEW, OLD))
    cr.execute("UPDATE ir_model_fields SET model = %s WHERE model = %s", (NEW, OLD))
    cr.execute("UPDATE ir_model_fields SET relation = %s WHERE relation = %s", (NEW, OLD))
    cr.execute("UPDATE ir_model_data SET name = 'model_stock_reservation' WHERE name = 'model_mst_stock_reservation'")
    cr.execute("""
        UPDATE ir_model_data SET name = 'field_stock_reservation__' || substr(name, length('field_mst_stock_reservation__') + 1)
         WHERE name ~ '^field_mst_stock_reservation__'
    """)
    # Records that name the model as text.
    cr.execute("UPDATE ir_sequence SET code = %s WHERE code = %s", (NEW, OLD))
    cr.execute("UPDATE ir_act_window SET res_model = %s WHERE res_model = %s", (NEW, OLD))
    cr.execute("UPDATE ir_ui_view SET model = %s WHERE model = %s", (NEW, OLD))
    cr.execute("UPDATE ir_filters SET model_id = %s WHERE model_id = %s", (NEW, OLD))
    for table, column in (("mail_message", "model"), ("mail_followers", "res_model"), ("ir_attachment", "res_model"),
                          ("mail_activity", "res_model"), ("ir_model_data", "model")):
        cr.execute("SELECT to_regclass(%s)", (table,))
        if cr.fetchone()[0]:
            cr.execute('UPDATE "%s" SET "%s" = %%s WHERE "%s" = %%s' % (table, column, column), (NEW, OLD))
