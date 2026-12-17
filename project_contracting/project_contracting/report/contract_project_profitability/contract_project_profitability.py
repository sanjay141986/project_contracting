# Copyright (c) 2026, Frappe and contributors
# For license information, please see license.txt

"""Estimated (from the current BOQ revisions) vs actual cost and revenue, per project.

Actual cost sources, chosen so nothing is counted twice:
- Material: value of stock issued to the project (Stock Entry, Material Issue).
- Labour: costing amount of submitted Timesheets for the project.
- Other: expense GL entries tagged with the project, except those from Stock Entries
  (already counted as material), e.g. subcontractor and service Purchase Invoices.
"""

import frappe
from frappe import _
from frappe.query_builder.functions import Coalesce, Sum
from frappe.utils import flt


def execute(filters=None):
	filters = frappe._dict(filters or {})
	data = get_data(filters)
	return get_columns(), data, None, get_chart(data), get_summary(data)


def get_columns():
	cur = {"fieldtype": "Currency", "width": 125}
	return [
		{
			"fieldname": "project",
			"label": _("Project"),
			"fieldtype": "Link",
			"options": "Project",
			"width": 180,
		},
		{
			"fieldname": "customer",
			"label": _("Customer"),
			"fieldtype": "Link",
			"options": "Customer",
			"width": 140,
		},
		{"fieldname": "contract_value", "label": _("Contract Value"), **cur},
		{"fieldname": "est_material", "label": _("Est. Material"), **cur},
		{"fieldname": "act_material", "label": _("Actual Material"), **cur},
		{"fieldname": "est_labour", "label": _("Est. Labour"), **cur},
		{"fieldname": "act_labour", "label": _("Actual Labour"), **cur},
		{"fieldname": "est_other", "label": _("Est. Other"), **cur},
		{"fieldname": "act_other", "label": _("Actual Other"), **cur},
		{"fieldname": "est_cost", "label": _("Est. Total Cost"), **cur},
		{"fieldname": "act_cost", "label": _("Actual Total Cost"), **cur},
		{"fieldname": "est_profit", "label": _("Est. Gross Profit"), **cur},
		{"fieldname": "per_completed", "label": _("% Completed"), "fieldtype": "Percent", "width": 100},
		{"fieldname": "billed", "label": _("Billed (Revenue)"), **cur},
		{"fieldname": "pending_billing", "label": _("Completed, Not Billed"), **cur},
		{"fieldname": "outstanding", "label": _("Customer Outstanding"), **cur},
		{"fieldname": "retention_held", "label": _("Retention Held"), **cur},
		{
			"fieldname": "earned_profit",
			"label": _("Profit on Work Done (Completed Value - Actual Cost)"),
			**cur,
		},
		{"fieldname": "act_profit", "label": _("Billed - Actual Cost"), **cur},
	]


def get_data(filters):
	boq_filters = {"docstatus": 1, "revised_boq": ["is", "not set"], "project": ["is", "set"]}
	if filters.company:
		boq_filters["company"] = filters.company
	if filters.project:
		boq_filters["project"] = filters.project
	if filters.customer:
		boq_filters["customer"] = filters.customer

	boqs = frappe.get_all(
		"Project BOQ",
		filters=boq_filters,
		fields=[
			"project",
			"customer",
			"quotation_value",
			"total_material_cost",
			"total_labour_cost",
			"total_other_cost",
			"transportation",
			"site_supervision",
			"other_expenses",
			"completed_value",
			"billed_value",
		],
	)
	projects = {}
	for b in boqs:
		p = projects.setdefault(
			b.project,
			frappe._dict(
				project=b.project,
				customer=b.customer,
				contract_value=0.0,
				est_material=0.0,
				est_labour=0.0,
				est_other=0.0,
				completed_value=0.0,
			),
		)
		p.contract_value += flt(b.quotation_value)
		p.est_material += flt(b.total_material_cost)
		p.est_labour += flt(b.total_labour_cost)
		p.est_other += (
			flt(b.total_other_cost) + flt(b.transportation) + flt(b.site_supervision) + flt(b.other_expenses)
		)
		p.completed_value += flt(b.completed_value)

	if not projects:
		return []
	names = list(projects)
	material = actual_material(names)
	labour = actual_labour(names)
	other = actual_other(names)
	billing = billed(names)
	retention = retention_held(names)

	for name, p in projects.items():
		p.act_material = material.get(name, 0)
		p.act_labour = labour.get(name, 0)
		p.act_other = other.get(name, 0)
		p.est_cost = p.est_material + p.est_labour + p.est_other
		p.act_cost = p.act_material + p.act_labour + p.act_other
		p.est_profit = p.contract_value - p.est_cost
		p.per_completed = flt(p.completed_value / p.contract_value * 100, 2) if p.contract_value else 0
		p.billed = billing.get(name, {}).get("net", 0)
		p.outstanding = billing.get(name, {}).get("outstanding", 0)
		p.pending_billing = max(flt(p.completed_value - p.billed, 2), 0)
		p.earned_profit = flt(p.completed_value - p.act_cost, 2)
		p.retention_held = retention.get(name, 0)
		p.act_profit = p.billed - p.act_cost
	return list(projects.values())


