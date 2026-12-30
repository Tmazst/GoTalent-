# GoTalent Eswatini

Development foundation for a donation-based youth empowerment platform. Real payment and disbursement operations are disabled.

## Local setup (Windows PowerShell)

Install Python 3.11+ and MySQL, then create the local database and database user (choose your own password). Clone the development branch:

```powershell
git clone -b development/phase-1 https://github.com/Tmazst/GoTalent-.git
cd GoTalent-
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
.\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_hex(32))"
```

Edit .env: set SECRET_KEY to the generated value and DATABASE_URL to your actual MySQL connection. For a disposable local preview only, DATABASE_URL=sqlite:///gotalent.db also works. Never use example credentials in production.

```powershell
.\.venv\Scripts\python.exe -m flask --app wsgi db upgrade
.\.venv\Scripts\python.exe -m flask --app wsgi seed
.\.venv\Scripts\python.exe -m flask --app wsgi create-super-admin
.\.venv\Scripts\python.exe run.py
```

Open http://127.0.0.1:5055. Sign in with the administrator credentials you created. Test with `python -m pytest -q` in the virtual environment. On Ubuntu, use python3 and .venv/bin/python instead.

## Shared VPS development setup

See [VPS setup guide](docs/VPS_DEVELOPMENT_SETUP.md) for a separate database, a dedicated system account and a loopback-only single-worker Gunicorn preview. No new database server is required.

## Status

Phase 4.3 project-led live acceptance test preview, not ready for public use. See [Phase 4.3 report](docs/PHASE_4_3_REPORT.md) and [MojaPOS contract](docs/MOJAPOS_INTEGRATION.md). No real applicants or financial data should be entered until later verification, security and compliance work is complete.
