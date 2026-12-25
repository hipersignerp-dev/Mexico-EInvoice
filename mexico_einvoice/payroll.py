"""CFDI de Nómina (payroll receipt) for Salary Slips, stamped through Facturapi.

Only Mexican companies that have a Facturapi key in E Invoice Setting are
stamped; slips of any other company (e.g. a US entity) submit normally.
"""

import base64
import io

import frappe
import requests
from frappe import _
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
from frappe.utils import flt, getdate

from mexico_einvoice.cfdi import FACTURAPI, _fetch, attach_cfdi_files, enqueue_attach

TIPO_CONTRATO = [
    "01 - Contrato de trabajo por tiempo indeterminado",
    "02 - Contrato de trabajo para obra determinada",
    "03 - Contrato de trabajo por tiempo determinado",
    "04 - Contrato de trabajo por temporada",
    "05 - Contrato de trabajo sujeto a prueba",
    "06 - Contrato de trabajo con capacitación inicial",
    "07 - Modalidad de contratación por pago de hora laborada",
    "08 - Modalidad de trabajo por comisión laboral",
    "09 - Modalidades de contratación donde no existe relación de trabajo",
    "10 - Jubilación, pensión, retiro",
    "99 - Otro contrato",
]
TIPO_REGIMEN = [
    "02 - Sueldos",
    "03 - Jubilados",
    "04 - Pensionados",
    "05 - Asimilados miembros sociedades cooperativas de producción",
    "06 - Asimilados integrantes sociedades y asociaciones civiles",
    "07 - Asimilados miembros consejos",
    "08 - Asimilados comisionistas",
    "09 - Asimilados honorarios",
    "10 - Asimilados acciones",
    "11 - Asimilados otros",
    "12 - Jubilados o pensionados",
    "13 - Indemnización o separación",
    "99 - Otro régimen",
]
TIPO_JORNADA = [
    "01 - Diurna",
    "02 - Nocturna",
    "03 - Mixta",
    "04 - Por hora",
    "05 - Reducida",
    "06 - Continuada",
    "07 - Partida",
    "08 - Por turnos",
    "99 - Otra jornada",
]
PERIODICIDAD = [
    "01 - Diario",
    "02 - Semanal",
    "03 - Catorcenal",
    "04 - Quincenal",
    "05 - Mensual",
    "06 - Bimestral",
    "07 - Unidad obra",
    "08 - Comisión",
    "09 - Precio alzado",
    "10 - Decenal",
    "99 - Otra periodicidad",
]
RIESGO_PUESTO = ["1 - Clase I", "2 - Clase II", "3 - Clase III", "4 - Clase IV", "5 - Clase V", "99 - No aplica"]
ESTADOS = [
    "AGU - Aguascalientes", "BCN - Baja California", "BCS - Baja California Sur", "CAM - Campeche",
    "CHP - Chiapas", "CHH - Chihuahua", "CMX - Ciudad de México", "COA - Coahuila", "COL - Colima",
    "DUR - Durango", "GUA - Guanajuato", "GRO - Guerrero", "HID - Hidalgo", "JAL - Jalisco",
    "MEX - Estado de México", "MIC - Michoacán", "MOR - Morelos", "NAY - Nayarit", "NLE - Nuevo León",
    "OAX - Oaxaca", "PUE - Puebla", "QUE - Querétaro", "ROO - Quintana Roo", "SLP - San Luis Potosí",
    "SIN - Sinaloa", "SON - Sonora", "TAB - Tabasco", "TAM - Tamaulipas", "TLA - Tlaxcala",
    "VER - Veracruz", "YUC - Yucatán", "ZAC - Zacatecas",
]
TIPO_NOMINA = ["O - Ordinaria", "E - Extraordinaria"]


def code(value):
    return (value or "").split(" ")[0].strip()


def _select(fieldname, label, options, insert_after, **kw):
    return dict(
        fieldname=fieldname,
        label=label,
        fieldtype="Select",
        options="\n" + "\n".join(options),
        insert_after=insert_after,
        **kw,
    )


