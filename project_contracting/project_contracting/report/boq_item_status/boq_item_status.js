// Copyright (c) 2026, Frappe and contributors
// For license information, please see license.txt

frappe.query_reports["BOQ Item Status"] = {
	filters: [
		{
			fieldname: "project_boq",
			label: __("Project BOQ"),
			fieldtype: "Link",
			options: "Project BOQ",
			reqd: 1,
			get_query: () => ({ filters: { docstatus: 1 } }),
		},
	],
	formatter(value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);
		if (column.fieldname === "material_variance" && data && data.material_variance < 0) {
			value = `<span style="color: var(--red-500)">${value}</span>`;
		}
		return value;
	},
};
