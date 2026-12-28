# DMSE Inventory

Multi-lab chemical and laboratory inventory management system for a university department, forked from [GreaterWMS](https://github.com/GreaterWMS/GreaterWMS) (Apache License 2.0).

## Features

- **Role-Based Access & Multi-Role Union:** Student, Lab Attendant (per lab), Technical Officer (per lab), Chemist (department-wide), Academic Staff (department-wide read-only), and Sys Admin.
- **QR Code Bottle Identification:** Chemist generates & prints A4 sticker-sheet PDFs (`avery_l7160` / `a4_2x5` with sheet offset) and can void/rotate labels.
- **Student Self-Logging & Approval Flows:**
  - **Non-controlled chemicals:** Immediate atomic deduction + append-only ledger entry, followed by TO/Lab Attendant review (`verify`, `correct`, `reject`).
  - **Controlled chemicals:** Saved as `pending_chemist`; stock is deducted only after Chemist confirmation.
- **Compliance & Oversight:** GHS pictograms, SDS uploads/links & age audit, storage compatibility rules (`allowed` / `warn` / `block`), daily expiry & low-stock alerts, controlled chemical register (CSV/PDF), stock-take audits, ECharts dashboards, and Excel/CSV bulk import.
- **Account Provisioning:** Single & bulk CSV student provisioning with cryptographically random passwords, printable credential-slip PDFs, and mandatory first-login password change.
- **Broader Lab Inventory:** Equipment asset tracking, calibration dates, and borrow/return workflows.

## Local Development

### Backend
```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py seed_dmse_demo
pytest
python manage.py runserver
```

### Frontend (Vue 3 / Quasar 2 / Vite PWA)
```bash
cd app
npm install
npm run build   # builds into app/dist/spa (served by Django)
# or npm run dev for hot-reloading on http://localhost:5173
```

## Production Deployment (Docker + PostgreSQL + HTTPS)

1. Copy `.env.example` to `.env` and configure `DJANGO_SECRET_KEY`, `POSTGRES_PASSWORD`, `PUBLIC_BASE_URL`, and SMTP settings.
2. Place TLS certificates at `./certs/fullchain.pem` and `./certs/privkey.pem` (required for phone browser camera scanning).
3. Run:
   ```bash
   docker compose up -d --build
   ```
4. See [docs/USER_GUIDE.md](docs/USER_GUIDE.md) for role instructions and backup commands.

## License

Licensed under the Apache License 2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE).