def actual_material(projects):
	sed = frappe.qb.DocType("Stock Entry Detail")
	se = frappe.qb.DocType("Stock Entry")
	project = Coalesce(sed.project, se.project)
	rows = (
		frappe.qb.from_(sed)
		.join(se)
		.on(sed.parent == se.name)
		.select(project.as_("project"), Coalesce(Sum(sed.amount), 0).as_("amount"))
		.where(
			(se.docstatus == 1)
			& (se.purpose.isin(["Material Issue", "Material Consumption for Manufacture"]))
			& (sed.s_warehouse.isnotnull())
			& (project.isin(projects))
		)
		.groupby(project)
	).run(as_dict=True)
	return {r.project: flt(r.amount) for r in rows}


def actual_labour(projects):
	td = frappe.qb.DocType("Timesheet Detail")
	ts = frappe.qb.DocType("Timesheet")
	rows = (
		frappe.qb.from_(td)
		.join(ts)
		.on(td.parent == ts.name)
		.select(td.project, Coalesce(Sum(td.costing_amount), 0).as_("amount"))
		.where((ts.docstatus == 1) & (td.project.isin(projects)))
		.groupby(td.project)
	).run(as_dict=True)
	return {r.project: flt(r.amount) for r in rows}


def actual_other(projects):
	gle = frappe.qb.DocType("GL Entry")
	acc = frappe.qb.DocType("Account")
	rows = (
		frappe.qb.from_(gle)
		.join(acc)
		.on(gle.account == acc.name)
		.select(gle.project, Coalesce(Sum(gle.debit - gle.credit), 0).as_("amount"))
		.where(
			(gle.is_cancelled == 0)
			& (acc.root_type == "Expense")
			& (gle.voucher_type != "Stock Entry")
			& (gle.project.isin(projects))
		)
		.groupby(gle.project)
	).run(as_dict=True)
	return {r.project: flt(r.amount) for r in rows}


def billed(projects):
	si = frappe.qb.DocType("Sales Invoice")
	rows = (
		frappe.qb.from_(si)
		.select(
			si.project,
			Coalesce(Sum(si.base_net_total), 0).as_("net"),
			Coalesce(Sum(si.outstanding_amount), 0).as_("outstanding"),
		)
		.where((si.docstatus == 1) & (si.project.isin(projects)))
		.groupby(si.project)
	).run(as_dict=True)
	return {r.project: r for r in rows}


def retention_held(projects):
	accounts = [a for a in frappe.get_all("Company", pluck="retention_receivable_account") if a]
	if not accounts:
		return {}
	gle = frappe.qb.DocType("GL Entry")
	rows = (
		frappe.qb.from_(gle)
		.select(gle.project, Coalesce(Sum(gle.debit - gle.credit), 0).as_("amount"))
		.where((gle.is_cancelled == 0) & (gle.account.isin(accounts)) & (gle.project.isin(projects)))
		.groupby(gle.project)
	).run(as_dict=True)
	return {r.project: flt(r.amount) for r in rows}


def get_chart(data):
	if not data:
		return None
	return {
		"data": {
			"labels": [d.project for d in data],
			"datasets": [
				{"name": _("Est. Total Cost"), "values": [d.est_cost for d in data]},
				{"name": _("Actual Total Cost"), "values": [d.act_cost for d in data]},
				{"name": _("Billed"), "values": [d.billed for d in data]},
			],
		},
		"type": "bar",
		"fieldtype": "Currency",
	}


def get_summary(data):
	if not data:
		return []
	total = lambda key: sum(flt(d.get(key)) for d in data)  # noqa: E731
	return [
		{"label": _("Contract Value"), "value": total("contract_value"), "datatype": "Currency"},
		{"label": _("Billed"), "value": total("billed"), "datatype": "Currency"},
		{"label": _("Actual Cost"), "value": total("act_cost"), "datatype": "Currency"},
		{
			"label": _("Profit on Work Done"),
			"value": total("earned_profit"),
			"datatype": "Currency",
			"indicator": "Green" if total("earned_profit") >= 0 else "Red",
		},
		{"label": _("Completed, Not Billed"), "value": total("pending_billing"), "datatype": "Currency"},
		{"label": _("Retention Held"), "value": total("retention_held"), "datatype": "Currency"},
	]
