"""Document events on standard ERPNext doctypes that keep the BOQ in step."""

import frappe
from frappe import _
from frappe.utils import flt


def _ignore_links(doc, *doctypes):
	ignored = list(getattr(doc, "ignore_linked_doctypes", None) or [])
	doc.ignore_linked_doctypes = tuple(ignored + [d for d in doctypes if d not in ignored])


def _set_boq(boq, **values):
	doc = frappe.get_doc("Project BOQ", boq)
	doc.db_set(values, update_modified=False)
	doc.set_status(update=True)


# ------------------------------------------------------------------ Quotation
def quotation_on_submit(doc, method=None):
	if doc.get("project_boq"):
		_set_boq(doc.project_boq, quotation=doc.name)


def quotation_before_cancel(doc, method=None):
	if doc.get("project_boq"):
		_ignore_links(doc, "Project BOQ")


def quotation_on_cancel(doc, method=None):
	if (
		doc.get("project_boq")
		and frappe.db.get_value("Project BOQ", doc.project_boq, "quotation") == doc.name
	):
		_set_boq(doc.project_boq, quotation=None)


# ------------------------------------------------------------------ Sales Order
def sales_order_validate(doc, method=None):
	if doc.get("project_boq") and not doc.project:
		doc.project = frappe.db.get_value("Project BOQ", doc.project_boq, "project")


def sales_order_on_submit(doc, method=None):
	if not doc.get("project_boq"):
		return
	_set_boq(doc.project_boq, sales_order=doc.name)
	project = frappe.db.get_value("Project BOQ", doc.project_boq, "project")
	if project and not frappe.db.get_value("Project", project, "sales_order"):
		frappe.db.set_value("Project", project, "sales_order", doc.name)


def sales_order_before_cancel(doc, method=None):
	if doc.get("project_boq"):
		_ignore_links(doc, "Project BOQ")


def sales_order_on_cancel(doc, method=None):
	if (
		doc.get("project_boq")
		and frappe.db.get_value("Project BOQ", doc.project_boq, "sales_order") == doc.name
	):
		_set_boq(doc.project_boq, sales_order=None)


# ------------------------------------------------------------------ Sales Invoice
def sales_invoice_validate(doc, method=None):
	if not doc.get("ra_bill"):
		return
	ra = frappe.db.get_value(
		"Running Account Bill",
		doc.ra_bill,
		["docstatus", "customer", "sales_invoice", "project"],
		as_dict=True,
	)
	if ra.docstatus != 1:
		frappe.throw(_("RA Bill {0} is not submitted").format(doc.ra_bill))
	if ra.customer != doc.customer:
		frappe.throw(_("Customer must be {0}, as on RA Bill {1}").format(ra.customer, doc.ra_bill))
	if ra.sales_invoice and ra.sales_invoice != doc.name:
		if frappe.db.get_value("Sales Invoice", ra.sales_invoice, "docstatus") == 1:
			frappe.throw(_("RA Bill {0} is already invoiced in {1}").format(doc.ra_bill, ra.sales_invoice))
	if not doc.project:
		doc.project = ra.project


def sales_invoice_on_submit(doc, method=None):
	if not doc.get("ra_bill"):
		return
	ra = frappe.get_doc("Running Account Bill", doc.ra_bill)
	ra.db_set("sales_invoice", doc.name)
	if flt(ra.retention_amount) > 0:
		ra.db_set("retention_journal_entry", make_retention_journal_entry(doc, ra))
	ra.set_status(update=True)


def make_retention_journal_entry(si, ra) -> str:
	"""Move the retention from the customer's balance to the Retention Receivable account.

	The invoice is raised for the full work value (taxes apply on it). The customer then owes the
	invoice less the retention now, and the retention later, when the defect-liability period ends.
	"""
	if not ra.retention_account:
		frappe.throw(_("Set Retention Receivable Account on RA Bill {0}").format(ra.name))
	cost_center = si.cost_center or frappe.get_cached_value("Company", si.company, "cost_center")
	je = frappe.new_doc("Journal Entry")
	je.voucher_type = "Journal Entry"
	je.company = si.company
	je.posting_date = si.posting_date
	je.user_remark = _("Retention {0}% withheld on {1} (RA Bill {2})").format(
		flt(ra.retention_percent), si.name, ra.name
	)
	je.append(
		"accounts",
		{
			"account": ra.retention_account,
			"debit_in_account_currency": ra.retention_amount,
			"project": si.project,
			"cost_center": cost_center,
		},
	)
	je.append(
		"accounts",
		{
			"account": si.debit_to,
			"party_type": "Customer",
			"party": si.customer,
			"credit_in_account_currency": ra.retention_amount,
			"reference_type": "Sales Invoice",
			"reference_name": si.name,
			"project": si.project,
			"cost_center": cost_center,
		},
	)
	je.flags.ignore_permissions = True
	je.insert()
	je.submit()
	return je.name


def sales_invoice_before_cancel(doc, method=None):
	if not doc.get("ra_bill"):
		return
	_ignore_links(doc, "Running Account Bill", "Journal Entry")
	je = frappe.db.get_value("Running Account Bill", doc.ra_bill, "retention_journal_entry")
	# Unlink first: the Journal Entry's own cancel refuses while a submitted RA Bill links to it.
	frappe.db.set_value("Running Account Bill", doc.ra_bill, "retention_journal_entry", None)
	if je and frappe.db.get_value("Journal Entry", je, "docstatus") == 1:
		je_doc = frappe.get_doc("Journal Entry", je)
		je_doc.flags.ignore_permissions = True
		je_doc.cancel()


def sales_invoice_on_cancel(doc, method=None):
	if not doc.get("ra_bill"):
		return
	ra = frappe.get_doc("Running Account Bill", doc.ra_bill)
	if ra.sales_invoice == doc.name:
		ra.db_set({"sales_invoice": None, "retention_journal_entry": None})
		ra.set_status(update=True)
