# Copyright (c) 2026, Frappe and contributors
# For license information, please see license.txt

"""Per item: BOQ vs purchased vs consumed vs completed vs billed."""

import frappe
from frappe import _
from frappe.query_builder.functions import Coalesce, Sum
from frappe.utils import flt


def execute(filters=None):
	filters = frappe._dict(filters or {})
	if not filters.project_boq:
		return get_columns(), []
	boq = frappe.get_doc("Project BOQ", filters.project_boq)
	boq.check_permission("read")
	return get_columns(), get_data(boq)


def get_columns():
	cur = {"fieldtype": "Currency", "width": 130}
	qty = {"fieldtype": "Float", "width": 110}
	return [
		{"fieldname": "item_code", "label": _("Item"), "fieldtype": "Link", "options": "Item", "width": 160},
		{"fieldname": "item_name", "label": _("Item Name"), "fieldtype": "Data", "width": 160},
		{"fieldname": "uom", "label": _("Unit"), "fieldtype": "Link", "options": "UOM", "width": 70},
		{"fieldname": "boq_qty", "label": _("BOQ Qty"), **qty},
		{"fieldname": "required_qty", "label": _("Required incl. Wastage"), **qty},
		{"fieldname": "requested_qty", "label": _("Requested"), **qty},
		{"fieldname": "ordered_qty", "label": _("Ordered"), **qty},
		{"fieldname": "received_qty", "label": _("Received"), **qty},
		{"fieldname": "consumed_qty", "label": _("Consumed"), **qty},
		{"fieldname": "completed_qty", "label": _("Work Completed"), **qty},
		{"fieldname": "billed_qty", "label": _("Billed"), **qty},
		{"fieldname": "balance_qty", "label": _("Balance to Complete"), **qty},
		{"fieldname": "pending_billing_qty", "label": _("Completed, Not Billed"), **qty},
		{"fieldname": "estimated_material_cost", "label": _("Estimated Material Cost"), **cur},
		{"fieldname": "actual_material_cost", "label": _("Actual Material Cost (Consumed)"), **cur},
		{"fieldname": "material_variance", "label": _("Material Variance"), **cur},
		{"fieldname": "contract_amount", "label": _("Contract Amount"), **cur},
		{"fieldname": "billed_amount", "label": _("Billed Amount"), **cur},
	]


def get_data(boq):
	rows = {}
	for line in boq.items:
		row = rows.setdefault(
			line.item_code,
			frappe._dict(
				item_code=line.item_code,
				item_name=line.item_name,
				uom=line.uom,
				boq_qty=0.0,
				required_qty=0.0,
				completed_qty=0.0,
				billed_qty=0.0,
				estimated_material_cost=0.0,
				contract_amount=0.0,
				billed_amount=0.0,
				is_stock_item=line.is_stock_item,
			),
		)
		row.boq_qty += flt(line.qty)
		row.required_qty += flt(line.qty) * (1 + flt(line.wastage_percent) / 100) if line.is_stock_item else 0
		row.completed_qty += flt(line.completed_qty)
		row.billed_qty += flt(line.billed_qty)
		row.estimated_material_cost += flt(line.material_amount)
		row.contract_amount += flt(line.contract_amount)
		row.billed_amount += flt(line.billed_qty) * flt(line.contract_rate)

	purchase = get_purchase_qty(boq.project, list(rows)) if boq.project else {}
	consumed = get_consumed(boq.project, list(rows)) if boq.project else {}

	out = []
	for item_code, row in rows.items():
		p = purchase.get(item_code, {})
		row.requested_qty = flt(p.get("requested"))
		row.ordered_qty = flt(p.get("ordered"))
		row.received_qty = flt(p.get("received"))
		c = consumed.get(item_code, {})
		row.consumed_qty = flt(c.get("qty"))
		row.actual_material_cost = flt(c.get("amount"))
		row.material_variance = row.estimated_material_cost - row.actual_material_cost
		row.balance_qty = row.boq_qty - row.completed_qty
		row.pending_billing_qty = row.completed_qty - row.billed_qty
		out.append(row)
	return out


def _sum_by_item(child_dt, parent_dt, qty_field, project, items, extra=None):
	child = frappe.qb.DocType(child_dt)
	parent = frappe.qb.DocType(parent_dt)
	query = (
		frappe.qb.from_(child)
		.join(parent)
		.on(child.parent == parent.name)
		.select(child.item_code, Coalesce(Sum(child[qty_field]), 0).as_("qty"))
		.where((parent.docstatus == 1) & (child.project == project) & (child.item_code.isin(items)))
		.groupby(child.item_code)
	)
	if extra is not None:
		query = query.where(extra(parent, child))
	return {r.item_code: flt(r.qty) for r in query.run(as_dict=True)}


def get_purchase_qty(project, items):
	"""Quantities in stock UOM."""
	if not items:
		return {}
	requested = _sum_by_item(
		"Material Request Item",
		"Material Request",
		"stock_qty",
		project,
		items,
		lambda p, c: p.material_request_type == "Purchase",
	)
	ordered = _sum_by_item("Purchase Order Item", "Purchase Order", "stock_qty", project, items)
	received = _sum_by_item("Purchase Receipt Item", "Purchase Receipt", "stock_qty", project, items)
	# Purchase Invoices with Update Stock also receive material.
	received_pi = _sum_by_item(
		"Purchase Invoice Item",
		"Purchase Invoice",
		"stock_qty",
		project,
		items,
		lambda p, c: p.update_stock == 1,
	)
	out = {}
	for item in items:
		out[item] = {
			"requested": requested.get(item, 0),
			"ordered": ordered.get(item, 0),
			"received": received.get(item, 0) + received_pi.get(item, 0),
		}
	return out


def get_consumed(project, items):
	if not items:
		return {}
	sed = frappe.qb.DocType("Stock Entry Detail")
	se = frappe.qb.DocType("Stock Entry")
	data = (
		frappe.qb.from_(sed)
		.join(se)
		.on(sed.parent == se.name)
		.select(
			sed.item_code,
			Coalesce(Sum(sed.transfer_qty), 0).as_("qty"),
			Coalesce(Sum(sed.amount), 0).as_("amount"),
		)
		.where(
			(se.docstatus == 1)
			& (se.purpose.isin(["Material Issue", "Material Consumption for Manufacture"]))
			& (sed.s_warehouse.isnotnull())
			& (Coalesce(sed.project, se.project) == project)
			& (sed.item_code.isin(items))
		)
		.groupby(sed.item_code)
	).run(as_dict=True)
	return {d.item_code: d for d in data}
