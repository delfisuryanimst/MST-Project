{
    "name": "MST Helpdesk Invoice Delivery Date",
    "version": "17.0.1.0.0",
    "summary": "Shows the Delivery Date of the invoice on the helpdesk ticket",
    "description": "Code version of the live field x_invoice_delivery_date and view x_ticket_helpdesk_form_delivery_date. "
                   "On live the base module is imp17_helpdesk: change depends and the view reference before installing there.",
    "category": "Services/Helpdesk",
    "author": "Delf",
    "license": "LGPL-3",
    "depends": ["tama_helpdesk"],
    "data": ["views/ticket_helpdesk_views.xml"],
    "installable": True,
}
