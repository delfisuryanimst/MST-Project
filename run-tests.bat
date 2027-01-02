@echo off
REM Run the unit tests of the MST modules in a separate database (odoo17_test), so odoo17 is not touched.
REM The first run creates that database (a few minutes); later runs only update the modules.
REM   run-tests.bat                          all modules
REM   run-tests.bat mst17_order_calculator   one module (or several, separated by commas)
setlocal enabledelayedexpansion
cd /d C:\odoo-dev

set MODULES=mst17_receipt_monitor,mst17_delivery_monitor,mst17_sales_delivery,mst17_order_calculator,mst17_sales_journey,mst17_stock_card,mst17_qc_roll,mst17_sample_request,mst17_sales_booking,mst17_blanket_order,mst17_dispatch,mst17_picking_restrict,mst17_purchase_team,mst17_demand_planner,web_disable_export_group
set MODULES=%MODULES%,mst17_qc_kpi,mst17_lot_reserve_guard,mst17_qc_cancel,mst17_reserved_recompute,mst17_po_valas,mst17_po_fill_secondary,mst17_grade_check,mst17_stock_lock,mst17_api_key_admin,mst17_price_index,mst17_hakatex_shrinkage,mst17_fif_otd,mst17_partner_ageing,mst17_stock_opname,mst17_move_reserved,mst17_secondary_check,mst17_rack_tidyup,mst17_mobile_version,mst17_credit_note,mst17_subcon_promise,mst17_helpdesk_delivery_date,mst17_order_lines,mst17_product_stock,mst17_extra_columns,mst17_label_epc,mst17_receipt_scan,mst17_qc_alert_autofill,mst17_msu_shrinkage,mst17_subcon_shrinkage,mst17_free_stock
if not "%~1"=="" set MODULES=%~1
set TAGS=
for %%m in (%MODULES%) do set TAGS=!TAGS!,/%%m
set TAGS=%TAGS:~1%
set DB=odoo17_test
set LOG=C:\odoo-dev\test-results.log

REM Local stand-ins for live fields (allowed warehouses, SKU values, secondary unit) are installed in the test database only.
REM -i installs only what is not there yet, so a module added to the list also gets into an existing database.
set STANDINS=local_allowed_warehouse,local_sku_values,local_lot_epc,local_secondary_unit,local_secondary_move,local_qc_alert,tama_subcon
set ACTION=-i %STANDINS%,%MODULES% -u %MODULES%
set PGPASSWORD=odoo
pgsql\bin\psql.exe -h localhost -U odoo -d %DB% -c "select 1" >nul 2>&1
if errorlevel 1 echo Membuat database %DB% ...

if exist %LOG% del %LOG%
echo Menjalankan test: %MODULES%
odoo\venv\Scripts\python.exe odoo\odoo-bin -c odoo.conf -d %DB% %ACTION% --without-demo=all --test-enable --test-tags %TAGS% --stop-after-init --http-port=8071 --logfile=%LOG%

echo.
echo ===== Hasil (detail di %LOG%) =====
findstr /C:"tests.stats" /C:"FAIL: " /C:"ERROR: " /C:"tests.result" %LOG%
REM Keeps the window open after a double-click, so the result can be read.
pause
endlocal
