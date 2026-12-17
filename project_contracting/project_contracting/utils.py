"""Shared helpers: BOQ revision chains and progress / billing roll-ups.

A BOQ can be revised many times. Each revision keeps the `line_id` of every line it carries
over, so completed and billed quantities are summed by `line_id` across the whole chain. This
way a revision never loses the work that was measured or billed against an earlier revision.
"""

import frappe
from frappe import _
from frappe.utils import flt


def get_boq_chain(boq: str) -> list[str]:
	"""Return this BOQ and all its earlier revisions, newest first."""
	chain = []
	current = boq
	while current and current not in chain:
		chain.append(current)
		current = frappe.db.get_value("Project BOQ", current, "previous_boq")
	return chain


def validate_boq_is_current(boq: str):
	"""Block new progress or bills against a BOQ that is not submitted or is superseded."""
	docstatus, revised_boq = frappe.db.get_value("Project BOQ", boq, ["docstatus", "revised_boq"])
	if docstatus != 1:
		frappe.throw(_("Project BOQ {0} must be submitted").format(frappe.bold(boq)))
	if revised_boq:
		frappe.throw(
			_("Project BOQ {0} is superseded by revision {1}. Use the latest revision.").format(
				frappe.bold(boq), frappe.bold(revised_boq)
			)
		)


def get_completed_qty_map(boq: str, exclude: str | None = None) -> dict[str, float]:
	"""Approved completed quantity per line_id, across the revision chain."""
	return _sum_by_line("Project Work Progress", "Project Work Progress Item", "current_qty", boq, exclude)


def get_billed_qty_map(boq: str, exclude: str | None = None) -> dict[str, float]:
	"""Billed quantity per line_id, across the revision chain."""
	return _sum_by_line("Running Account Bill", "Running Account Bill Item", "current_qty", boq, exclude)


def _sum_by_line(parent_dt, child_dt, qty_field, boq, exclude=None):
	chain = get_boq_chain(boq)
	parent = frappe.qb.DocType(parent_dt)
	child = frappe.qb.DocType(child_dt)
	query = (
		frappe.qb.from_(child)
		.join(parent)
		.on(child.parent == parent.name)
		.select(child.line_id, frappe.query_builder.functions.Sum(child[qty_field]).as_("qty"))
		.where((parent.docstatus == 1) & (parent.project_boq.isin(chain)))
		.groupby(child.line_id)
	)
	if exclude:
		query = query.where(parent.name != exclude)
	return {row.line_id: flt(row.qty) for row in query.run(as_dict=True)}


def get_previous_billed_value(boq: str, exclude: str | None = None) -> float:
	"""Total value of submitted RA bills across the revision chain."""
	filters = {"project_boq": ["in", get_boq_chain(boq)], "docstatus": 1}
	if exclude:
		filters["name"] = ["!=", exclude]
	return flt(sum(frappe.get_all("Running Account Bill", filters=filters, pluck="current_bill_value")))


def update_boq_progress(boq: str):
	"""Recompute completed and billed figures on a BOQ and set its status."""
	doc = frappe.get_doc("Project BOQ", boq)
	completed = get_completed_qty_map(boq)
	billed = get_billed_qty_map(boq)

	completed_value = 0.0
	for row in doc.items:
		row.db_set(
			{"completed_qty": flt(completed.get(row.line_id)), "billed_qty": flt(billed.get(row.line_id))},
			update_modified=False,
		)
		completed_value += flt(completed.get(row.line_id)) * flt(row.contract_rate)

	billed_value = get_previous_billed_value(boq)
	base = flt(doc.quotation_value) or 1
	doc.db_set(
		{
			"completed_value": completed_value,
			"per_completed": min(flt(completed_value / base * 100, 2), 100),
			"billed_value": billed_value,
			"per_billed": min(flt(billed_value / base * 100, 2), 100),
		},
		update_modified=False,
	)
	doc.reload()
	doc.set_status(update=True)


def as_new_doc(doc) -> dict:
	"""Serialise an unsaved document so the desk opens it as a new, unsaved form."""
	doc.name = None
	doc.set("__islocal", 1)
	doc.set("__unsaved", 1)
	for child in doc.get_all_children():
		child.name = None
		child.parent = None
		child.set("__islocal", 1)
	return doc.as_dict()
