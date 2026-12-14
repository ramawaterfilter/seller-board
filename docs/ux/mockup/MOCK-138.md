# Marketplace uploads (MOCK-138)

Captured 2026-12-14 from the RAMA workbench mockup (synthetic data). Reference only: the register and specs stay authoritative.

Subtitle: Upload orders, refunds, fees and settlements. Validate before committing.

![desktop](img/MOCK-138-desktop.jpg)

Mobile 390×844: [img/MOCK-138-mobile.jpg](img/MOCK-138-mobile.jpg)

## Sections
- 1. Choose a report and upload
- Settlement linkage and field definitions
- 3. Import history
- 4. Settlement reconciliation

## Tables
### Table 1
Columns: Batch / file | Marketplace / account | Report / records | Created / state | Action
- No records match these filters.

### Table 2
Columns: Marketplace / account | Settlement / date | Deposit | Linked cash movements | Difference | State
- No records match these filters.

## Actions
Screen contract · ↗ Feedback · Refresh shared records · Storage & migration · Download blank template · Download example file · Validate file · Download import backup · View uploaded dashboard · View uploaded data in reports · View marketplace orders

## Fields
Marketplace Amazon Walmart · Account / store reference · Report type Orders Refunds Fees Settlements · UTF-8 CSV or TSV file · maximum 3 MB / 5,000 rows

## Related screens
SCR-120, SCR-076, SCR-002, REVIEW-CATALOGUE, MOCK-139

## Visible text
```text
Workspace
›
M10
›
Marketplace uploads
Manual phase
Marketplace uploads
Upload orders, refunds, fees and settlements. Validate before committing.
M10
Screen contract
↗ Feedback
Shared team storage · user@example.test · Revision 3
Refresh shared records
Storage & migration
Manual marketplace files only. Amazon and Walmart accounts are not connected. Shopify and B2B remain the main workspace. Uploaded records and import history are stored in the shared RAMA workspace. Permitted team members can view them after refreshing. Imported legal entities remain Unassigned until mapping is implemented. No data is sent to Amazon or Walmart.
1. Choose a report and upload
M10.10
Marketplace
Amazon
Walmart
Account / store reference
Report type
Orders
Refunds
Fees
Settlements
UTF-8 CSV or TSV file · maximum 3 MB / 5,000 rows
Use the normalized template below. Native Amazon/Walmart downloads are not accepted automatically; map the report columns into the template first. Amounts must be INR; foreign currency is blocked.
One row per order line. Gross and discounts exclude tax; tax is entered separately. COGS, shipping, ads and overhead are total costs for the line, not per unit. Blank costs mean unknown; enter 0 only when confirmed. Use fees_complete=no until all fee files are imported, then confirm fee coverage on the Orders batch in Import history. Use yes only for already-complete fees or verified zero fees; later fee uploads or undos invalidate that confirmation.
Settlement linkage and field definitions
Download blank template
Download example file
Validate file
3. Import history
M10.10
Download import backup
View uploaded dashboard
View uploaded data in reports
View marketplace orders
Batch / file	Marketplace / account	Report / records	Created / state	Action
No records match these filters.
0 active source records. Undo removes the batch from reporting and keeps the audit record. Changes are saved to the shared team database. Only Administrators may undo a batch. After uploading all fees, confirm fee coverage for each Orders batch. Any later fee upload or fee undo requires confirmation again.
4. Settlement reconciliation
M10.10
Marketplace / account	Settlement / date	Deposit	Linked cash movements	Difference	State
No records match these filters.
0 records have no settlement link. Review statement completeness and unlinked adjustments even when a deposit balances.
M10.10 USER-MARKETPLACE-UPLOADSAll · demo and uploaded sources · INR · Shared uploads & feedback
```
