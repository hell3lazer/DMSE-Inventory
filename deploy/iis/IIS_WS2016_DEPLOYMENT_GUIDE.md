# DMSE Inventory — Windows Server 2016 Datacenter Deployment Guide (IIS + Waitress + PostgreSQL 16)

This guide deploys **DMSE Inventory** on **Windows Server 2016 Datacenter** (NT 10.0 Build 14393) so it runs on `localhost` and over the local LAN with HTTPS (required for mobile phone camera QR scanning).

## Architecture

```
Browser / Lab Phone (HTTPS :443)
        │
        ▼
IIS 10 (Windows Server 2016)
  ├── /            → C:\inetpub\dmse-inventory\app\dist\spa  (pre-built Vue 3 / Quasar SPA)
  ├── /static/     → C:\inetpub\dmse-inventory\staticfiles   (Virtual Directory)
  ├── /media/      → C:\inetpub\dmse-inventory\media         (Virtual Directory)
  ├── /api/*       → ARR Reverse Proxy → http://127.0.0.1:8000 (Waitress WSGI)
  └── /admin/*     → ARR Reverse Proxy → http://127.0.0.1:8000 (Waitress WSGI)
                                              │
                                              ▼
                                 PostgreSQL 16 (127.0.0.1:5432)
```

---

## Step 1: Install Prerequisites on Windows Server 2016

1. **Windows Updates**: Confirm the server is patched with latest Windows Server 2016 cumulative updates (required for TLS 1.2 & VC++ runtime support).
2. **Microsoft Visual C++ 2015–2022 Redistributable (x64)** (`vc_redist.x64.exe`).
3. **Python 3.12 LTS (x64)** installed to `C:\Python312` (check *Add python.exe to PATH* and *Install for all users*).
4. **PostgreSQL 16 for Windows (x64)** installed to `C:\Program Files\PostgreSQL\16` (remember the `postgres` superuser password).
5. **IIS URL Rewrite Module 2.1 (x64)** (`rewrite_amd64_en-US.msi`).
6. **IIS Application Request Routing (ARR) 3.0 (x64)** (`requestRouter_amd64.msi`).
7. *(Optional, recommended)* **NSSM** placed at `C:\Tools\nssm\nssm.exe` so Waitress runs as a native Windows Service. If skipped, `setup_iis_ws2016.ps1` automatically creates a `SYSTEM` startup Scheduled Task fallback.

> Node.js is **NOT** required on Windows Server 2016 as long as you copy the pre-built `app\dist\spa` folder from your dev workstation.

---

## Step 2: Copy the Application to the Server

On your **dev workstation**, make sure the frontend bundle is freshly built:
```powershell
cd "b:\user\Antigravity\DMSE\Chemical Inventory\DMSE Inventory\app"
npm run build
```

Copy the project folder to `C:\inetpub\dmse-inventory` on the Windows Server 2016 machine (skip `.venv`, `app\node_modules`, and `db.sqlite3`). Verify these exist:
- `C:\inetpub\dmse-inventory\manage.py`
- `C:\inetpub\dmse-inventory\requirements.txt`
- `C:\inetpub\dmse-inventory\app\dist\spa\index.html`
- `C:\inetpub\dmse-inventory\deploy\iis\setup_iis_ws2016.ps1`

---

## Step 3: Create the PostgreSQL 16 Database

Open `pgAdmin` or run `psql` in an elevated PowerShell prompt:
```powershell
& "C:\Program Files\PostgreSQL\16\bin\psql.exe" -U postgres
```
Run:
```sql
CREATE DATABASE dmse_inventory;
CREATE USER dmse_app WITH PASSWORD 'ChooseAStrongPasswordHere!';
GRANT ALL PRIVILEGES ON DATABASE dmse_inventory TO dmse_app;
\c dmse_inventory
GRANT ALL ON SCHEMA public TO dmse_app;
\q
```

---

## Step 4: Create `.env` and Set Up the Python Virtual Environment

Open **Administrator PowerShell** on the server:
```powershell
cd C:\inetpub\dmse-inventory

# Create virtual environment with Python 3.12
C:\Python312\python.exe -m venv .venv
.\.venv\Scripts\Activate.ps1

python -m pip install --upgrade pip
pip install -r requirements.txt

# Copy production env template and edit it
Copy-Item .\deploy\iis\.env.ws2016.example .\.env
notepad .\.env
```

