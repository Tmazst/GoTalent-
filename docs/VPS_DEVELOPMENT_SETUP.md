# GoTalent on the shared VPS (development only)

Use the existing Python 3.11 and MySQL. Do not install another database server, change the system Python, stop Redis/OpenWA, or change existing applications. This preview is not a public launch. No real KYC records or donations should be entered.

## 1. Read-only preflight (root SSH shell)

```bash
/usr/local/bin/python3.11 --version
mysql --version
mysql -e "SELECT VERSION() AS server_version;"
free -h
vmstat 1 5
ss -ltnp | grep ':5055' || true
getent passwd gotalent || true
ls -ld /var/www/gotalent 2>/dev/null || true
```

If MySQL requires root password authentication, use `mysql -u root -p` and run the SELECT interactively. Confirm server supports JSON and enforced CHECK constraints (MySQL 8.0.16 or later is the target); do not upgrade a shared database server as part of this deployment. Stop if port, service account, directory, database or DB account already exist until they have been inspected. The server previously had ~301 MiB available and full swap: check for sustained memory pressure and defer application start if it remains severe.

## 2. Create isolated files and Python environment

Only if the preflight permits it, as root:

```bash
useradd --system --user-group --no-create-home --home-dir /var/www/gotalent --shell /usr/sbin/nologin gotalent
install -d -m 750 -o gotalent -g gotalent /var/www/gotalent
runuser -u gotalent -- git clone --single-branch --branch development/phase-1 https://github.com/Tmazst/GoTalent-.git /var/www/gotalent
cd /var/www/gotalent
runuser -u gotalent -- /usr/local/bin/python3.11 -m venv .venv
runuser -u gotalent -- .venv/bin/python -m pip install --no-cache-dir -r requirements.txt
```

Stop on any error. Do not reuse another app's virtual environment.

## 3. Create a separate database and local account

Generate a strong random hex password using `openssl rand -hex 24` locally. Keep it private. Open the MySQL administrator shell with history disabled (`MYSQL_HISTFILE=/dev/null mysql`, or add `-u root -p` if required). Run:

```sql
CREATE DATABASE gotalent_db CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE USER 'gotalent'@'127.0.0.1' IDENTIFIED BY 'REPLACE_WITH_RANDOM_HEX_PASSWORD';
GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, ALTER, INDEX, REFERENCES, DROP ON gotalent_db.* TO 'gotalent'@'127.0.0.1';
EXIT;
```

Replace the placeholder before executing. Stop if any command fails; do not alter an existing account or database blindly. DDL grants are provided for development migrations, not as the final production permissions model. Test the dedicated connection without exposing credentials:

```bash
mysql -h 127.0.0.1 -u gotalent -p gotalent_db -e 'SELECT DATABASE(), VERSION();'
```

## 4. Configure and migrate

```bash
cd /var/www/gotalent
install -m 600 -o gotalent -g gotalent .env.example .env
openssl rand -hex 32
nano .env
```

Use the newly generated value as SECRET_KEY and replace CHANGE_ME in DATABASE_URL with the dedicated DB password. The URL uses mysql+pymysql with utf8mb4 and loopback TCP. Keep COOKIE_SECURE=false for a loopback HTTP preview through SSH forwarding; switch to true before a later HTTPS launch. Leave all financial flags disabled. Never share the real .env.

```bash
runuser -u gotalent -- .venv/bin/python -m flask --app wsgi db upgrade
runuser -u gotalent -- .venv/bin/python -m flask --app wsgi db current
runuser -u gotalent -- .venv/bin/python -m flask --app wsgi seed
runuser -u gotalent -- .venv/bin/python -m flask --app wsgi create-super-admin
```

Stop if a migration or seed fails; do not reset or drop the database. Review memory before starting the preview.

## 5. Temporary loopback preview (no persistent service yet)

Run in a dedicated SSH terminal:

```bash
cd /var/www/gotalent
runuser -u gotalent -- .venv/bin/gunicorn --workers 1 --bind 127.0.0.1:5055 wsgi:app
```

In a second server shell: `curl -fsS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:5055/` and `free -h`. From a client with SSH local port forwarding, connect with `ssh -L 5055:127.0.0.1:5055 YOUR_SSH_USER@server1.quickmessanger.com` then open http://127.0.0.1:5055 on that client. Use your actual SSH host/port if different. Stop the foreground Gunicorn with Ctrl+C after testing. No Nginx or firewall changes needed. Persistent systemd service and HTTPS restricted preview are separate steps after confirming available capacity.
