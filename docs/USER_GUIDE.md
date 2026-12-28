# DMSE Inventory — Role Guide & Operations Manual

## Role Quick Reference

- **Student**
  - Sign in using temporary credentials issued by your Technical Officer or Sys Admin and change your password on first login.
  - Scan any bottle QR code with your phone camera, handheld scanner, or enter the container code (`DMSE-CH-...`) at `/scan`.
  - Non-controlled chemicals deduct stock immediately and go to your lab's review queue.
  - Controlled chemicals are saved as `pending_chemist` and wait for Chemist confirmation before dispensing.

- **Lab Attendant (per lab)**
  - Receive new bottles, move bottles between storage locations, review student usage logs (`verify`, `correct`, `reject`), and run draft stock-takes in your assigned lab(s).

- **Technical Officer (per lab)**
  - All Lab Attendant capabilities in your assigned lab(s), plus stock adjustments, container quarantine/disposal, stock-take sign-off, lab location management, Excel/CSV import for your lab, and student account provisioning / password resets.

- **Chemist (department-wide)**
  - Manage the department chemical catalogue (CAS, GHS pictograms, density, storage compatibility rules, SDS documents, controlled substance flags).
  - Generate, print (A4 sticker-sheet PDFs with start-offset), and void/rotate bottle QR codes.
  - Confirm or reject pending controlled-chemical usage requests.
  - Access compliance alerts, controlled register exports (CSV/PDF), and department dashboards.

- **Academic Staff (department-wide)**
  - Read-only oversight of all labs, inventory, usage history, controlled register, and CSV/PDF report exports.

- **Sys Admin**
  - Manage labs, staff/student accounts, global roles, and per-lab `LabRole` assignments.

## Scheduled Backups & Alerts

- Daily PostgreSQL backup example:
  `pg_dump -U dmse -Fc dmse_inventory > backup_$(date +%F).dump`
- Daily compliance alert job (expiry + low stock):
  `python manage.py run_compliance_alerts --email`