# --------------------------------------------------------------------------
# Setup (after_migrate)
# --------------------------------------------------------------------------
def setup():
    if not frappe.db.exists("DocType", "Salary Slip"):
        return  # HRMS not installed

    create_custom_fields(
        {
            "Company": [
                dict(fieldname="mx_nomina_section", label="México - Nómina", fieldtype="Section Break",
                     insert_after="registration_details", collapsible=1),
                dict(fieldname="mx_registro_patronal", label="Registro Patronal (IMSS)", fieldtype="Data",
                     insert_after="mx_nomina_section"),
                dict(fieldname="mx_curp", label="CURP del patrón", fieldtype="Data",
                     insert_after="mx_registro_patronal",
                     description="Solo si el patrón es persona física"),
            ],
            "Employee": [
                dict(fieldname="mx_nomina_tab", label="México (Nómina)", fieldtype="Tab Break",
                     insert_after="old_parent"),
                dict(fieldname="mx_rfc", label="RFC", fieldtype="Data", insert_after="mx_nomina_tab"),
                dict(fieldname="mx_curp", label="CURP", fieldtype="Data", insert_after="mx_rfc"),
                dict(fieldname="mx_nss", label="Número de Seguridad Social (NSS)", fieldtype="Data",
                     insert_after="mx_curp"),
                dict(fieldname="mx_nombre_fiscal", label="Nombre fiscal", fieldtype="Data",
                     insert_after="mx_nss",
                     description="Nombre exacto como aparece en la Constancia de Situación Fiscal. "
                     "Si se deja vacío se usa el nombre del empleado."),
                dict(fieldname="mx_regimen_fiscal", label="Régimen fiscal", fieldtype="Link",
                     options="Tax System", default="605", insert_after="mx_nombre_fiscal"),
                dict(fieldname="mx_codigo_postal", label="Código postal fiscal", fieldtype="Data",
                     insert_after="mx_regimen_fiscal"),
                dict(fieldname="mx_col_1", fieldtype="Column Break", insert_after="mx_codigo_postal"),
                _select("mx_tipo_contrato", "Tipo de contrato", TIPO_CONTRATO, "mx_col_1",
                        default=TIPO_CONTRATO[0]),
                _select("mx_tipo_regimen", "Tipo de régimen", TIPO_REGIMEN, "mx_tipo_contrato",
                        default=TIPO_REGIMEN[0]),
                _select("mx_tipo_jornada", "Tipo de jornada", TIPO_JORNADA, "mx_tipo_regimen",
                        default=TIPO_JORNADA[0]),
                _select("mx_periodicidad_pago", "Periodicidad de pago", PERIODICIDAD, "mx_tipo_jornada"),
                _select("mx_riesgo_puesto", "Riesgo del puesto", RIESGO_PUESTO, "mx_periodicidad_pago"),
                _select("mx_entidad_federativa", "Entidad federativa donde labora", ESTADOS,
                        "mx_riesgo_puesto"),
                dict(fieldname="mx_sindicalizado", label="Sindicalizado", fieldtype="Check",
                     insert_after="mx_entidad_federativa"),
                dict(fieldname="mx_salario_section", label="Salario y pago", fieldtype="Section Break",
                     insert_after="mx_sindicalizado"),
                dict(fieldname="mx_sbc", label="Salario Base de Cotización (SBC)", fieldtype="Currency",
                     insert_after="mx_salario_section"),
                dict(fieldname="mx_sdi", label="Salario Diario Integrado (SDI)", fieldtype="Currency",
                     insert_after="mx_sbc"),
                dict(fieldname="mx_col_2", fieldtype="Column Break", insert_after="mx_sdi"),
                dict(fieldname="mx_banco", label="Banco (clave SAT)", fieldtype="Data",
                     insert_after="mx_col_2", description="Ej. 002 Banamex, 012 BBVA, 014 Santander, "
                     "072 Banorte. No se requiere si se usa CLABE."),
                dict(fieldname="mx_cuenta_bancaria", label="Cuenta / CLABE para nómina", fieldtype="Data",
                     insert_after="mx_banco"),
            ],
            "Salary Component": [
                dict(fieldname="mx_sat_section", label="México - CFDI de Nómina", fieldtype="Section Break",
                     insert_after="max_benefit_amount"),
                dict(fieldname="mx_tipo_percepcion", label="Tipo de percepción (clave SAT)", fieldtype="Data",
                     insert_after="mx_sat_section", depends_on="eval:doc.type=='Earning' && !doc.mx_tipo_otro_pago",
                     description="3 dígitos. Ej. 001 Sueldos, 002 Aguinaldo, 003 PTU, 019 Horas extra, "
                     "020 Prima dominical, 021 Prima vacacional, 028 Comisiones, 029 Vales de despensa, "
                     "038 Otros ingresos por salarios, 046 Asimilados a salarios, 049 Premios por asistencia"),
                dict(fieldname="mx_tipo_otro_pago", label="Tipo de otro pago (clave SAT)", fieldtype="Data",
                     insert_after="mx_tipo_percepcion", depends_on="eval:doc.type=='Earning'",
                     description="Solo si NO es percepción. Ej. 002 Subsidio para el empleo, 003 Viáticos, "
                     "001 Reintegro de ISR pagado en exceso, 999 Otros"),
                dict(fieldname="mx_tipo_deduccion", label="Tipo de deducción (clave SAT)", fieldtype="Data",
                     insert_after="mx_tipo_otro_pago", depends_on="eval:doc.type=='Deduction'",
                     description="3 dígitos. Ej. 001 Seguridad social (IMSS), 002 ISR, 004 Otros, "
                     "006 Descuento por incapacidad, 007 Pensión alimenticia, 010 Crédito de vivienda "
                     "(Infonavit), 011 FONACOT, 012 Anticipo de salarios, 019 Cuotas sindicales, 020 Ausencia"),
                dict(fieldname="mx_col_sat", fieldtype="Column Break", insert_after="mx_tipo_deduccion"),
                dict(fieldname="mx_clave_interna", label="Clave interna", fieldtype="Data",
                     insert_after="mx_col_sat",
                     description="Clave propia del patrón para este concepto. Si se deja vacía se usa la abreviatura."),
                dict(fieldname="mx_exento_total", label="Totalmente exento de ISR", fieldtype="Check",
                     insert_after="mx_clave_interna", depends_on="eval:doc.type=='Earning'",
                     description="Si no se marca, el importe es gravado salvo lo indicado en 'Importe exento' "
                     "de cada recibo."),
                dict(fieldname="mx_no_incluir_cfdi", label="No incluir en el CFDI", fieldtype="Check",
                     insert_after="mx_exento_total"),
            ],
            "Salary Detail": [
                dict(fieldname="mx_importe_exento", label="Importe exento (ISR)", fieldtype="Currency",
                     options="currency", insert_after="amount",
                     description="Parte exenta de esta percepción. El resto se considera gravado."),
                dict(fieldname="mx_subsidio_causado", label="Subsidio causado", fieldtype="Currency",
                     options="currency", insert_after="mx_importe_exento",
                     description="Solo para otro pago 002 (Subsidio para el empleo). Si se deja vacío, "
                     "se usa el importe."),
            ],
            "Salary Slip": [
                dict(fieldname="mx_cfdi_tab", label="CFDI Nómina", fieldtype="Tab Break",
                     insert_after="leave_details"),
                _select("mx_tipo_nomina", "Tipo de nómina", TIPO_NOMINA, "mx_cfdi_tab",
                        default=TIPO_NOMINA[0], allow_on_submit=0),
                dict(fieldname="mx_fecha_pago", label="Fecha de pago", fieldtype="Date",
                     insert_after="mx_tipo_nomina", description="Si se deja vacía se usa la fecha de contabilización"),
                dict(fieldname="mx_sin_cfdi", label="No timbrar este recibo", fieldtype="Check",
                     insert_after="mx_fecha_pago"),
                dict(fieldname="mx_col_cfdi", fieldtype="Column Break", insert_after="mx_sin_cfdi"),
                dict(fieldname="mx_e_invoice_id", label="Facturapi ID", fieldtype="Data", read_only=1,
                     no_copy=1, insert_after="mx_col_cfdi"),
                dict(fieldname="mx_uuid", label="Folio fiscal (UUID)", fieldtype="Data", read_only=1,
                     no_copy=1, insert_after="mx_e_invoice_id"),
                dict(fieldname="mx_cfdi_status", label="Estatus CFDI", fieldtype="Data", read_only=1,
                     no_copy=1, insert_after="mx_uuid"),
                dict(fieldname="mx_folio", label="Folio", fieldtype="Data", read_only=1, no_copy=1,
                     insert_after="mx_cfdi_status"),
                dict(fieldname="mx_stamp_section", label="Timbre fiscal", fieldtype="Section Break",
                     insert_after="mx_folio", collapsible=1),
                dict(fieldname="mx_stamp_date", label="Fecha de certificación", fieldtype="Data", read_only=1,
                     no_copy=1, insert_after="mx_stamp_section"),
                dict(fieldname="mx_sat_cert_number", label="No. certificado SAT", fieldtype="Data", read_only=1,
                     no_copy=1, insert_after="mx_stamp_date"),
                dict(fieldname="mx_verification_url", label="URL de verificación", fieldtype="Small Text",
                     read_only=1, no_copy=1, insert_after="mx_sat_cert_number"),
                dict(fieldname="mx_signature", label="Sello digital del CFDI", fieldtype="Long Text",
                     read_only=1, no_copy=1, insert_after="mx_verification_url"),
                dict(fieldname="mx_sat_signature", label="Sello del SAT", fieldtype="Long Text", read_only=1,
                     no_copy=1, insert_after="mx_signature"),
                dict(fieldname="mx_complement_string", label="Cadena original del complemento",
                     fieldtype="Long Text", read_only=1, no_copy=1, insert_after="mx_sat_signature"),
            ],
        },
        update=True,
    )
    _setup_print_format()


