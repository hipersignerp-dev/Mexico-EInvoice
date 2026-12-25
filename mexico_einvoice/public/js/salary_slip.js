frappe.ui.form.on("Salary Slip", {
    refresh(frm) {
        if (frm.doc.docstatus === 0 && !frm.is_new()) {
            frm.add_custom_button(__("Vista previa CFDI"), () => {
                frappe.call({
                    method: "mexico_einvoice.payroll.preview_payroll_payload",
                    args: { salary_slip: frm.doc.name },
                    freeze: true,
                    callback(r) {
                        if (!r.message) return;
                        frappe.msgprint({
                            title: __("Datos que se enviarán a Facturapi"),
                            message: "<pre style='white-space:pre-wrap;font-size:11px'>" +
                                frappe.utils.escape_html(JSON.stringify(r.message, null, 2)) + "</pre>",
                            wide: true,
                        });
                    },
                });
            }, __("CFDI Nómina"));
        }

        if (frm.doc.docstatus >= 1 && frm.doc.mx_e_invoice_id) {
            const grp = __("Descargar CFDI");
            ["xml", "pdf", "zip"].forEach((fmt) => {
                frm.add_custom_button(fmt.toUpperCase(), () => {
                    window.open(
                        "/api/method/mexico_einvoice.payroll.download_payroll_cfdi" +
                        "?salary_slip=" + encodeURIComponent(frm.doc.name) +
                        "&file_format=" + fmt
                    );
                }, grp);
            });
            frm.add_custom_button(__("Adjuntar XML y PDF"), () => {
                frappe.call({
                    method: "mexico_einvoice.payroll.attach_payroll_cfdi",
                    args: { salary_slip: frm.doc.name },
                    freeze: true,
                    callback() { frm.reload_doc(); },
                });
            }, grp);
        }
    },
});
