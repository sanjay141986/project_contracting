"""Demo company and a full BOQ-to-RA-billing cycle, based on the sanitary and plumbing example.

	bench --site <site> execute project_contracting.setup.demo.setup_company
	bench --site <site> execute project_contracting.setup.demo.run_demo_flow

Both are safe to run again: existing records are reused.
"""

import frappe
from frappe.model.workflow import apply_workflow
from frappe.utils import add_days, nowdate

COMPANY = "ABC Plumbing Contractors"
ABBR = "APC"
CUSTOMER = "XYZ Builders"
SUPPLIERS = ["Metro Sanitary Supplies", "City Pipes and Fittings", "Swift Transport Services"]
PROJECT_TITLE = "XYZ Residency - Sanitary and Plumbing"

# item_code, item_name, group, uom, is_stock, valuation (purchase) rate
ITEMS = [
	("SAN-WC", "Water Closet", "Sanitary Fittings", "Nos", 1, 6500),
	("SAN-WB", "Wash Basin", "Sanitary Fittings", "Nos", 1, 2200),
	("SAN-TAP", "Bathroom Tap", "Sanitary Fittings", "Nos", 1, 500),
	("SAN-SHW", "Shower Set", "Sanitary Fittings", "Nos", 1, 1100),
	("SAN-HF", "Health Faucet", "Sanitary Fittings", "Nos", 1, 560),
	("PIPE-PVC", "PVC Water Supply Pipe", "Plumbing Pipes", "Rft", 1, 45),
	("PIPE-DRN", "Drainage Pipe", "Plumbing Pipes", "Rft", 1, 65),
	("SRV-INST", "Installation and Testing", "Contract Services", "LS", 0, 0),
	("SRV-CONTRACT", "Contract Work", "Contract Services", "Nos", 0, 0),
	("SRV-TRANSPORT", "Transportation Charges", "Contract Services", "Nos", 0, 0),
]

# item, qty take-off (floors, flats/floor, per flat) or qty, material, labour, other, margin %, wastage %
BOQ_LINES = [
	("SAN-WC", (5, 10, 1), 6500, 900, 350, 10, 0),
	("SAN-WB", (5, 10, 1), 2200, 450, 150, 25, 0),
	("SAN-TAP", (5, 10, 2), 500, 150, 30, 25, 5),
	("SAN-SHW", (5, 10, 1), 1100, 280, 60, 25, 4),
	("SAN-HF", (5, 10, 1), 560, 160, 40, 25, 4),
	("PIPE-PVC", 2000, 45, 18, 5, 25, 5),
	("PIPE-DRN", 1000, 65, 25, 6, 25, 5),
	("SRV-INST", 1, 0, 50000, 10000, 25, 0),
]


def setup_company():
	make_company()
	make_masters()
	boq = make_boq()
	frappe.db.commit()
	print(
		f"Company: {COMPANY}\nBOQ: {boq.name}  BOQ total {boq.boq_total}  quotation value {boq.quotation_value}"
	)


def make_company():
	if not frappe.db.exists("Company", COMPANY):
		frappe.get_doc(
			{
				"doctype": "Company",
				"company_name": COMPANY,
				"abbr": ABBR,
				"default_currency": "INR",
				"country": "India",
				"chart_of_accounts": "India - Chart of Accounts",
				"domain": "Services",
			}
		).insert()

	retention = f"Retention Receivable - {ABBR}"
	if not frappe.db.exists("Account", retention):
		parent = frappe.db.get_value(
			"Account", {"company": COMPANY, "is_group": 1, "account_name": "Loans and Advances (Assets)"}
		) or frappe.db.get_value(
			"Account", {"company": COMPANY, "is_group": 1, "account_name": "Current Assets"}
		)
		frappe.get_doc(
			{
				"doctype": "Account",
				"account_name": "Retention Receivable",
				"company": COMPANY,
				"parent_account": parent,
				"root_type": "Asset",
				"report_type": "Balance Sheet",
			}
		).insert()

	make_uoms()
	make_item_groups()
	make_item("SRV-CONTRACT", "Contract Work", "Contract Services", "Nos", 0, 0)
	frappe.db.set_value(
		"Company",
		COMPANY,
		{
			"retention_receivable_account": retention,
			"default_retention_percent": 5,
			"contract_billing_item": "SRV-CONTRACT",
		},
	)


def make_uoms():
	for uom, whole in (("Nos", 1), ("Rft", 0), ("LS", 1)):
		if not frappe.db.exists("UOM", uom):
			frappe.get_doc({"doctype": "UOM", "uom_name": uom, "must_be_whole_number": whole}).insert()


def make_item_groups():
	for group in ("Sanitary Fittings", "Plumbing Pipes", "Contract Services"):
		if not frappe.db.exists("Item Group", group):
			frappe.get_doc(
				{"doctype": "Item Group", "item_group_name": group, "parent_item_group": "All Item Groups"}
			).insert()


