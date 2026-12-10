"""Pedimento de Importación: link import customs documents to purchases, serial
numbers / batches and the Sales Invoice items that sell them.

Moved here from the site's Server Scripts ("Pedimento - ...")."""

import frappe
from frappe import _
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

PEDIMENTO = "Pedimento de Importacion"


def _link_field(label, insert_after, description=None):
    field = dict(
        fieldname="pedimento",
        label=label,
        fieldtype="Link",
        options=PEDIMENTO,
        insert_after=insert_after,
    )
    if description:
        field["description"] = description
    return [field]


# --------------------------------------------------------------------------
# Setup (runs after every migrate; safe to re-run)
# --------------------------------------------------------------------------
def setup():
    create_custom_fields(
        {
            "Purchase Receipt": _link_field(
                "Pedimento de Importación",
                "supplier",
                "Se copia a todas las partidas sin pedimento propio",
            ),
            "Purchase Receipt Item": _link_field("Pedimento", "batch_no"),
            "Purchase Invoice": _link_field("Pedimento de Importación", "supplier"),
            "Purchase Invoice Item": _link_field("Pedimento", "batch_no"),
            "Batch": _link_field("Pedimento de Importación", "item"),
            "Serial No": _link_field("Pedimento de Importación", "batch_no"),
            "Sales Invoice Item": [
                dict(
                    fieldname="pedimento",
                    label="Pedimento(s)",
                    fieldtype="Small Text",
                    insert_after="batch_no",
                    description="Se llena automáticamente desde la serie / lote vendido. "
                    "Varios separados por coma.",
                )
            ],
        },
        update=True,
    )


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------
def _serials_and_batches(bundles, row):
    serials, batches = [], []
    for bundle in bundles:
        for e in frappe.get_all(
            "Serial and Batch Entry", filters={"parent": bundle}, fields=["serial_no", "batch_no"]
        ):
            if e.serial_no:
                serials.append(e.serial_no)
            if e.batch_no:
                batches.append(e.batch_no)
    for s in (row.get("serial_no") or "").split("\n"):
        if s.strip():
            serials.append(s.strip())
    if row.get("batch_no"):
        batches.append(row.batch_no)
    return serials, batches


def _check_company(row, company):
    pc = frappe.db.get_value(PEDIMENTO, row.pedimento, "company")
    if pc and pc != company:
        frappe.throw(
            _("Fila {0}: el pedimento {1} es de la empresa {2}.").format(row.idx, row.pedimento, pc)
        )


def _stamp_serials_and_batches(doc):
    """Save each row's pedimento on the Serial Nos and Batches it received."""
    for row in doc.items or []:
        if not row.get("pedimento"):
            continue
        bundles = frappe.get_all(
            "Serial and Batch Bundle",
            filters={
                "voucher_type": doc.doctype,
                "voucher_no": doc.name,
                "voucher_detail_no": row.name,
                "is_cancelled": 0,
            },
            pluck="name",
        )
        if row.get("serial_and_batch_bundle") and row.serial_and_batch_bundle not in bundles:
            bundles.append(row.serial_and_batch_bundle)
        serials, batches = _serials_and_batches(bundles, row)
        for s in serials:
            if frappe.db.exists("Serial No", s):
                frappe.db.set_value("Serial No", s, "pedimento", row.pedimento)
        for b in batches:
            if frappe.db.exists("Batch", b):
                frappe.db.set_value("Batch", b, "pedimento", row.pedimento)


# --------------------------------------------------------------------------
# doc_events
# --------------------------------------------------------------------------
def purchase_receipt_before_validate(doc, method=None):
    """Copy the header pedimento to the items and check company / purchase order."""
    for row in doc.items or []:
        if not row.get("pedimento") and doc.get("pedimento"):
            row.pedimento = doc.pedimento
        if not row.get("pedimento"):
            continue
        _check_company(row, doc.company)
        if row.get("purchase_order") and not frappe.db.exists(
            "Pedimento Orden de Compra",
            {"parent": row.pedimento, "purchase_order": row.purchase_order},
        ):
            frappe.msgprint(
                _("Fila {0}: la OC {1} no está listada en el pedimento {2}.").format(
                    row.idx, row.purchase_order, row.pedimento
                ),
                indicator="orange",
                alert=True,
            )


def purchase_invoice_before_validate(doc, method=None):
    for row in doc.items or []:
        if not row.get("pedimento") and doc.get("pedimento"):
            row.pedimento = doc.pedimento
        if row.get("pedimento"):
            _check_company(row, doc.company)


def purchase_receipt_on_submit(doc, method=None):
    _stamp_serials_and_batches(doc)


def purchase_invoice_on_submit(doc, method=None):
    # Only when the purchase invoice updates stock
    if doc.get("update_stock"):
        _stamp_serials_and_batches(doc)


def sales_invoice_before_validate(doc, method=None):
    """Fill each item's pedimento(s) from the serial numbers / batches sold."""
    if doc.docstatus == 2:
        return
    for row in doc.items or []:
        bundles = []
        if row.get("serial_and_batch_bundle"):
            bundles.append(row.serial_and_batch_bundle)
        if row.get("dn_detail"):
            b = frappe.db.get_value("Delivery Note Item", row.dn_detail, "serial_and_batch_bundle")
            if b:
                bundles.append(b)
        serials, batches = _serials_and_batches(bundles, row)
        peds = []
        for s in serials:
            p = frappe.db.get_value("Serial No", s, "pedimento")
            if p and p not in peds:
                peds.append(p)
        for b in batches:
            p = frappe.db.get_value("Batch", b, "pedimento")
            if p and p not in peds:
                peds.append(p)
        if peds:
            row.pedimento = ", ".join(peds)
