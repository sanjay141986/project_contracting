// Copyright (c) 2026, Frappe and contributors
// For license information, please see license.txt

frappe.query_reports["Measurement Book"] = {
	filters: [
		{
			fieldname: "project_boq",
			label: __("Project BOQ"),
			fieldtype: "Link",
			options: "Project BOQ",
			reqd: 1,
			get_query: () => ({ filters: { docstatus: 1 } }),
		},
		{ fieldname: "from_date", label: __("From Date"), fieldtype: "Date" },
		{ fieldname: "to_date", label: __("To Date"), fieldtype: "Date" },
	],
};