def make_item(code, name, group, uom, is_stock, rate):
	if frappe.db.exists("Item", code):
		return
	frappe.get_doc(
		{
			"doctype": "Item",
			"item_code": code,
			"item_name": name,
			"item_group": group,
			"stock_uom": uom,
			"is_stock_item": is_stock,
			"include_item_in_manufacturing": 0,
			"valuation_rate": rate,
			"standard_rate": 0,
			"description": name,
		}
	).insert()


def make_masters():
	for item in ITEMS:
		make_item(*item)
	if not frappe.db.exists("Customer", CUSTOMER):
		frappe.get_doc(
			{"doctype": "Customer", "customer_name": CUSTOMER, "customer_type": "Company"}
		).insert()
	for supplier in SUPPLIERS:
		if not frappe.db.exists("Supplier", supplier):
			frappe.get_doc(
				{"doctype": "Supplier", "supplier_name": supplier, "supplier_type": "Company"}
			).insert()
	if not frappe.db.exists("Activity Type", "Plumbing Labour"):
		frappe.get_doc(
			{
				"doctype": "Activity Type",
				"activity_type": "Plumbing Labour",
				"costing_rate": 450,
				"billing_rate": 0,
			}
		).insert()


def make_boq():
	existing = frappe.db.get_value(
		"Project BOQ", {"company": COMPANY, "title": PROJECT_TITLE, "docstatus": 1}
	)
	if existing:
		return frappe.get_doc("Project BOQ", existing)

	boq = frappe.new_doc("Project BOQ")
	boq.update(
		{
			"title": PROJECT_TITLE,
			"company": COMPANY,
			"customer": CUSTOMER,
			"building_name": "XYZ Residency",
			"total_floors": 5,
			"flats_per_floor": 10,
			"contract_type": "Material + Labour",
			"default_margin_percent": 10,
			"transportation": 25000,
			"site_supervision": 30000,
			"other_expenses": 15000,
			"project_margin_percent": 5,
			"terms": "<p>Rates are illustrative. GST extra as applicable. Retention 5% until handover.</p>",
		}
	)
	for item_code, qty, material, labour, other, margin, wastage in BOQ_LINES:
		uom = frappe.db.get_value("Item", item_code, "stock_uom")
		row = {
			"item_code": item_code,
			"uom": uom,
			"material_rate": material,
			"labour_rate": labour,
			"other_rate": other,
			"margin_percent": margin,
			"wastage_percent": wastage,
		}
		if isinstance(qty, tuple):
			row.update(calc_floors=qty[0], calc_units_per_floor=qty[1], calc_qty_per_unit=qty[2], qty=0)
		else:
			row["qty"] = qty
		boq.append("items", row)
	boq.insert()
	boq.submit()
	return boq


