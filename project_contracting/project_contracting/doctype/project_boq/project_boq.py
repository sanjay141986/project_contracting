# Copyright (c) 2026, Frappe and contributors
# For license information, please see license.txt

import math

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import add_days, cint, flt, nowdate

from project_contracting.project_contracting.utils import as_new_doc, update_boq_progress


class ProjectBOQ(Document):
	def validate(self):
		if not self.currency:
			self.currency = frappe.get_cached_value("Company", self.company, "default_currency")
		self.total_flats = cint(self.total_floors) * cint(self.flats_per_floor)
		self.validate_project()
		self.set_line_ids()
		self.calculate()
		self.validate_revision_quantities()
		self.set_status()

	def validate_project(self):
		if self.project:
			project_company = frappe.db.get_value("Project", self.project, "company")
			if project_company and project_company != self.company:
				frappe.throw(_("Project {0} belongs to company {1}").format(self.project, project_company))

	def set_line_ids(self):
		for row in self.items:
			if not row.line_id:
				row.line_id = frappe.generate_hash(length=10)

	def calculate(self):
		"""Rate analysis: Direct Cost = Material + Labour + Other; Selling Rate = Direct Cost + Margin."""
		labour_only = self.contract_type == "Labour Only"
		material_only = self.contract_type == "Material Only"
		totals = dict.fromkeys(("material", "labour", "other", "margin", "amount"), 0.0)

		for row in self.items:
			if flt(row.calc_floors) and flt(row.calc_units_per_floor) and flt(row.calc_qty_per_unit):
				row.qty = flt(row.calc_floors) * flt(row.calc_units_per_floor) * flt(row.calc_qty_per_unit)
			if flt(row.qty) <= 0:
				frappe.throw(_("Row {0}: Quantity must be greater than 0").format(row.idx))
			if labour_only:
				row.material_rate = 0
			if material_only:
				row.labour_rate = 0
			if row.margin_percent is None:
				row.margin_percent = flt(self.default_margin_percent)
			if row.wastage_percent is None:
				row.wastage_percent = flt(self.default_wastage_percent)

			row.direct_rate = flt(row.material_rate) + flt(row.labour_rate) + flt(row.other_rate)
			row.margin_amount = flt(
				row.direct_rate * flt(row.margin_percent) / 100, row.precision("margin_amount")
			)
			row.selling_rate = flt(row.direct_rate + row.margin_amount, row.precision("selling_rate"))
			row.amount = flt(row.qty * row.selling_rate, row.precision("amount"))
			row.material_amount = flt(row.qty * flt(row.material_rate), row.precision("amount"))
			row.labour_amount = flt(row.qty * flt(row.labour_rate), row.precision("amount"))
			row.other_amount = flt(row.qty * flt(row.other_rate), row.precision("amount"))

			totals["material"] += row.material_amount
			totals["labour"] += row.labour_amount
			totals["other"] += row.other_amount
			totals["margin"] += flt(row.qty * row.margin_amount)
			totals["amount"] += row.amount

		self.total_material_cost = totals["material"]
		self.total_labour_cost = totals["labour"]
		self.total_other_cost = totals["other"]
		self.total_direct_cost = totals["material"] + totals["labour"] + totals["other"]
		self.total_margin = totals["margin"]
		self.boq_total = totals["amount"]

		self.subtotal = (
			flt(self.boq_total)
			+ flt(self.transportation)
			+ flt(self.site_supervision)
			+ flt(self.other_expenses)
		)
		self.project_margin_amount = flt(
			self.subtotal * flt(self.project_margin_percent) / 100, self.precision("project_margin_amount")
		)
		self.quotation_value = flt(
			self.subtotal + self.project_margin_amount, self.precision("quotation_value")
		)

		# Spread project-level charges and margin over the lines, so that billing every line in
		# full at its contract rate adds up to the quotation value.
		load_factor = (self.quotation_value / self.boq_total) if self.boq_total else 1
		for row in self.items:
			row.contract_rate = flt(row.selling_rate * load_factor, row.precision("contract_rate"))
			row.contract_amount = flt(row.qty * row.contract_rate, row.precision("contract_amount"))

		# Rounding each rate leaves a small difference. Put it on the line with the smallest
		# quantity (ideally a lump-sum line of qty 1), where it can be absorbed exactly.
		difference = flt(self.quotation_value - sum(flt(r.contract_amount) for r in self.items), 2)
		if difference and self.items and self.boq_total:
			row = min(self.items, key=lambda r: flt(r.qty))
			row.contract_rate = flt(
				row.contract_rate + difference / flt(row.qty), row.precision("contract_rate")
			)
			row.contract_amount = flt(row.qty * row.contract_rate, row.precision("contract_amount"))

	def validate_revision_quantities(self):
		for row in self.items:
			done = max(flt(row.completed_qty), flt(row.billed_qty))
			if done and flt(row.qty) < done:
				frappe.throw(
					_(
						"Row {0}: Quantity {1} cannot be less than the quantity already completed or billed ({2})"
					).format(row.idx, row.qty, done)
				)

	def set_status(self, update=False):
		if self.docstatus == 0:
			status = "Draft"
		elif self.docstatus == 2:
			status = "Cancelled"
		elif self.revised_boq:
			status = "Revised"
		elif flt(self.per_completed) >= 100 and flt(self.per_billed) >= 100:
			status = "Completed"
		elif self.sales_order:
			status = "Contracted"
		elif self.quotation:
			status = "Quoted"
		else:
			status = "Submitted"
		if update:
			self.db_set("status", status, update_modified=False)
		else:
			self.status = status

	def on_submit(self):
		if self.previous_boq:
			previous = frappe.get_doc("Project BOQ", self.previous_boq)
			if previous.revised_boq:
				frappe.throw(_("{0} is already revised by {1}").format(previous.name, previous.revised_boq))
			previous.db_set("revised_boq", self.name)
			previous.set_status(update=True)
		update_boq_progress(self.name)

	def on_cancel(self):
		if self.previous_boq:
			previous = frappe.get_doc("Project BOQ", self.previous_boq)
			if previous.revised_boq == self.name:
				previous.db_set("revised_boq", None)
				previous.set_status(update=True)
		self.set_status(update=True)

	def get_material_lines(self):
		"""Lines the contractor has to buy: stock items, unless it is a labour-only contract."""
		if self.contract_type == "Labour Only":
			return []
		return [row for row in self.items if row.is_stock_item]


