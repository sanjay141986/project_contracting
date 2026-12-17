import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

WORKFLOW_NAME = "Project Work Progress Approval"


def get_custom_fields():
	boq_link = {
		"fieldname": "project_boq",
		"label": "Project BOQ",
		"fieldtype": "Link",
		"options": "Project BOQ",
		"read_only": 1,
		"print_hide": 1,
	}
	return {
		"Quotation": [{**boq_link, "insert_after": "order_type"}],
		"Sales Order": [{**boq_link, "insert_after": "order_type"}],
		"Material Request": [{**boq_link, "insert_after": "material_request_type"}],
		"Sales Invoice": [
			{**boq_link, "insert_after": "project"},
			{
				"fieldname": "ra_bill",
				"label": "Running Account Bill",
				"fieldtype": "Link",
				"options": "Running Account Bill",
				"read_only": 1,
				"print_hide": 1,
				"no_copy": 1,
				"insert_after": "project_boq",
			},
		],
		"Company": [
			{
				"fieldname": "contracting_section",
				"label": "Project Contracting",
				"fieldtype": "Section Break",
				"insert_after": "default_finance_book",
				"collapsible": 1,
			},
			{
				"fieldname": "retention_receivable_account",
				"label": "Retention Receivable Account",
				"fieldtype": "Link",
				"options": "Account",
				"insert_after": "contracting_section",
				"description": "Asset account that holds retention withheld by customers on RA Bills",
			},
			{
				"fieldname": "default_retention_percent",
				"label": "Default Retention %",
				"fieldtype": "Percent",
				"insert_after": "retention_receivable_account",
			},
			{
				"fieldname": "contracting_column_break",
				"fieldtype": "Column Break",
				"insert_after": "default_retention_percent",
			},
			{
				"fieldname": "contract_billing_item",
				"label": "Contract Billing Item",
				"fieldtype": "Link",
				"options": "Item",
				"insert_after": "contracting_column_break",
				"description": "Service item used on Sales Invoices for percentage-of-contract RA Bills",
			},
		],
	}


def setup():
	create_custom_fields(get_custom_fields(), update=True)
	make_role()
	make_workflow()


def before_install():
	make_role()


def after_install():
	setup()


def after_migrate():
	setup()


def make_role():
	if not frappe.db.exists("Role", "Site Engineer"):
		frappe.get_doc({"doctype": "Role", "role_name": "Site Engineer", "desk_access": 1}).insert(
			ignore_permissions=True
		)


def make_workflow():
	"""Draft -> Pending Approval -> Approved (submitted) / Rejected -> Draft."""
	if frappe.db.exists("Workflow", WORKFLOW_NAME):
		return

	states = {"Draft": "Warning", "Pending Approval": "Primary", "Approved": "Success", "Rejected": "Danger"}
	for state, style in states.items():
		if not frappe.db.exists("Workflow State", state):
			frappe.get_doc(
				{"doctype": "Workflow State", "workflow_state_name": state, "style": style}
			).insert(ignore_permissions=True)
	for action in ("Submit for Approval", "Approve", "Reject", "Rework"):
		if not frappe.db.exists("Workflow Action Master", action):
			frappe.get_doc({"doctype": "Workflow Action Master", "workflow_action_name": action}).insert(
				ignore_permissions=True
			)

	frappe.get_doc(
		{
			"doctype": "Workflow",
			"workflow_name": WORKFLOW_NAME,
			"document_type": "Project Work Progress",
			"workflow_state_field": "workflow_state",
			"is_active": 1,
			"send_email_alert": 0,
			"states": [
				{"state": "Draft", "doc_status": "0", "allow_edit": "Projects User"},
				{"state": "Pending Approval", "doc_status": "0", "allow_edit": "Site Engineer"},
				{"state": "Approved", "doc_status": "1", "allow_edit": "Site Engineer"},
				{"state": "Rejected", "doc_status": "0", "allow_edit": "Projects User"},
			],
			"transitions": [
				{
					"state": "Draft",
					"action": "Submit for Approval",
					"next_state": "Pending Approval",
					"allowed": "Projects User",
					"allow_self_approval": 1,
				},
				{
					"state": "Pending Approval",
					"action": "Approve",
					"next_state": "Approved",
					"allowed": "Site Engineer",
					"allow_self_approval": 1,
				},
				{
					"state": "Pending Approval",
					"action": "Reject",
					"next_state": "Rejected",
					"allowed": "Site Engineer",
					"allow_self_approval": 1,
				},
				{
					"state": "Rejected",
					"action": "Rework",
					"next_state": "Draft",
					"allowed": "Projects User",
					"allow_self_approval": 1,
				},
			],
		}
	).insert(ignore_permissions=True)
