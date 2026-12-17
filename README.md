### Project Contracting

BOQ, measured work progress, Running Account (RA) billing and project profitability for
project-based contracting businesses (plumbing, sanitary, electrical, HVAC, flooring, painting
and so on), built on ERPNext.

### The cycle

| Step | Document | Notes |
|---|---|---|
| Enquiry | Lead / Opportunity | Standard ERPNext |
| Estimation | **Project BOQ** | Quantity take-off (floors x units x qty), rate analysis (material + labour + other + margin), project-level charges and margin |
| Quotation | Quotation | *Create > Quotation* on the BOQ. Lines are priced at the **contract rate** |
| Contract | Sales Order | Made from the Quotation as usual. The BOQ status becomes *Contracted* |
| Project | Project + warehouse | *Create > Project* on the BOQ |
| Procurement | Material Request > RFQ / Supplier Quotation > Purchase Order > Purchase Receipt > Purchase Invoice | *Create > Material Request* adds wastage and subtracts what is already requested or ordered |
| Consumption | Stock Entry (Material Issue) | *Create > Material Issue* issues from the project warehouse to the project |
| Labour | Timesheet | Standard ERPNext, against the project |
| Measurement | **Project Work Progress** | Floor-wise measured quantity. Workflow: Draft > Pending Approval > Approved (Site Engineer) |
| Billing | **Running Account Bill** > Sales Invoice | Bills only approved, not-yet-billed work. Supports retention |
| Profitability | **Contract Project Profitability** report | Estimated vs actual material, labour and other cost; billed, pending billing, retention, outstanding |

### Calculations

**Project BOQ (per line)**

- Quantity = Floors x Units per Floor x Qty per Unit (when all three are given)
- Direct Cost = Material Rate + Labour Rate + Other Charges
- Selling Rate = Direct Cost + Overhead & Profit %
- Amount = Quantity x Selling Rate

**Project BOQ (header)**

- Subtotal = BOQ Total + Transportation + Site Supervision + Other Expenses
- Quotation Value = Subtotal + Additional Project Margin %
- Contract Rate = Selling Rate x (Quotation Value / BOQ Total). This spreads the project-level
  charges over the lines, so billing every line in full adds up to the Quotation Value. The
  rounding difference goes to the line with the smallest quantity.

**Material Request**

- Purchase Requirement = BOQ Qty x (1 + Wastage %) - Already Requested / Ordered - Free Stock
- "Already requested / ordered" is submitted Purchase Material Requests for the project plus
  project Purchase Orders not made from a Material Request. Received stock is therefore not
  counted twice. "Free stock" is optional: a warehouse that holds stock *not* bought for this project.
- Quantities are rounded up for units that must be whole numbers (Nos).

**RA Bill**

- *Measured Quantity* basis: Current Qty = Approved Completed Qty - Previously Billed Qty, at the
  contract rate. Example: 50 WC in BOQ, 35 approved, 20 billed: RA bill takes 15.
- *Percentage of Contract* basis: Current = Contract Value x Cumulative % - Previous Bills. The
  Sales Invoice uses the Company's *Contract Billing Item*.
- Retention = Current Bill Value x Retention %. Net = Current - Retention - Advance Recovery - Other Deductions.
- The Sales Invoice is raised for the full work value. On submit, a Journal Entry moves the
  retention from the customer's balance to the *Retention Receivable* account, so the customer
  outstanding is the net amount.

### BOQ revisions and extra work

*Revise BOQ* copies a submitted BOQ into a new draft (revision no. + 1). Change quantities or
rates, or add lines for variation orders. On submit the old BOQ becomes *Revised*. Every line
keeps a hidden Line ID across revisions, so completed and billed quantities carry over. Progress
and RA Bills are only allowed against the latest revision.

### Contract types

- *Material + Labour*: full flow.
- *Labour Only*: material rates are forced to 0; no Material Request or Material Issue.
- *Material Only*: labour rates are forced to 0.

### Setup

1. Install: `bench --site <site> install-app project_contracting`
2. In **Company > Project Contracting**, set *Retention Receivable Account* (an asset account),
   *Default Retention %* and, for percentage billing, *Contract Billing Item*.
3. Give site engineers the **Site Engineer** role (approves Project Work Progress).

### Demo data

```bash
bench --site <site> execute project_contracting.setup.demo.setup_company
bench --site <site> execute project_contracting.setup.demo.run_demo_flow
```

This creates *ABC Plumbing Contractors* with the 50-flat sanitary and plumbing example (BOQ total
11,88,750, quotation value 13,21,687.50). It then runs the cycle: quotation, sales order, material
request (with wastage), purchase orders and receipts, material issue, two floor-wise measurements,
one RA bill with 5% retention and its Sales Invoice, a timesheet, and a transport invoice.

### Not covered yet

- GST: use India Compliance or a Sales Taxes template on the Quotation and Sales Invoice.
- Subcontractor work orders and subcontractor RA bills (use Purchase Orders and Purchase Invoices for the project for now).
- Releasing retention after the defect-liability period (a Journal Entry: Dr Debtors, Cr Retention Receivable).
- Price escalation clauses.

### License

mit
