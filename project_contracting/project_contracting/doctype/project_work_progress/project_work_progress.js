// Copyright (c) 2026, Frappe and contributors
// For license information, please see license.txt

frappe.ui.form.on("Project Work Progress", {
	setup(frm) {
		frm.set_query("project_boq", () => ({
			filters: { docstatus: 1, revised_boq: ["is", "not set"], project: ["is", "set"] },
		}));
	},

	refresh(frm) {
		if (frm.doc.docstatus === 0 && frm.doc.project_boq) {
			frm.add_custom_button(__("Get Pending BOQ Lines"), () => get_items(frm));
		}
		if (frm.doc.docstatus === 1) {
			frm.add_custom_button(__("RA Bill"), () => {
				frappe.call({
					method: "project_contracting.project_contracting.doctype.project_boq.project_boq.make_ra_bill",
					args: { source_name: frm.doc.project_boq },
					freeze: true,
					callback(r) {
						const doc = frappe.model.sync(r.message)[0];
						frappe.set_route("Form", doc.doctype, doc.name);
					},
				});
			}, __("Create"));
		}
	},

	project_boq(frm) {
		if (frm.doc.project_boq) get_items(frm);
	},
});

frappe.ui.form.on("Project Work Progress Item", {
	current_qty(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		row.cumulative_qty = flt(row.previous_qty) + flt(row.current_qty);
		row.balance_qty = flt(row.boq_qty) - row.cumulative_qty;
		row.current_value = flt(row.current_qty) * flt(row.contract_rate);
		frm.set_value(
			"total_value",
			(frm.doc.items || []).reduce((sum, d) => sum + flt(d.current_value), 0)
		);
		frm.refresh_field("items");
	},
});

function get_items(frm) {
	frm.call({ doc: frm.doc, method: "set_items_from_boq", freeze: true }).then(() => {
		frm.refresh_fields();
		frm.dirty();
	});
}
