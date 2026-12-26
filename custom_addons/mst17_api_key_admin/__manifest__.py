{
    "name": "MST API Key Admin Only",
    "version": "17.0.1.0.0",
    "summary": "Only Settings users can see the API Keys section and create API keys",
    "description": "Code version of the UI proposal on .38 (view x_users_api_key_admin_only + ir.rule 477/478). "
                   "The two record rules are replaced by a server check in check_access_make_key. "
                   "Password RPC for users without 2FA stays open (TSD R-05, not built).",
    "category": "Hidden/Tools",
    "author": "Delf",
    "license": "LGPL-3",
    "depends": ["base"],
    "data": ["views/res_users_views.xml"],
    "installable": True,
}
