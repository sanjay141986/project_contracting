# Copyright (c) 2026, Frappe and contributors
# For license information, please see license.txt

"""Approved completed quantity by floor (rows) and item (columns) for one BOQ."""

import frappe
from frappe import _
from frappe.utils import flt

from project_contracting.project_contracting.utils import get_boq_chain


def execute(filters=None):
	filters = frappe._dict(filters or {})
	if not filters.project_boq:
		return [], []
	frappe.get_doc("Project BOQ", filters.project_boq).check_permission("read")

	conditions = {"docstatus": 1, "project_boq": ["in", get_boq_chain(filters.project_boq)]}
	if filters.from_date and filters.to_date:
		conditions["posting_date"] = ["between", [filters.from_date, filters.to_date]]
	entries = frappe.get_all(
		"Project Work Progress", filters=conditions, pluck="name", order_by="posting_date asc, creation asc"
	)
	rows = (
		frappe.get_all(
			"Project Work Progress Item",
			filters={"parent": ["in", entries], "parenttype": "Project Work Progress"},
			fields=["parent", "idx", "floor", "item_code", "current_qty"],
		)
		if entries
		else []
	)

	items = []
	for line in frappe.get_all(
		"Project BOQ Item",
		filters={"parent": filters.project_boq},
		fields=["item_code", "item_name"],
		order_by="idx",
	):
		if line.item_code not in [i.item_code for i in items]:
			items.append(line)

	columns = [{"fieldname": "floor", "label": _("Floor / Area"), "fieldtype": "Data", "width": 160}]
	for item in items:
		columns.append(
			{
				"fieldname": frappe.scrub(item.item_code),
				"label": item.item_name or item.item_code,
				"fieldtype": "Float",
				"width": 130,
			}
		)

	order = {name: i for i, name in enumerate(entries)}
	rows.sort(key=lambda r: (order[r.parent], r.idx))
	data = {}
	for row in rows:
		floor = row.floor or _("Not specified")
		entry = data.setdefault(floor, {"floor": floor})
		key = frappe.scrub(row.item_code)
		entry[key] = flt(entry.get(key)) + flt(row.current_qty)
	return columns, list(data.values())
