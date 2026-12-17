# Copyright (c) 2026, Frappe and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt

from project_contracting.project_contracting.utils import (
	as_new_doc,
	get_billed_qty_map,
	get_boq_chain,
	get_completed_qty_map,
	get_previous_billed_value,
	update_boq_progress,
	validate_boq_is_current,
)


class RunningAccountBill(Document):
	def validate(self):
		validate_boq_is_current(self.project_boq)
		boq = frappe.get_doc("Project BOQ", self.project_boq)
		self.project = boq.project
		self.customer = boq.customer
		self.company = boq.company
		self.currency = boq.currency
		self.validate_billing_basis()
		self.calculate()
		if flt(self.retention_percent) and not self.retention_account:
			self.retention_account = frappe.get_cached_value(
				"Company", self.company, "retention_receivable_account"
			)
		self.set_status()

	def validate_billing_basis(self):
		other_basis = frappe.db.get_value(
			"Running Account Bill",
			{
				"project_boq": ["in", get_boq_chain(self.project_boq)],
				"docstatus": 1,
				"billing_basis": ["!=", self.billing_basis],
				"name": ["!=", self.name],
			},
		)
		if other_basis:
			frappe.throw(
				_(
					"RA Bill {0} for this BOQ uses a different billing basis. All RA Bills of a BOQ must use the same basis."
				).format(other_basis)
			)

	@frappe.whitelist()
	def set_items_from_boq(self):
		"""Load approved work that is not billed yet: Completed Qty - Billed Qty."""
		boq = frappe.get_doc("Project BOQ", self.project_boq)
		completed = get_completed_qty_map(self.project_boq)
		billed = get_billed_qty_map(self.project_boq, exclude=self.name)
		self.set("items", [])
		for row in boq.items:
			pending = flt(completed.get(row.line_id)) - flt(billed.get(row.line_id))
			if pending <= 0:
				continue
			self.append(
				"items",
				{
					"boq_item": row.name,
					"line_id": row.line_id,
					"item_code": row.item_code,
					"item_name": row.item_name,
					"uom": row.uom,
					"boq_qty": row.qty,
					"completed_qty": completed.get(row.line_id),
					"previous_billed_qty": billed.get(row.line_id),
					"current_qty": pending,
					"rate": row.contract_rate,
				},
			)
		self.calculate()

	def calculate(self):
		boq = frappe.get_doc("Project BOQ", self.project_boq)
		self.contract_value = boq.quotation_value
		self.previous_billed_value = get_previous_billed_value(self.project_boq, exclude=self.name)

		if self.billing_basis == "Percentage of Contract":
			self.items = []
			self.cumulative_work_value = flt(
				flt(self.contract_value) * flt(self.work_completed_percent) / 100,
				self.precision("cumulative_work_value"),
			)
			self.current_bill_value = flt(self.cumulative_work_value - flt(self.previous_billed_value))
			if self.current_bill_value < 0:
				frappe.throw(_("Cumulative work value is less than the value already billed"))
		else:
			lines = {row.line_id: row for row in boq.items}
			completed = get_completed_qty_map(self.project_boq)
			billed = get_billed_qty_map(self.project_boq, exclude=self.name)
			current_total = 0.0
			seen = set()
			for row in self.items:
				line = lines.get(row.line_id)
				if not line:
					frappe.throw(_("Row {0}: line is not in BOQ {1}").format(row.idx, self.project_boq))
				if row.line_id in seen:
					frappe.throw(_("Row {0}: {1} appears more than once").format(row.idx, row.item_code))
				seen.add(row.line_id)
				row.boq_item = line.name
				row.item_code = line.item_code
				row.uom = line.uom
				row.boq_qty = line.qty
				row.rate = line.contract_rate
				row.completed_qty = flt(completed.get(row.line_id))
				row.previous_billed_qty = flt(billed.get(row.line_id))
				row.cumulative_billed_qty = row.previous_billed_qty + flt(row.current_qty)
				if flt(row.current_qty) < 0:
					frappe.throw(_("Row {0}: Current Bill Qty cannot be negative").format(row.idx))
				if row.cumulative_billed_qty > row.completed_qty + 0.0001:
					frappe.throw(
						_("Row {0}: {1} cannot bill {2}. Only {3} is approved and not yet billed.").format(
							row.idx,
							frappe.bold(row.item_code),
							row.current_qty,
							flt(row.completed_qty - row.previous_billed_qty),
						)
					)
				row.amount = flt(flt(row.current_qty) * flt(row.rate), row.precision("amount"))
				current_total += row.amount
			self.current_bill_value = current_total
			self.cumulative_work_value = flt(self.previous_billed_value) + current_total

		self.retention_amount = flt(
			self.current_bill_value * flt(self.retention_percent) / 100, self.precision("retention_amount")
		)
		self.net_amount = (
			flt(self.current_bill_value)
			- flt(self.retention_amount)
			- flt(self.advance_recovery)
			- flt(self.other_deductions)
		)

	def set_status(self, update=False):
		if self.docstatus == 0:
			status = "Draft"
		elif self.docstatus == 2:
			status = "Cancelled"
		elif self.sales_invoice:
			status = "Invoiced"
		else:
			status = "Submitted"
		if update:
			self.db_set("status", status, update_modified=False)
		else:
			self.status = status

	def before_submit(self):
		if self.billing_basis == "Measured Quantity":
			self.items = [row for row in self.items if flt(row.current_qty) > 0]
			for i, row in enumerate(self.items, start=1):
				row.idx = i
			self.calculate()
		if flt(self.current_bill_value) <= 0:
			frappe.throw(_("Nothing to bill"))
		self.bill_no = (
			frappe.db.count(
				"Running Account Bill",
				{"project_boq": ["in", get_boq_chain(self.project_boq)], "docstatus": 1},
			)
			+ 1
		)

	def on_submit(self):
		update_boq_progress(self.project_boq)

	def before_cancel(self):
		if self.sales_invoice and frappe.db.get_value("Sales Invoice", self.sales_invoice, "docstatus") == 1:
			frappe.throw(_("Cancel Sales Invoice {0} first").format(self.sales_invoice))
		later = frappe.db.get_value(
			"Running Account Bill",
			{
				"project_boq": ["in", get_boq_chain(self.project_boq)],
				"docstatus": 1,
				"bill_no": [">", self.bill_no],
			},
		)
		if later:
			frappe.throw(_("Cancel the later RA Bill {0} first").format(later))

	def on_cancel(self):
		self.set_status(update=True)
		update_boq_progress(self.project_boq)