def _setup_print_format():
    import os

    path = os.path.join(os.path.dirname(__file__), "templates", "cfdi_nomina.html")
    with open(path) as f:
        html = f.read()
    name = "CFDI Nómina"
    if frappe.db.exists("Print Format", name):
        frappe.db.set_value("Print Format", name, "html", html, update_modified=False)
    else:
        frappe.get_doc(
            {
                "doctype": "Print Format",
                "name": name,
                "doc_type": "Salary Slip",
                "module": "Mexico Einvoice",
                "standard": "No",
                "custom_format": 1,
                "print_format_type": "Jinja",
                "html": html,
                "disabled": 0,
            }
        ).insert(ignore_permissions=True)


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------
def is_payroll_cfdi_company(company):
    """Stamp only Mexican companies that have their own Facturapi key."""
    from mexico_einvoice.utils import get_company_token

    if not company or frappe.get_cached_value("Company", company, "country") != "Mexico":
        return False
    return bool(get_company_token(company))


def _clave(component):
    raw = component.mx_clave_interna or component.salary_component_abbr or component.name
    return "".join(ch for ch in raw if ch.isalnum())[:15] or "0001"


def _date(value):
    return getdate(value).isoformat() if value else None


def build_payload(slip):
    emp = frappe.get_doc("Employee", slip.employee)
    company = frappe.get_cached_doc("Company", slip.company)

    missing = [
        label
        for label, value in (
            ("RFC", emp.get("mx_rfc")),
            ("CURP", emp.get("mx_curp")),
            ("Código postal fiscal", emp.get("mx_codigo_postal")),
            ("Tipo de contrato", emp.get("mx_tipo_contrato")),
            ("Tipo de régimen", emp.get("mx_tipo_regimen")),
            ("Periodicidad de pago", emp.get("mx_periodicidad_pago")),
            ("Entidad federativa", emp.get("mx_entidad_federativa")),
        )
        if not value
    ]
    if missing:
        frappe.throw(
            _("Faltan datos de nómina en el empleado {0} (pestaña México (Nómina)): {1}").format(
                emp.name, ", ".join(missing)
            )
        )

    percepciones, otros_pagos, deducciones = [], [], []

    for row in slip.get("earnings") or []:
        amount = flt(row.amount, 2)
        if not amount or row.get("statistical_component") or row.get("do_not_include_in_total"):
            continue
        comp = frappe.get_cached_doc("Salary Component", row.salary_component)
        if comp.get("mx_no_incluir_cfdi"):
            continue
        if comp.get("mx_tipo_otro_pago"):
            entry = {
                "tipo_otro_pago": comp.mx_tipo_otro_pago,
                "clave": _clave(comp),
                "concepto": comp.name,
                "importe": amount,
            }
            if comp.mx_tipo_otro_pago == "002":
                entry["subsidio_causado"] = flt(row.get("mx_subsidio_causado"), 2) or amount
            otros_pagos.append(entry)
            continue
        if not comp.get("mx_tipo_percepcion"):
            frappe.throw(_("El componente {0} no tiene Tipo de percepción (clave SAT).").format(comp.name))
        exento = amount if comp.get("mx_exento_total") else min(flt(row.get("mx_importe_exento"), 2), amount)
        percepciones.append(
            {
                "tipo_percepcion": comp.mx_tipo_percepcion,
                "clave": _clave(comp),
                "concepto": comp.name,
                "importe_gravado": flt(amount - exento, 2),
                "importe_exento": flt(exento, 2),
            }
        )

    for row in slip.get("deductions") or []:
        amount = flt(row.amount, 2)
        if not amount or row.get("statistical_component") or row.get("do_not_include_in_total"):
            continue
        comp = frappe.get_cached_doc("Salary Component", row.salary_component)
        if comp.get("mx_no_incluir_cfdi"):
            continue
        if not comp.get("mx_tipo_deduccion"):
            frappe.throw(_("El componente {0} no tiene Tipo de deducción (clave SAT).").format(comp.name))
        deducciones.append(
            {
                "tipo_deduccion": comp.mx_tipo_deduccion,
                "clave": _clave(comp),
                "concepto": comp.name,
                "importe": amount,
            }
        )

    if not percepciones and not otros_pagos:
        frappe.throw(_("El recibo no tiene percepciones para timbrar."))

    receptor = {
        "curp": emp.mx_curp.strip().upper(),
        "tipo_contrato": code(emp.mx_tipo_contrato),
        "tipo_regimen": code(emp.mx_tipo_regimen),
        "num_empleado": emp.name,
        "periodicidad_pago": code(emp.mx_periodicidad_pago),
        "clave_ent_fed": code(emp.mx_entidad_federativa),
        "sindicalizado": bool(emp.get("mx_sindicalizado")),
    }
    optional = {
        "num_seguridad_social": emp.get("mx_nss"),
        "fecha_inicio_rel_laboral": _date(emp.get("date_of_joining")),
        "tipo_jornada": code(emp.get("mx_tipo_jornada")),
        "departamento": emp.get("department") and emp.department.rsplit(" - ", 1)[0],
        "puesto": emp.get("designation"),
        "riesgo_puesto": code(emp.get("mx_riesgo_puesto")),
        "banco": emp.get("mx_banco"),
        "cuenta_bancaria": emp.get("mx_cuenta_bancaria"),
        "salario_base_cot_apor": flt(emp.get("mx_sbc"), 2) or None,
        "salario_diario_integrado": flt(emp.get("mx_sdi"), 2) or None,
    }
    receptor.update({k: v for k, v in optional.items() if v})
    if not receptor.get("fecha_inicio_rel_laboral"):
        receptor["antiguedad"] = False

    emisor = {}
    if company.get("mx_registro_patronal"):
        emisor["registro_patronal"] = company.mx_registro_patronal.strip()
    if company.get("mx_curp"):
        emisor["curp"] = company.mx_curp.strip().upper()

    data = {
        "tipo_nomina": code(slip.get("mx_tipo_nomina")) or "O",
        "fecha_pago": _date(slip.get("mx_fecha_pago") or slip.posting_date),
        "fecha_inicial_pago": _date(slip.start_date),
        "fecha_final_pago": _date(slip.end_date),
        "num_dias_pagados": flt(slip.payment_days, 3) or 1,
        "receptor": receptor,
        "percepciones": {"percepcion": percepciones} if percepciones else None,
        "deducciones": deducciones or None,
        "otros_pagos": otros_pagos or None,
    }
    if emisor:
        data["emisor"] = emisor
    data = {k: v for k, v in data.items() if v is not None}

    customer = {
        "legal_name": (emp.get("mx_nombre_fiscal") or emp.employee_name).strip().upper(),
        "tax_id": emp.mx_rfc.strip().upper(),
        "tax_system": emp.get("mx_regimen_fiscal") or "605",
        "address": {"zip": emp.mx_codigo_postal.strip(), "country": "MEX"},
    }
    email = emp.get("personal_email") or emp.get("company_email")
    if email:
        customer["email"] = email

    return {
        "type": "N",
        "customer": customer,
        "complements": [{"type": "nomina", "data": data}],
        "external_id": slip.name,
    }


