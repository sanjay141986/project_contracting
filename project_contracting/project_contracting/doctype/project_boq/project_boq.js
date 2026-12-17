// Copyright (c) 2026, Frappe and contributors
// For license information, please see license.txt

const BOQ_METHOD = "project_contracting.project_contracting.doctype.project_boq.project_boq.";

frappe.ui.form.on("Project BOQ", {
	setup(frm) {
		frm.set_query("project", () => ({ filters: { company: frm.doc.company } }));
		frm.set_query("project_warehouse", () => ({
			filters: { company: frm.doc.company, is_group: 0 },
		}));
		frm.set_query("item_code", "items", () => ({ filters: { disabled: 0 } }));
	},

	refresh(frm) {
		if (frm.doc.docstatus !== 1) return;

		if (frm.doc.revised_boq) {
			frm.dashboard.set_headline_alert(
				__("Superseded by revision {0}", [frm.doc.revised_boq.bold()]),
				"orange"
			);
			return;
		}

		const create = __("Create");
		if (!frm.doc.project) {
			frm.add_custom_button(__("Project"), () => make_project(frm), create);
		}
		if (!frm.doc.quotation) {
			frm.add_custom_button(__("Quotation"), () => open_mapped(frm, "make_quotation"), create);
		}
		if (frm.doc.project) {
			if (frm.doc.contract_type !== "Labour Only") {
				frm.add_custom_button(__("Material Request"), () => material_request_dialog(frm), create);
				frm.add_custom_button(
					__("Material Issue (Consumption)"),
					() => open_mapped(frm, "make_material_issue"),
					create
				);
			}
			frm.add_custom_button(__("Work Progress"), () => open_mapped(frm, "make_work_progress"), create);
		}
		frm.add_custom_button(__("RA Bill"), () => open_mapped(frm, "make_ra_bill"), create);
		frm.page.set_inner_btn_group_as_primary(create);

		frm.add_custom_button(__("Revise BOQ"), () => {
			frappe.confirm(
				__("Create a new revision of this BOQ? Completed and billed quantities carry over."),
				() => open_mapped(frm, "make_revision")
			);
		});

		const view = __("View");
		frm.add_custom_button(
			__("BOQ Item Status"),
			() => frappe.set_route("query-report", "BOQ Item Status", { project_boq: frm.doc.name }),
			view
		);
		if (frm.doc.project) {
			frm.add_custom_button(
				__("Project Profitability"),
				() =>
					frappe.set_route("query-report", "Contract Project Profitability", {
						company: frm.doc.company,
						project: frm.doc.project,
					}),
				view
			);
		}
	},

	default_margin_percent(frm) {
		(frm.doc.items || []).forEach((row) => {
			if (!row.margin_percent) row.margin_percent = frm.doc.default_margin_percent;
		});
		calculate(frm);
	},

	total_floors: (frm) => set_total_flats(frm),
	flats_per_floor: (frm) => set_total_flats(frm),
	contract_type: (frm) => calculate(frm),
	transportation: (frm) => calculate(frm),
	site_supervision: (frm) => calculate(frm),
	other_expenses: (frm) => calculate(frm),
	project_margin_percent: (frm) => calculate(frm),
});

frappe.ui.form.on("Project BOQ Item", {
	items_add(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		row.margin_percent = frm.doc.default_margin_percent;
		row.wastage_percent = frm.doc.default_wastage_percent;
		frm.refresh_field("items");
	},
	item_code(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		if (!row.item_code) return;
		frappe.db
			.get_value("Item", row.item_code, ["stock_uom", "description", "valuation_rate"])
			.then(({ message }) => {
				if (!message) return;
				if (!row.uom) frappe.model.set_value(cdt, cdn, "uom", message.stock_uom);
				if (!row.description) frappe.model.set_value(cdt, cdn, "description", message.description);
				if (!row.material_rate && message.valuation_rate && frm.doc.contract_type !== "Labour Only") {
					frappe.model.set_value(cdt, cdn, "material_rate", message.valuation_rate);
				}
			});
	},
	calc_floors: (frm, cdt, cdn) => calculate(frm),
	calc_units_per_floor: (frm, cdt, cdn) => calculate(frm),
	calc_qty_per_unit: (frm, cdt, cdn) => calculate(frm),
	qty: (frm) => calculate(frm),
	material_rate: (frm) => calculate(frm),
	labour_rate: (frm) => calculate(frm),
	other_rate: (frm) => calculate(frm),
	margin_percent: (frm) => calculate(frm),
	items_remove: (frm) => calculate(frm),
});

function set_total_flats(frm) {
	frm.set_value("total_flats", cint(frm.doc.total_floors) * cint(frm.doc.flats_per_floor));
}