@frappe.whitelist()
def make_sales_invoice(source_name: str) -> dict:
	ra = frappe.get_doc("Running Account Bill", source_name)
	ra.check_permission("read")
	if ra.docstatus != 1:
		frappe.throw(_("Submit the RA Bill first"))
	if ra.sales_invoice and frappe.db.get_value("Sales Invoice", ra.sales_invoice, "docstatus") != 2:
		frappe.throw(_("Sales Invoice {0} already exists for this RA Bill").format(ra.sales_invoice))

	si = frappe.new_doc("Sales Invoice")
	si.customer = ra.customer
	si.company = ra.company
	si.currency = ra.currency
	si.posting_date = ra.posting_date
	si.set_posting_time = 1
	si.project = ra.project
	si.project_boq = ra.project_boq
	si.ra_bill = ra.name
	si.ignore_pricing_rule = 1
	si.remarks = _("Running Account Bill {0} (RA-{1})").format(ra.name, ra.bill_no)

	if ra.billing_basis == "Percentage of Contract":
		item = frappe.get_cached_value("Company", ra.company, "contract_billing_item")
		if not item:
			frappe.throw(_("Set Contract Billing Item in Company {0}").format(ra.company))
		rows = [
			{
				"item_code": item,
				"qty": 1,
				"rate": ra.current_bill_value,
				"description": _("RA-{0}: work completed {1}% of contract value").format(
					ra.bill_no, flt(ra.work_completed_percent)
				),
			}
		]
	else:
		rows = [
			{"item_code": d.item_code, "qty": d.current_qty, "uom": d.uom, "rate": d.rate} for d in ra.items
		]
	for row in rows:
		row["project"] = ra.project
		si.append("items", row)

	si.run_method("set_missing_values")
	for si_row, row in zip(si.items, rows, strict=True):
		si_row.rate = row["rate"]
		si_row.price_list_rate = row["rate"]
		si_row.discount_percentage = 0
		si_row.margin_rate_or_amount = 0
		if row.get("description"):
			si_row.description = row["description"]
	si.run_method("calculate_taxes_and_totals")
	return as_new_doc(si)