def _get_doc(source_name: str) -> ProjectBOQ:
	doc = frappe.get_doc("Project BOQ", source_name)
	doc.check_permission("read")
	if doc.docstatus != 1:
		frappe.throw(_("Submit the Project BOQ first"))
	return doc


def _require_project(doc):
	if not doc.project:
		frappe.throw(_("Link a Project to BOQ {0} first (use Create > Project)").format(doc.name))


@frappe.whitelist()
def make_revision(source_name: str) -> dict:
	"""Copy a submitted BOQ into a new draft revision. Completed and billed figures carry over."""
	source = _get_doc(source_name)
	if source.revised_boq:
		frappe.throw(_("{0} is already revised by {1}").format(source.name, source.revised_boq))
	doc = frappe.copy_doc(source)
	doc.previous_boq = source.name
	doc.revision_no = cint(source.revision_no) + 1
	doc.quotation = source.quotation
	doc.sales_order = source.sales_order
	for new_row, old_row in zip(doc.items, source.items, strict=True):
		new_row.line_id = old_row.line_id
		new_row.completed_qty = old_row.completed_qty
		new_row.billed_qty = old_row.billed_qty
	return as_new_doc(doc)


@frappe.whitelist()
def make_project(source_name: str) -> str:
	"""Create a Project (and a project warehouse) for the BOQ and link both back to it."""
	doc = _get_doc(source_name)
	if doc.project:
		return doc.project

	project = frappe.new_doc("Project")
	project.project_name = doc.title
	project.company = doc.company
	project.customer = doc.customer
	project.sales_order = doc.sales_order
	project.expected_start_date = nowdate()
	project.estimated_costing = (
		flt(doc.total_direct_cost)
		+ flt(doc.transportation)
		+ flt(doc.site_supervision)
		+ flt(doc.other_expenses)
	)
	project.insert()

	doc.db_set("project", project.name)
	if not doc.project_warehouse:
		doc.db_set("project_warehouse", make_project_warehouse(doc.company, doc.title))
	if doc.sales_order:
		frappe.db.set_value("Sales Order", doc.sales_order, "project", project.name)
	return project.name


def make_project_warehouse(company: str, title: str) -> str:
	abbr = frappe.get_cached_value("Company", company, "abbr")
	name = f"{title} - {abbr}"
	if frappe.db.exists("Warehouse", name):
		return name
	parent = frappe.db.get_value(
		"Warehouse", {"company": company, "is_group": 1, "parent_warehouse": ["is", "not set"]}
	)
	wh = frappe.new_doc("Warehouse")
	wh.warehouse_name = title
	wh.company = company
	wh.parent_warehouse = parent
	wh.insert()
	return wh.name


