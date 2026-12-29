{
    "name": "MST Mobile Version Guard",
    "version": "17.0.1.0.0",
    "summary": "Refuse stock opname counts from devices with an MST Mobile version below the minimum",
    "description": "Code version of the UI-built version guard (x_mst_mobile_config, x_mst_mobile_device and two automation rules), "
                   "same technical model and field names. MST Mobile registers its device and version itself.",
    "category": "Inventory/Inventory",
    "author": "Delf",
    "license": "LGPL-3",
    "depends": ["mst17_stock_opname"],
    "data": [
        "security/ir.model.access.csv",
        "views/mobile_version_views.xml",
    ],
    "installable": True,
}
