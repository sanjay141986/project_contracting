# Copyright (c) 2026, Frappe and contributors
# For license information, please see license.txt

from collections import defaultdict

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt

from project_contracting.project_contracting.utils import (
	get_completed_qty_map,
	update_boq_progress,
	validate_boq_is_current,
)


class ProjectWorkProgress(Document):
	def validate(self):
		validate_boq_is_current(self.project_boq)
		boq = frappe.get_doc("Project BOQ", self.project_boq)
		self.project = boq.project
		self.customer = boq.customer
		self.company = boq.company
		if not self.project:
			frappe.throw(_("Link a Project to BOQ {0} first").format(self.project_boq))
		self.calculate()

	@frappe.whitelist()
	def set_items_from_boq(self):
		"""Load the BOQ lines that still have work to complete."""
		boq = frappe.get_doc("Project BOQ", self.project_boq)
		completed = get_completed_qty_map(self.project_boq, exclude=self.name)
		self.set("items", [])
		for row in boq.items:
			if self.floor and row.floor and row.floor != self.floor:
				continue
			done = flt(completed.get(row.line_id))
			if done >= flt(row.qty):
				continue
			self.append(
				"items",
				{
					"boq_item": row.name,
					"line_id": row.line_id,
					"item_code": row.item_code,
					"item_name": row.item_name,
					"floor": row.floor or self.floor,
					"uom": row.uom,
					"boq_qty": row.qty,
					"previous_qty": done,
					"current_qty": 0,
					"contract_rate": row.contract_rate,
				},
			)
		self.calculate()

	def calculate(self):
		boq = frappe.get_doc("Project BOQ", self.project_boq)
		lines = {row.line_id: row for row in boq.items}
		completed = get_completed_qty_map(self.project_boq, exclude=self.name)

		# The same BOQ line may be measured on several rows, for example one per floor.
		running = defaultdict(float)
		self.total_value = 0
		for row in self.items:
			line = lines.get(row.line_id)
			if not line:
				frappe.throw(_("Row {0}: line is not in BOQ {1}").format(row.idx, self.project_boq))
			if flt(row.current_qty) < 0:
				frappe.throw(_("Row {0}: Current Completed Qty cannot be negative").format(row.idx))
			row.boq_item = line.name
			row.item_code = line.item_code
			row.uom = line.uom
			row.boq_qty = line.qty
			row.contract_rate = line.contract_rate
			row.previous_qty = flt(completed.get(row.line_id)) + running[row.line_id]
			running[row.line_id] += flt(row.current_qty)
			row.cumulative_qty = row.previous_qty + flt(row.current_qty)
			row.balance_qty = flt(row.boq_qty) - row.cumulative_qty
			if row.balance_qty < -0.0001:
				frappe.throw(
					_(
						"Row {0}: {1} completed quantity {2} exceeds the BOQ quantity {3}. Revise the BOQ for extra work."
					).format(row.idx, frappe.bold(row.item_code), row.cumulative_qty, row.boq_qty)
				)
			row.current_value = flt(
				flt(row.current_qty) * flt(row.contract_rate), row.precision("current_value")
			)
			self.total_value += row.current_value

	def before_submit(self):
		self.items = [row for row in self.items if flt(row.current_qty) > 0]
		if not self.items:
			frappe.throw(_("Enter Current Completed Qty in at least one row"))
		for i, row in enumerate(self.items, start=1):
			row.idx = i
		self.calculate()
		self.approved_by = frappe.session.user

	def on_submit(self):
		update_boq_progress(self.project_boq)

	def before_cancel(self):
		validate_boq_is_current(self.project_boq)
		self.validate_not_billed()

	def on_cancel(self):
		update_boq_progress(self.project_boq)

	def validate_not_billed(self):
		"""Completed quantity cannot drop below what has already been billed."""
		from project_contracting.project_contracting.utils import get_billed_qty_map

		completed = get_completed_qty_map(self.project_boq, exclude=self.name)
		billed = get_billed_qty_map(self.project_boq)
		for row in self.items:
			if flt(billed.get(row.line_id)) > flt(completed.get(row.line_id)) + 0.0001:
				frappe.throw(
					_(
						"Cannot cancel: {0} is already billed beyond the remaining completed quantity. Cancel the RA Bill first."
					).format(frappe.bold(row.item_code))
				)