def run_demo_flow():
	"""Quotation -> Sales Order -> Project -> Material Request -> PO -> Receipt -> Issue -> Progress -> RA Bill -> Invoice."""
	from erpnext.buying.doctype.purchase_order.mapper import make_purchase_receipt
	from erpnext.selling.doctype.quotation.mapper import make_sales_order
	from erpnext.stock.doctype.material_request.mapper import make_purchase_order

	from project_contracting.project_contracting.doctype.project_boq import project_boq as boq_api
	from project_contracting.project_contracting.doctype.running_account_bill.running_account_bill import (
		make_sales_invoice,
	)

	boq = make_boq()
	log = []

	# 1. Project and project warehouse
	boq_api.make_project(boq.name)
	boq.reload()
	log.append(f"Project {boq.project}, warehouse {boq.project_warehouse}")

	# 2. Quotation at contract rates, then Sales Order
	if not boq.quotation:
		qtn = frappe.get_doc(boq_api.make_quotation(boq.name))
		qtn.insert()
		qtn.submit()
		log.append(f"Quotation {qtn.name}: net total {qtn.net_total}")
		so = make_sales_order(qtn.name)
		so.delivery_date = add_days(nowdate(), 180)
		for row in so.items:
			row.delivery_date = so.delivery_date
		so.insert()
		so.submit()
		log.append(f"Sales Order {so.name}")
	boq.reload()

	# 3. Material Request (BOQ qty + wastage), Purchase Orders per supplier, Purchase Receipts
	if not frappe.db.exists("Material Request", {"project_boq": boq.name, "docstatus": 1}):
		mr = frappe.get_doc(boq_api.make_material_request(boq.name))
		mr.insert()
		mr.submit()
		log.append(f"Material Request {mr.name}: " + ", ".join(f"{d.item_code} {d.qty}" for d in mr.items))

		for supplier, prefix in ((SUPPLIERS[0], "SAN-"), (SUPPLIERS[1], "PIPE-")):
			po = make_purchase_order(mr.name)
			po.supplier = supplier
			po.items = [d for d in po.items if d.item_code.startswith(prefix)]
			for d in po.items:
				d.rate = frappe.db.get_value("Item", d.item_code, "valuation_rate")
				d.schedule_date = add_days(nowdate(), 7)
			po.schedule_date = add_days(nowdate(), 7)
			po.insert()
			po.submit()
			pr = make_purchase_receipt(po.name)
			pr.insert()
			pr.submit()
			log.append(f"PO {po.name} -> PR {pr.name} ({supplier})")

	# 4. Issue materials used on floors 0-2 to the project (consumption)
	if not frappe.db.exists(
		"Stock Entry", {"project": boq.project, "docstatus": 1, "purpose": "Material Issue"}
	):
		se = frappe.get_doc(boq_api.make_material_issue(boq.name))
		issue = {
			"SAN-WC": 35,
			"SAN-WB": 33,
			"SAN-TAP": 70,
			"SAN-SHW": 35,
			"SAN-HF": 35,
			"PIPE-PVC": 1450,
			"PIPE-DRN": 720,
		}
		se.items = [d for d in se.items if d.item_code in issue]
		for d in se.items:
			d.qty = issue[d.item_code]
		se.insert()
		se.submit()
		log.append(f"Material Issue {se.name}: value {se.total_outgoing_value}")

	# 5. Measured work, floor by floor, approved through the workflow
	lines = {d.item_code: d for d in boq.items}
	measurements = [
		# floor: {item: qty}
		{
			"Ground Floor": {
				"SAN-WC": 10,
				"SAN-WB": 10,
				"SAN-TAP": 20,
				"SAN-SHW": 10,
				"SAN-HF": 10,
				"PIPE-PVC": 400,
				"PIPE-DRN": 200,
			},
			"First Floor": {
				"SAN-WC": 10,
				"SAN-WB": 10,
				"SAN-TAP": 20,
				"SAN-SHW": 10,
				"SAN-HF": 10,
				"PIPE-PVC": 400,
				"PIPE-DRN": 200,
			},
		},
		{
			"Second Floor": {
				"SAN-WC": 10,
				"SAN-WB": 8,
				"SAN-TAP": 20,
				"SAN-SHW": 10,
				"SAN-HF": 10,
				"PIPE-PVC": 400,
				"PIPE-DRN": 200,
			},
			"Third Floor": {
				"SAN-WC": 5,
				"SAN-WB": 5,
				"SAN-TAP": 10,
				"SAN-SHW": 5,
				"SAN-HF": 5,
				"PIPE-PVC": 200,
				"PIPE-DRN": 100,
			},
		},
	]
	progress = frappe.get_all(
		"Project Work Progress", {"project_boq": boq.name, "docstatus": 1}, pluck="name"
	)
	for i, floors in enumerate(measurements[len(progress) :], start=len(progress)):
		wp = frappe.new_doc("Project Work Progress")
		wp.project_boq = boq.name
		wp.posting_date = add_days(nowdate(), -30 + i * 15)
		wp.site_engineer = "Administrator"
		for floor, qtys in floors.items():
			for item_code, qty in qtys.items():
				wp.append(
					"items",
					{
						"line_id": lines[item_code].line_id,
						"item_code": item_code,
						"floor": floor,
						"current_qty": qty,
					},
				)
		wp.insert()
		apply_workflow(wp, "Submit for Approval")
		wp.reload()
		apply_workflow(wp, "Approve")
		wp.reload()
		log.append(
			f"Work Progress {wp.name} ({', '.join(floors)}): {wp.workflow_state}, value {wp.total_value}"
		)

		# 6. RA Bill for the first measurement only; the second stays as completed-not-billed
		if i == 0:
			ra = frappe.get_doc(boq_api.make_ra_bill(boq.name))
			ra.insert()
			ra.submit()
			log.append(
				f"RA Bill {ra.name} (RA-{ra.bill_no}): current {ra.current_bill_value}, "
				f"retention {ra.retention_amount}, net {ra.net_amount}"
			)
			si = frappe.get_doc(make_sales_invoice(ra.name))
			si.insert()
			si.submit()
			ra.reload()
			log.append(
				f"Sales Invoice {si.name}: {si.grand_total}; retention JE {ra.retention_journal_entry}"
			)

	# 7. Labour (timesheet) and other expenses (transport invoice) for actual costing
	if not frappe.db.exists("Timesheet", {"parent_project": boq.project, "docstatus": 1}):
		ts = frappe.new_doc("Timesheet")
		ts.company = COMPANY
		ts.parent_project = boq.project
		ts.append(
			"time_logs",
			{
				"activity_type": "Plumbing Labour",
				"project": boq.project,
				"from_time": f"{add_days(nowdate(), -20)} 09:00:00",
				"hours": 200,
				"costing_rate": 450,
			},
		)
		ts.insert()
		ts.submit()
		log.append(f"Timesheet {ts.name}: labour cost {ts.total_costing_amount}")

	if not frappe.db.exists("Purchase Invoice", {"supplier": SUPPLIERS[2], "docstatus": 1}):
		pi = frappe.new_doc("Purchase Invoice")
		pi.company = COMPANY
		pi.supplier = SUPPLIERS[2]
		pi.project = boq.project
		pi.append("items", {"item_code": "SRV-TRANSPORT", "qty": 1, "rate": 18000, "project": boq.project})
		pi.insert()
		pi.submit()
		log.append(f"Purchase Invoice {pi.name}: transport {pi.grand_total}")

	frappe.db.commit()
	boq.reload()
	log.append(
		f"BOQ {boq.name}: status {boq.status}, {boq.per_completed}% completed, {boq.per_billed}% billed"
	)
	print("\n".join(log))