// Mirrors ProjectBOQ.calculate() on the server, so the user sees totals as they type.
function calculate(frm) {
	const doc = frm.doc;
	let material = 0,
		labour = 0,
		other = 0,
		margin = 0,
		total = 0;

	(doc.items || []).forEach((row) => {
		if (flt(row.calc_floors) && flt(row.calc_units_per_floor) && flt(row.calc_qty_per_unit)) {
			row.qty = flt(row.calc_floors) * flt(row.calc_units_per_floor) * flt(row.calc_qty_per_unit);
		}
		if (row.margin_percent == null) row.margin_percent = flt(doc.default_margin_percent);
		if (row.wastage_percent == null) row.wastage_percent = flt(doc.default_wastage_percent);
		if (doc.contract_type === "Labour Only") row.material_rate = 0;
		if (doc.contract_type === "Material Only") row.labour_rate = 0;
		row.direct_rate = flt(row.material_rate) + flt(row.labour_rate) + flt(row.other_rate);
		row.margin_amount = flt((row.direct_rate * flt(row.margin_percent)) / 100, 2);
		row.selling_rate = flt(row.direct_rate + row.margin_amount, 2);
		row.amount = flt(flt(row.qty) * row.selling_rate, 2);
		row.material_amount = flt(row.qty) * flt(row.material_rate);
		row.labour_amount = flt(row.qty) * flt(row.labour_rate);
		row.other_amount = flt(row.qty) * flt(row.other_rate);
		material += row.material_amount;
		labour += row.labour_amount;
		other += row.other_amount;
		margin += flt(row.qty) * row.margin_amount;
		total += row.amount;
	});

	doc.total_material_cost = material;
	doc.total_labour_cost = labour;
	doc.total_other_cost = other;
	doc.total_direct_cost = material + labour + other;
	doc.total_margin = margin;
	doc.boq_total = total;
	doc.subtotal =
		total + flt(doc.transportation) + flt(doc.site_supervision) + flt(doc.other_expenses);
	doc.project_margin_amount = flt((doc.subtotal * flt(doc.project_margin_percent)) / 100, 2);
	doc.quotation_value = flt(doc.subtotal + doc.project_margin_amount, 2);

	const factor = total ? doc.quotation_value / total : 1;
	(doc.items || []).forEach((row) => {
		row.contract_rate = flt(row.selling_rate * factor, 2);
		row.contract_amount = flt(flt(row.qty) * row.contract_rate, 2);
	});
	const items = doc.items || [];
	const difference = flt(
		doc.quotation_value - items.reduce((sum, row) => sum + flt(row.contract_amount), 0),
		2
	);
	if (difference && items.length && total) {
		const row = items.reduce((a, b) => (flt(b.qty) < flt(a.qty) ? b : a));
		row.contract_rate = flt(row.contract_rate + difference / flt(row.qty), 2);
		row.contract_amount = flt(flt(row.qty) * row.contract_rate, 2);
	}
	frm.refresh_fields();
}

function open_mapped(frm, method, args = {}) {
	frappe.call({
		method: BOQ_METHOD + method,
		args: { source_name: frm.doc.name, ...args },
		freeze: true,
		callback(r) {
			if (!r.message) return;
			const doc = frappe.model.sync(r.message)[0];
			frappe.set_route("Form", doc.doctype, doc.name);
		},
	});
}

function make_project(frm) {
	frappe.call({
		method: BOQ_METHOD + "make_project",
		args: { source_name: frm.doc.name },
		freeze: true,
		callback(r) {
			if (r.message) {
				frappe.show_alert({ message: __("Project {0} created", [r.message]), indicator: "green" });
				frm.reload_doc();
			}
		},
	});
}

function material_request_dialog(frm) {
	const dialog = new frappe.ui.Dialog({
		title: __("Material Requirement"),
		size: "extra-large",
		fields: [
			{
				fieldname: "stock_warehouse",
				fieldtype: "Link",
				options: "Warehouse",
				label: __("Also use free stock in warehouse"),
				description: __(
					"Optional. Choose a warehouse that holds stock not bought for this project. Leave empty to avoid counting received stock twice."
				),
				get_query: () => ({ filters: { company: frm.doc.company, is_group: 0 } }),
				onchange: () => load(),
			},
			{ fieldname: "preview", fieldtype: "HTML" },
		],
		primary_action_label: __("Create Material Request"),
		primary_action(values) {
			dialog.hide();
			open_mapped(frm, "make_material_request", { stock_warehouse: values.stock_warehouse || null });
		},
	});

	function load() {
		frappe.call({
			method: BOQ_METHOD + "get_material_requirement",
			args: {
				source_name: frm.doc.name,
				stock_warehouse: dialog.get_value("stock_warehouse") || null,
			},
			callback(r) {
				const rows = (r.message || [])
					.map(
						(d) => `<tr>
							<td>${frappe.utils.escape_html(d.item_name || d.item_code)}</td>
							<td>${frappe.utils.escape_html(d.uom)}</td>
							<td class="text-right">${format_number(d.boq_qty)}</td>
							<td class="text-right">${format_number(d.required_qty)}</td>
							<td class="text-right">${format_number(d.already_requested)}</td>
							<td class="text-right">${format_number(d.available_stock)}</td>
							<td class="text-right"><b>${format_number(d.to_purchase)}</b></td>
						</tr>`
					)
					.join("");
				dialog.fields_dict.preview.$wrapper.html(`
					<table class="table table-bordered table-sm">
						<thead><tr>
							<th>${__("Item")}</th><th>${__("Unit")}</th>
							<th class="text-right">${__("BOQ Qty")}</th>
							<th class="text-right">${__("Required (incl. wastage)")}</th>
							<th class="text-right">${__("Already Requested / Ordered")}</th>
							<th class="text-right">${__("Free Stock")}</th>
							<th class="text-right">${__("To Purchase")}</th>
						</tr></thead>
						<tbody>${rows || `<tr><td colspan="7">${__("No materials")}</td></tr>`}</tbody>
					</table>`);
			},
		});
	}

	dialog.show();
	load();
}
