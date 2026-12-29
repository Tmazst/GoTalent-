import os
from pathlib import Path
from flask import Flask, render_template
from dotenv import load_dotenv
from sqlalchemy.engine import make_url
from .extensions import db, migrate, login, csrf, limiter

def create_app(config=None):
    load_dotenv()
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_mapping(
        SECRET_KEY=os.getenv("SECRET_KEY"),
        SQLALCHEMY_DATABASE_URI=os.getenv("DATABASE_URL"),
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.getenv("COOKIE_SECURE", "false").lower()=="true",
        RATELIMIT_STORAGE_URI=os.getenv("RATELIMIT_STORAGE_URI", "memory://"),
        MAX_CONTENT_LENGTH=8*1024*1024,
        KYC_TEST_UPLOADS_ENABLED=os.getenv("KYC_TEST_UPLOADS_ENABLED", "false").lower()=="true",
        CONTRIBUTION_TEST_ENABLED=os.getenv("CONTRIBUTION_TEST_ENABLED", "false").lower()=="true",
        MOJAPOS_MOCK_MODE=os.getenv("MOJAPOS_MOCK_MODE", "true").lower()=="true",
        MOJAPOS_SANDBOX_ENABLED=os.getenv("MOJAPOS_SANDBOX_ENABLED", "false").lower()=="true",
        MOJAPOS_LIVE_TEST_ENABLED=os.getenv("MOJAPOS_LIVE_TEST_ENABLED", "false").lower()=="true",
        MOJAPOS_LIVE_TEST_RECONCILIATION_ENABLED=os.getenv("MOJAPOS_LIVE_TEST_RECONCILIATION_ENABLED", "false").lower()=="true",
        MOJAPOS_LIVE_TEST_PROJECT_SLUG=os.getenv("MOJAPOS_LIVE_TEST_PROJECT_SLUG", ""),
        MOJAPOS_LIVE_TEST_PHONE=os.getenv("MOJAPOS_LIVE_TEST_PHONE", ""),
        MOJAPOS_API_URL=os.getenv("MOJAPOS_API_URL", "https://mojapos.com/api"),
        MOJAPOS_API_KEY=os.getenv("MOJAPOS_API_KEY", ""),
        MOJAPOS_WEBHOOK_SECRET=os.getenv("MOJAPOS_WEBHOOK_SECRET", ""),
        MOJAPOS_EXPECTED_ENVIRONMENT=os.getenv("MOJAPOS_EXPECTED_ENVIRONMENT", "SANDBOX"),
        MOJAPOS_VERIFY_WEBHOOK_SIGNATURE=os.getenv("MOJAPOS_VERIFY_WEBHOOK_SIGNATURE", "true").lower()=="true",
        PROJECT_TEST_SUBMISSIONS_ENABLED=os.getenv("PROJECT_TEST_SUBMISSIONS_ENABLED", "false").lower()=="true",
    )
    if config:
        app.config.update(config)
    if not app.config["SECRET_KEY"] or not app.config["SQLALCHEMY_DATABASE_URI"]:
        raise RuntimeError("Configure SECRET_KEY and DATABASE_URL before starting GoTalent.")
    # Keep connection usage modest on a shared VPS; stale MySQL connections
    # are checked before reuse. SQLite test configuration remains unchanged.
    if make_url(app.config["SQLALCHEMY_DATABASE_URI"]).get_backend_name() in ("mysql", "mariadb"):
        options = {
            "pool_size": 2, "max_overflow": 1, "pool_timeout": 15,
            "pool_recycle": 1800, "pool_pre_ping": True,
            "connect_args": {"connect_timeout": 5},
        }
        options.update(app.config.get("SQLALCHEMY_ENGINE_OPTIONS", {}))
        app.config["SQLALCHEMY_ENGINE_OPTIONS"] = options
    # Public live payments remain disabled; the isolated super-admin pilot has separate gates.
    app.config.update(PAYMENTS_ENABLED=False, FUNDRAISING_ENABLED=False, DISBURSEMENTS_ENABLED=False)
    private_dir = Path(app.config.get("KYC_STORAGE_DIRECTORY", Path(app.instance_path, "private_uploads", "kyc")))
    private_dir.mkdir(parents=True, mode=0o700, exist_ok=True)
    private_dir.chmod(0o700)
    app.config["KYC_STORAGE_DIRECTORY"] = str(private_dir)
    project_dir = Path(app.config.get("PROJECT_STORAGE_DIRECTORY", Path(app.instance_path, "private_uploads", "projects")))
    project_dir.mkdir(parents=True, mode=0o700, exist_ok=True)
    project_dir.chmod(0o700)
    app.config["PROJECT_STORAGE_DIRECTORY"] = str(project_dir)
    db.init_app(app)
    migrate.init_app(app, db)
    login.init_app(app)
    login.login_view = "auth.login"
    csrf.init_app(app)
    limiter.init_app(app)
    from .models import User
    @login.user_loader
    def load_user(user_id):
        user = db.session.get(User, int(user_id)) if user_id.isdigit() else None
        return user if user and user.active else None
    from .blueprints import public, auth, applicant, admin, kyc, projects, contributions, live_test
    for bp in (public.bp, auth.bp, applicant.bp, admin.bp, kyc.bp, projects.bp, contributions.bp, live_test.bp):
        app.register_blueprint(bp)
    from .cli import register_commands
    register_commands(app)
    @app.after_request
    def secure(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Content-Security-Policy"] = "default-src 'self'; style-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
        if app.config["SESSION_COOKIE_SECURE"]:
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        return response
    for code in (400, 403, 404, 409, 413, 429, 503):
        app.register_error_handler(code, lambda e: (render_template("error.html", error=e), e.code))
    return app