In `.env`, set:
- `DJANGO_SECRET_KEY`: a long random secret string (e.g. run `python -c "import secrets; print(secrets.token_urlsafe(50))"`)
- `POSTGRES_PASSWORD`: the exact password created in Step 3
- `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS`, `CORS_ALLOWED_ORIGINS`, `PUBLIC_BASE_URL`: your server hostname and static LAN IPv4 (or let `setup_iis_ws2016.ps1` generate `.env` automatically before you fill in `POSTGRES_PASSWORD`).

---

## Step 5: Run Migrations, Collect Static Files & Create Admin Account

Still in the activated `.venv`:
```powershell
python manage.py check
python manage.py migrate
python manage.py collectstatic --noinput
python manage.py seed_dmse_demo   # optional: only if you want demo labs & chemicals
python manage.py createsuperuser
```
*(After creating your Django superuser, mark it as `is_sys_admin = True` in `/admin/` or via shell: `python manage.py shell -c "from accounts.models import User; u=User.objects.order_by('-id').first(); u.is_sys_admin=True; u.save()"`.)*

---

## Step 6: Run the Automated IIS + Waitress + HTTPS Setup Script

In **Administrator PowerShell**:
```powershell
cd C:\inetpub\dmse-inventory
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\deploy\iis\setup_iis_ws2016.ps1 -AppRoot "C:\inetpub\dmse-inventory"
```

This script idempotently:
1. Installs required IIS features.
2. Verifies URL Rewrite 2.1 + ARR 3.0 and enables reverse proxying & forwarded headers.
3. Detects hostname + LAN IPv4 addresses and creates `.env` (if not already present).
4. Generates a 5-year multi-SAN self-signed TLS certificate (`localhost`, `127.0.0.1`, hostname, FQDN, LAN IPv4s) and exports `deploy\iis\dmse-lan-cert.cer`.
5. Copies `web.config` to `app\dist\spa` and sets NTFS permissions for `IIS_IUSRS`.
6. Creates the `DMSEInventoryPool` app pool, `DMSEInventory` IIS site (HTTP 80 + HTTPS 443), and `/static` + `/media` virtual directories.
7. Registers and starts the `DMSEInventoryWaitress` backend service (NSSM or SYSTEM Scheduled Task).
8. Adds Firewall rules for TCP 80/443 (Domain/Private) and daily Scheduled Tasks for compliance alerts and `pg_dump` backups.

---

## Step 7: Verify Deployment & Trust the Certificate on Lab Devices

1. On the server, browse to `https://localhost` and test:
   - Login page renders with DMSE Navy/Coral theme and logo.
   - **Continue as Guest** opens read-only Inventory (`/inventory`).
   - SysAdmin login routes to `/dashboard`.
   - Pure Student login routes to `/scan`.
   - `Import & Export Hub` downloads single and combined `.xlsx` backups.
2. From another PC or phone on the LAN, open `https://<SERVER-LAN-IP>`.
3. To remove browser HTTPS warnings and enable **live phone camera QR scanning**:
   - Copy `C:\inetpub\dmse-inventory\deploy\iis\dmse-lan-cert.cer` to the device.
   - **Windows PC**: Double-click `.cer` → *Install Certificate* → *Local Machine* → *Trusted Root Certification Authorities*.
   - **Android**: *Settings → Security → Encryption & credentials → Install a certificate → CA certificate*.
   - **iOS**: AirDrop/email `.cer` → install profile → *Settings → General → About → Certificate Trust Settings* → enable full trust.
   *(If the university provides an official domain TLS certificate, import it into IIS and pass `-CertThumbprint "<THUMBPRINT>"` to `setup_iis_ws2016.ps1`.)*

---

## Troubleshooting

- **HTTP 502.3 Bad Gateway**: Waitress isn't running on port 8000. Check `Get-Service DMSEInventoryWaitress` (or `Get-ScheduledTask DMSEInventoryWaitress`) and read `C:\inetpub\dmse-inventory\logs\waitress_stderr.log`.
- **HTTP 500.19**: URL Rewrite 2.1 or ARR 3.0 isn't installed, or `web.config` has an invalid XML entry.
- **403 CSRF verification failed**: Confirm the browser URL hostname/IP is listed in `CSRF_TRUSTED_ORIGINS` and `ALLOWED_HOSTS` in `.env`, then restart `DMSEInventoryWaitress`.
- **Updating the app later**: Replace code + `app\dist\spa`, run `pip install -r requirements.txt`, `python manage.py migrate`, `python manage.py collectstatic --noinput`, re-copy `web.config` to `app\dist\spa`, and restart `DMSEInventoryWaitress`.