@frappe.whitelist()
def make_quotation(source_name: str) -> dict:
	"""Quotation with one line per BOQ line, priced at the contract rate."""
	doc = _get_doc(source_name)
	qtn = frappe.new_doc("Quotation")
	qtn.quotation_to = "Customer"
	qtn.party_name = doc.customer
	qtn.company = doc.company
	qtn.currency = doc.currency
	qtn.transaction_date = nowdate()
	qtn.project_boq = doc.name
	qtn.ignore_pricing_rule = 1
	qtn.tc_name = None
	qtn.terms = doc.terms
	for row in doc.items:
		qtn.append(
			"items",
			{
				"item_code": row.item_code,
				"item_name": row.item_name,
				"description": _line_description(row),
				"qty": row.qty,
				"uom": row.uom,
				"rate": row.contract_rate,
				"price_list_rate": row.contract_rate,
			},
		)
	qtn.run_method("set_missing_values")
	for qtn_row, boq_row in zip(qtn.items, doc.items, strict=True):
		qtn_row.rate = boq_row.contract_rate
		qtn_row.price_list_rate = boq_row.contract_rate
		qtn_row.discount_percentage = 0
		qtn_row.margin_rate_or_amount = 0
	qtn.run_method("calculate_taxes_and_totals")
	return as_new_doc(qtn)


def _line_description(row) -> str:
	parts = [row.description or row.item_name or row.item_code]
	if row.floor:
		parts.append(_("Floor / Area: {0}").format(row.floor))
	if row.remarks:
		parts.append(row.remarks)
	return "<br>".join(parts)


@frappe.whitelist()
def get_material_requirement(source_name: str, stock_warehouse: str | None = None) -> list[dict]:
	"""Purchase requirement per item.

	Purchase Requirement = BOQ Qty x (1 + Wastage %) - Already Requested / Ordered - Available Stock

	"Already requested / ordered" counts submitted Purchase Material Requests for the project, plus
	Purchase Orders for the project that were not made from a Material Request. Stock received
	against those orders is therefore never counted twice. `stock_warehouse` is optional: give it
	only for a warehouse that holds free stock not bought for this project.
	"""
	doc = _get_doc(source_name)
	_require_project(doc)
	from erpnext.stock.get_item_details import get_conversion_factor

	required = {}
	for row in doc.get_material_lines():
		stock_uom = frappe.get_cached_value("Item", row.item_code, "stock_uom")
		must_be_whole = cint(frappe.get_cached_value("UOM", row.uom, "must_be_whole_number"))
		cf = flt(get_conversion_factor(row.item_code, row.uom).get("conversion_factor")) or 1
		entry = required.setdefault(
			row.item_code,
			frappe._dict(
				item_code=row.item_code,
				item_name=row.item_name,
				uom=row.uom,
				stock_uom=stock_uom,
				conversion_factor=cf,
				boq_qty=0.0,
				required_qty=0.0,
				whole=must_be_whole,
			),
		)
		if row.uom != entry.uom:
			cf_row = flt(get_conversion_factor(row.item_code, row.uom).get("conversion_factor")) or 1
			factor = cf_row / entry.conversion_factor
		else:
			factor = 1
		entry.boq_qty += flt(row.qty) * factor
		entry.required_qty += flt(row.qty) * factor * (1 + flt(row.wastage_percent) / 100)

	out = []
	for entry in required.values():
		if entry.whole:
			entry.required_qty = math.ceil(round(entry.required_qty, 6))
		requested_stock_qty = _get_requested_stock_qty(doc.project, entry.item_code)
		entry.already_requested = flt(requested_stock_qty / entry.conversion_factor, 3)
		entry.available_stock = 0.0
		if stock_warehouse:
			actual = flt(
				frappe.db.get_value(
					"Bin", {"item_code": entry.item_code, "warehouse": stock_warehouse}, "actual_qty"
				)
			)
			entry.available_stock = flt(max(actual, 0) / entry.conversion_factor, 3)
		entry.to_purchase = max(
			flt(entry.required_qty - entry.already_requested - entry.available_stock, 3), 0
		)
		if entry.whole:
			entry.to_purchase = math.ceil(round(entry.to_purchase, 6))
		out.append(entry)
	return out


