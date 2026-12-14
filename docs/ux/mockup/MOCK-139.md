# Shared storage & migration (MOCK-139)

Captured 2026-12-14 from the RAMA workbench mockup (synthetic data). Reference only: the register and specs stay authoritative.

Subtitle: Interactive workbench · MOCK-139 · Team storage

![desktop](img/MOCK-139-desktop.jpg)

Mobile 390×844: [img/MOCK-139-mobile.jpg](img/MOCK-139-mobile.jpg)

## Sections
- Team workspace
- Preserve and merge existing browser records

## Tables
### Table 1
Columns: Area | Storage
- Module feedback | Shared database · target-module permissions apply
- Marketplace uploads | Shared database · M10 access required
- Users and module permissions | Shared database · Administrators manage access

## Actions
↗ Feedback · Refresh shared records · Storage & migration · Login & MFA · Workspace · User management · Download permitted shared data · Download selected recovery copy · Merge selected records into team storage

## Fields
Or select an earlier JSON feedback / import backup · maximum

## Related screens
SCR-120, SCR-076, SCR-002, REVIEW-CATALOGUE, MOCK-139, SCR-001, SCR-115

## Visible text
```text
Workspace
›
M01
›
Shared storage & migration
Team storage
Shared storage & migration
Interactive workbench · MOCK-139 · Team storage
M01
↗ Feedback
Shared team storage · user@example.test · Revision 3
Refresh shared records
Storage & migration
Login & MFA
Workspace
Team workspace
M01.13
Feedback and marketplace uploads are stored in the shared RAMA workspace. Each permitted team member sees the same records after refreshing. Module permissions are checked by the server.
Area	Storage
Module feedback	Shared database · target-module permissions apply
Marketplace uploads	Shared database · M10 access required
Users and module permissions	Shared database · Administrators manage access
B2B forms, stock and other demonstration workflows	Browser-only simulation
View preferences and scenario controls	Personal browser settings
Refresh shared records
Download permitted shared data
Last successful refresh: 2026-12-14T10:20:17.507Z · Shared revision 3
Preserve and merge existing browser records
M01.13
Each team member should open this page in the browser where their old feedback was recorded. We keep that original copy. Migration adds missing feedback and validated uploads to the shared workspace; exact duplicates are skipped and changed feedback versions are retained separately.
Selected source: This browser’s preserved records
Preserved feedback notes
0
Preserved upload batches
0
Download selected recovery copy
Merge selected records into team storage
Or select an earlier JSON feedback / import backup · maximum 5 MB
Selecting a backup only previews it. The merge button writes to shared storage. Existing records are never silently replaced. Conflicting uploaded transactions require review; fee completeness must be confirmed again after migration. Local demo invoices and inventory are not migrated.
M01.13 USER-SHARED-STORAGEAll · demo and uploaded sources · INR · Shared uploads & feedback
```