# --------------------------------------------------------------------------
# Hooks
# --------------------------------------------------------------------------
def stamp_salary_slip(doc, method=None):
    """before_submit: stamp the payroll CFDI."""
    from mexico_einvoice.utils import get_token

    if doc.get("mx_sin_cfdi") or doc.get("mx_uuid") or not is_payroll_cfdi_company(doc.company):
        return

    payload = build_payload(doc)
    response = requests.post(
        FACTURAPI,
        json=payload,
        headers={"Authorization": f"Bearer {get_token(doc.company)}"},
        timeout=90,
    )
    try:
        data = response.json()
    except Exception:
        data = {}
    if response.status_code not in (200, 201):
        frappe.throw(
            _("Facturapi no pudo timbrar el recibo de nómina {0}: {1}").format(
                doc.name, data.get("message") or response.text[:400]
            )
        )

    stamp = data.get("stamp") or {}
    doc.mx_e_invoice_id = data.get("id")
    doc.mx_uuid = data.get("uuid")
    doc.mx_cfdi_status = data.get("status")
    doc.mx_folio = "{}{}".format(data.get("series") or "", data.get("folio_number") or "")
    doc.mx_verification_url = data.get("verification_url")
    doc.mx_stamp_date = stamp.get("date")
    doc.mx_sat_cert_number = stamp.get("sat_cert_number")
    doc.mx_signature = stamp.get("signature")
    doc.mx_sat_signature = stamp.get("sat_signature")
    doc.mx_complement_string = stamp.get("complement_string")

    enqueue_attach("Salary Slip", doc.name, doc.company, doc.mx_e_invoice_id)


