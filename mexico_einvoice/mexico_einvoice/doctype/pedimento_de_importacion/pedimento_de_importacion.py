# Copyright (c) 2026, Beveren-Software-Inc and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document


def pedimento_digits(raw):
    """Return the 15 digits of a pedimento number or throw."""
    digits = "".join(c for c in (raw or "") if c.isdigit())
    if len(digits) != 15:
        frappe.throw(
            _(
                "El número de pedimento debe tener 15 dígitos "
                "(año 2, aduana 2, patente 4, número 7). Recibido: {0}"
            ).format(raw or "")
        )
    return digits


class PedimentoDeImportacion(Document):
    def before_insert(self):
        # SAT format: AA  AA  AAAA  AAAAAAA (two spaces between groups)
        d = pedimento_digits(self.numero_pedimento)
        self.numero_pedimento = f"{d[0:2]}  {d[2:4]}  {d[4:8]}  {d[8:15]}"

    def validate(self):
        d = pedimento_digits(self.numero_pedimento)
        if not self.aduana:
            self.aduana = d[2:4]
        if not self.patente:
            self.patente = d[4:8]
        if d[8] != d[1]:
            frappe.msgprint(
                _(
                    "Aviso: el primer dígito del número ({0}) normalmente es el último dígito "
                    "del año ({1}). Verifique el pedimento."
                ).format(d[8], d[1]),
                indicator="orange",
                alert=True,
            )
        self.validate_purchase_orders()

    def validate_purchase_orders(self):
        seen = set()
        for row in self.ordenes_compra or []:
            if row.purchase_order in seen:
                frappe.throw(_("La orden de compra {0} está repetida.").format(row.purchase_order))
            seen.add(row.purchase_order)
            po_company = frappe.db.get_value("Purchase Order", row.purchase_order, "company")
            if self.company and po_company != self.company:
                frappe.throw(
                    _("La orden de compra {0} es de la empresa {1}, no de {2}.").format(
                        row.purchase_order, po_company, self.company
                    )
                )
