import frappe


def execute():
    """The Pedimento DocTypes were first built on the site as custom DocTypes in
    the Stock module. Hand them to this app before the model sync so the app's
    JSON takes over (records are kept)."""
    for name in ("Pedimento Orden de Compra", "Pedimento de Importacion"):
        if frappe.db.exists("DocType", name):
            frappe.db.set_value(
                "DocType",
                name,
                {"custom": 0, "module": "Mexico Einvoice"},
                update_modified=False,
            )
