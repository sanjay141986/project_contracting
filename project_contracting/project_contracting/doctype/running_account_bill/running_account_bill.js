// Copyright (c) 2026, Frappe and contributors
// For license information, please see license.txt

frappe.ui.form.on("Running Account Bill", {
	setup(frm) {
		frm.set_query("project_boq", () => ({
			filters: { docstatus: 1, revised_boq: ["is", "not set"] },
		}));
		frm.set_query("retention_account", () => ({
			filters: { company: frm.doc.company, is_group: 0, root_type: "Asset" },
		}));
	},

	refresh(frm) {
		if (frm.doc.docstatus === 0 && frm.doc.project_boq && frm.doc.billing_basis === "Measured Quantity") {
			frm.add_custom_button(__("Get Approved Work"), () => get_items(frm));
		}
		if (frm.doc.docstatus === 1 && !frm.doc.sales_invoice) {
			frm.add_custom_button(
				__("Sales Invoice"),
				() => {
					frappe.call({
						method: "project_contracting.project_contracting.doctype.running_account_bill.running_account_bill.make_sales_invoice",
						args: { source_name: frm.doc.name },
						freeze: true,
						callback(r) {
							const doc = frappe.model.sync(r.message)[0];
							frappe.set_route("Form", doc.doctype, doc.name);
						},
					});
				},
				__("Create")
			);
			frm.page.set_inner_btn_group_as_primary(__("Create"));
		}
	},

	project_boq(frm) {
		if (!frm.doc.project_boq) return;
		frappe.db.get_value("Project BOQ", frm.doc.project_boq, "company").then(({ message }) => {
			if (!message) return;
			frappe.db
				.get_value("Company", message.company, [
					"retention_receivable_account",
					"default_retention_percent",
				])
				.then(({ message: c }) => {
					if (c && !frm.doc.retention_account) frm.set_value("retention_account", c.retention_receivable_account);
					if (c && !frm.doc.retention_percent) frm.set_value("retention_percent", c.default_retention_percent);
					get_items(frm);
				});
		});
	},

	billing_basis: (frm) => get_items(frm),
	work_completed_percent: (frm) => recalc(frm),
	retention_percent: (frm) => recalc(frm),
	advance_recovery: (frm) => recalc(frm),
	other_deductions: (frm) => recalc(frm),
});

frappe.ui.form.on("Running Account Bill Item", {
	current_qty: (frm) => recalc(frm),
	items_remove: (frm) => recalc(frm),
});

function get_items(frm) {
	if (!frm.doc.project_boq) return;
	frm.call({ doc: frm.doc, method: "set_items_from_boq", freeze: true }).then(() => {
		frm.refresh_fields();
		frm.dirty();
	});
}

// Server recalculates on save; this keeps the summary current while typing.
function recalc(frm) {
	const doc = frm.doc;
	if (doc.billing_basis === "Percentage of Contract") {
		doc.cumulative_work_value = flt((flt(doc.contract_value) * flt(doc.work_completed_percent)) / 100, 2);
		doc.current_bill_value = doc.cumulative_work_value - flt(doc.previous_billed_value);
	} else {
		let total = 0;
		(doc.items || []).forEach((row) => {
			row.cumulative_billed_qty = flt(row.previous_billed_qty) + flt(row.current_qty);
			row.amount = flt(flt(row.current_qty) * flt(row.rate), 2);
			total += row.amount;
		});
		doc.current_bill_value = total;
		doc.cumulative_work_value = flt(doc.previous_billed_value) + total;
	}
	doc.retention_amount = flt((doc.current_bill_value * flt(doc.retention_percent)) / 100, 2);
	doc.net_amount =
		flt(doc.current_bill_value) - doc.retention_amount - flt(doc.advance_recovery) - flt(doc.other_deductions);
	frm.refresh_fields();
}