def _get_requested_stock_qty(project: str, item_code: str) -> float:
	mr = frappe.qb.DocType("Material Request")
	mri = frappe.qb.DocType("Material Request Item")
	from frappe.query_builder.functions import Coalesce, Sum

	requested = (
		frappe.qb.from_(mri)
		.join(mr)
		.on(mri.parent == mr.name)
		.select(Coalesce(Sum(mri.stock_qty), 0))
		.where(
			(mr.docstatus == 1)
			& (mr.material_request_type == "Purchase")
			& (mr.status != "Stopped")
			& (mri.project == project)
			& (mri.item_code == item_code)
		)
	).run()[0][0]

	po = frappe.qb.DocType("Purchase Order")
	poi = frappe.qb.DocType("Purchase Order Item")
	ordered_direct = (
		frappe.qb.from_(poi)
		.join(po)
		.on(poi.parent == po.name)
		.select(Coalesce(Sum(poi.stock_qty), 0))
		.where(
			(po.docstatus == 1)
			& (po.status != "Closed")
			& (poi.project == project)
			& (poi.item_code == item_code)
			& ((poi.material_request.isnull()) | (poi.material_request == ""))
		)
	).run()[0][0]
	return flt(requested) + flt(ordered_direct)


@frappe.whitelist()
def make_material_request(source_name: str, stock_warehouse: str | None = None) -> dict:
	doc = _get_doc(source_name)
	lines = [d for d in get_material_requirement(source_name, stock_warehouse) if flt(d.to_purchase) > 0]
	if not lines:
		frappe.throw(_("All materials for this BOQ are already requested or ordered"))

	mr = frappe.new_doc("Material Request")
	mr.material_request_type = "Purchase"
	mr.company = doc.company
	mr.transaction_date = nowdate()
	mr.schedule_date = add_days(nowdate(), 7)
	mr.set_warehouse = doc.project_warehouse
	mr.project_boq = doc.name
	for line in lines:
		mr.append(
			"items",
			{
				"item_code": line.item_code,
				"item_name": line.item_name,
				"qty": line.to_purchase,
				"uom": line.uom,
				"stock_uom": line.stock_uom,
				"conversion_factor": line.conversion_factor,
				"schedule_date": mr.schedule_date,
				"warehouse": doc.project_warehouse,
				"project": doc.project,
			},
		)
	mr.run_method("set_missing_values")
	return as_new_doc(mr)


@frappe.whitelist()
def make_material_issue(source_name: str) -> dict:
	"""Stock Entry that issues materials from the project warehouse to the project (consumption)."""
	doc = _get_doc(source_name)
	_require_project(doc)
	if not doc.project_warehouse:
		frappe.throw(_("Set a Project Warehouse on the BOQ first"))

	se = frappe.new_doc("Stock Entry")
	se.stock_entry_type = "Material Issue"
	se.purpose = "Material Issue"
	se.company = doc.company
	se.project = doc.project
	se.from_warehouse = doc.project_warehouse
	seen = set()
	for row in doc.get_material_lines():
		if row.item_code in seen:
			continue
		seen.add(row.item_code)
		actual = flt(
			frappe.db.get_value(
				"Bin", {"item_code": row.item_code, "warehouse": doc.project_warehouse}, "actual_qty"
			)
		)
		if actual <= 0:
			continue
		se.append(
			"items",
			{
				"item_code": row.item_code,
				"qty": actual,
				"s_warehouse": doc.project_warehouse,
				"project": doc.project,
				"uom": frappe.get_cached_value("Item", row.item_code, "stock_uom"),
				"conversion_factor": 1,
			},
		)
	if not se.items:
		frappe.throw(_("There is no stock of BOQ materials in {0}").format(doc.project_warehouse))
	se.run_method("set_missing_values")
	return as_new_doc(se)


@frappe.whitelist()
def make_work_progress(source_name: str) -> dict:
	doc = _get_doc(source_name)
	_require_project(doc)
	wp = frappe.new_doc("Project Work Progress")
	wp.project_boq = doc.name
	wp.project = doc.project
	wp.customer = doc.customer
	wp.company = doc.company
	wp.set_items_from_boq()
	return as_new_doc(wp)


@frappe.whitelist()
def make_ra_bill(source_name: str) -> dict:
	doc = _get_doc(source_name)
	ra = frappe.new_doc("Running Account Bill")
	ra.project_boq = doc.name
	ra.project = doc.project
	ra.customer = doc.customer
	ra.company = doc.company
	ra.currency = doc.currency
	ra.retention_account = frappe.get_cached_value("Company", doc.company, "retention_receivable_account")
	ra.retention_percent = flt(frappe.get_cached_value("Company", doc.company, "default_retention_percent"))
	ra.set_items_from_boq()
	ra.calculate()
	return as_new_doc(ra)
