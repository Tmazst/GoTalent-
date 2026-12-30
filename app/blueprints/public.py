from flask import Blueprint, render_template, request, abort
from flask_login import current_user
from ..models import Project, Category, Contribution, FinancialLedgerEntry
from ..extensions import db, limiter
from sqlalchemy import func
from .contributions import can_contribute, enabled
from ..services import verified_total, test_totals, role_required
from . import live_test

bp = Blueprint("public", __name__)
def public_projects():
    return Project.query.filter(Project.published.is_(True), Project.status.in_(("approved","fundraising","funding_closed","completed")))
@bp.get("/")
def home():
    items=public_projects().order_by(Project.created_at.desc()).limit(3).all()
    return render_template("home.html", projects=items, test_totals=test_totals([p.id for p in items if p.is_test]), categories=Category.query.filter_by(active=True).order_by(Category.sort_order).all(), total=verified_total,pilot=live_test.project_pilot())
@bp.get("/projects")
def projects():
    q=public_projects()
    category=request.args.get("category",type=int)
    if category: q=q.filter_by(category_id=category)
    search=request.args.get("q","").strip()[:100]
    if search: q=q.filter(Project.title.ilike("%"+search+"%"))
    items=q.order_by(Project.created_at.desc()).limit(100).all()
    return render_template("projects.html", projects=items,test_totals=test_totals([p.id for p in items if p.is_test]),total=verified_total,pilot=live_test.project_pilot())
@bp.get("/projects/<slug>")
def detail(slug):
    p=public_projects().filter_by(slug=slug).first_or_404()
    mock_total = db.session.query(func.coalesce(func.sum(FinancialLedgerEntry.amount), 0)).filter_by(
        project_id=p.id, is_mock=True, entry_type="contribution").scalar() if p.is_test else 0
    mock_rows = Contribution.query.filter_by(project_id=p.id, is_mock=True, status="verified").order_by(Contribution.id.desc()).limit(50).all() if p.is_test else []
    return render_template("project.html",p=p,raised=verified_total(p.id),mock_total=mock_total,mock_rows=mock_rows,can_contribute=can_contribute(p),show_mock=p.is_test and (enabled() or bool(mock_rows)), mode=enabled(),pilot=live_test.project_pilot())
@bp.after_request
def private_pilot_response(response):
    if current_user.is_authenticated and current_user.has_role("super_admin"):
        response.headers["Cache-Control"]="no-store, private"
    return response


@bp.get("/projects/<slug>/live-support")
@role_required("super_admin")
def live_support(slug):
    return live_test.render_checkout(slug)


@bp.post("/projects/<slug>/live-support")
@role_required("super_admin")
@limiter.limit("3/minute")
def live_support_start(slug):
    return live_test.start_checkout(slug)


@bp.post("/projects/<slug>/live-support/check")
@role_required("super_admin")
@limiter.limit("12/minute")
def live_support_check(slug):
    return live_test.check_checkout(slug)


@bp.get("/categories")
def categories():
    return render_template("categories.html",categories=Category.query.filter_by(active=True).order_by(Category.sort_order).all())
@bp.get("/about")
def about(): return render_template("info.html",title="About GoTalent",body="GoTalent connects young emaSwati with public support for legitimate projects and talent development.")
@bp.get("/how-it-works")
def how(): return render_template("info.html",title="How it works",body="Apply, verify your identity and submit your project. Approved projects can be published for public support. Test contributions are available for selected fictional projects. Real fundraising and disbursement are not yet available.")
@bp.get("/contact")
def contact(): return render_template("info.html",title="Contact",body="Official contact information will be published before launch.")
@bp.get("/verify-contribution")
def verify():
    ref=request.args.get("reference", "").strip()
    if ref:
        from flask import redirect, url_for
        c = Contribution.query.filter_by(public_reference=ref, is_mock=True).first() if len(ref)==36 else None
        if c:
            p=db.session.get(Project,c.project_id)
            if p and p.is_test and p.published and p.status in ("approved","fundraising","funding_closed","completed"):
                return redirect(url_for("contributions.receipt",ref=ref))
    return render_template("verify_contribution.html", missing=bool(ref))