def cancel_salary_slip(doc, method=None):
    """on_cancel: cancel the payroll CFDI at SAT. A refusal rolls back the ERP cancel."""
    from mexico_einvoice.utils import get_company_token

    if not doc.get("mx_e_invoice_id") or (doc.get("mx_cfdi_status") or "").lower() in ("canceled", "cancelled"):
        return
    token = get_company_token(doc.company)
    if not token:
        frappe.throw(_("No hay clave de Facturapi para {0}; no se puede cancelar el CFDI.").format(doc.company))

    motive = doc.flags.get("cfdi_motive") or "02"
    response = requests.delete(
        f"{FACTURAPI}/{doc.mx_e_invoice_id}?motive={motive}",
        headers={"Authorization": f"Bearer {token}"},
        timeout=60,
    )
    try:
        data = response.json()
    except Exception:
        data = {}
    if response.status_code != 200:
        frappe.throw(
            _("Facturapi no pudo cancelar el CFDI de {0}: {1}").format(
                doc.name, data.get("message") or response.text[:300]
            )
        )
    doc.db_set("mx_cfdi_status", data.get("status") or "canceled", update_modified=False)


# --------------------------------------------------------------------------
# Buttons / downloads
# --------------------------------------------------------------------------
@frappe.whitelist()
def download_payroll_cfdi(salary_slip: str, file_format: str = "zip"):
    slip = frappe.get_doc("Salary Slip", salary_slip)
    slip.check_permission("read")
    if not slip.get("mx_e_invoice_id"):
        frappe.throw(_("Este recibo no tiene CFDI"))
    file_format = (file_format or "zip").lower()
    content = _fetch(slip.company, slip.mx_e_invoice_id, file_format)
    frappe.local.response.filename = f"{slip.name}.{file_format}"
    frappe.local.response.filecontent = content
    frappe.local.response.type = "download"


