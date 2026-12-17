frappe.listview_settings["Project BOQ"] = {
	add_fields: ["status"],
	get_indicator(doc) {
		const colors = {
			Draft: "red",
			Submitted: "blue",
			Quoted: "orange",
			Contracted: "green",
			Revised: "gray",
			Completed: "green",
			Cancelled: "red",
		};
		return [__(doc.status), colors[doc.status] || "gray", "status,=," + doc.status];
	},
};