@frappe.whitelist()
def attach_payroll_cfdi(salary_slip: str):
    slip = frappe.get_doc("Salary Slip", salary_slip)
    slip.check_permission("read")
    if not slip.get("mx_e_invoice_id"):
        frappe.throw(_("Este recibo no tiene CFDI"))
    attach_cfdi_files("Salary Slip", slip.name, slip.company, slip.mx_e_invoice_id, slip.name)
    return "ok"


@frappe.whitelist()
def preview_payroll_payload(salary_slip: str):
    """Show the JSON that would be sent to Facturapi (nothing is stamped)."""
    slip = frappe.get_doc("Salary Slip", salary_slip)
    slip.check_permission("read")
    return build_payload(slip)


# --------------------------------------------------------------------------
# Print helpers (jinja)
# --------------------------------------------------------------------------
def cfdi_qr(url):
    """Return a data: URI with the verification QR as SVG."""
    if not url:
        return ""
    try:
        import pyqrcode

        buf = io.BytesIO()
        pyqrcode.create(url).svg(buf, scale=3, quiet_zone=1)
        return "data:image/svg+xml;base64," + base64.b64encode(buf.getvalue()).decode()
    except Exception:
        return ""


def importe_con_letra(amount, currency="MXN"):
    amount = flt(amount, 2)
    pesos = int(amount)
    cents = int(round((amount - pesos) * 100))
    try:
        from num2words import num2words

        words = num2words(pesos, lang="es")
    except Exception:
        words = str(pesos)
    unit = "pesos" if currency == "MXN" else currency
    suffix = " M.N." if currency == "MXN" else ""
    return f"{words} {unit} {cents:02d}/100{suffix}".upper()


def sat_label(salary_component):
    comp = frappe.get_cached_doc("Salary Component", salary_component)
    return comp.get("mx_tipo_percepcion") or comp.get("mx_tipo_otro_pago") or comp.get("mx_tipo_deduccion") or ""


def is_exento_total(salary_component):
    return bool(frappe.get_cached_value("Salary Component", salary_component, "mx_exento_total"))
