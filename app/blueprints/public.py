from flask import Blueprint, render_template, request, abort
from ..models import Project, Category
from ..services import verified_total

bp = Blueprint("public", __name__)
def public_projects():
    return Project.query.filter(Project.published.is_(True), Project.status.in_(("approved","fundraising","funding_closed","completed")))
@bp.get("/")
def home():
    return render_template("home.html", projects=public_projects().order_by(Project.created_at.desc()).limit(3).all(), categories=Category.query.filter_by(active=True).order_by(Category.sort_order).all(), total=verified_total)
@bp.get("/projects")
def projects():
    q=public_projects()
    category=request.args.get("category",type=int)
    if category: q=q.filter_by(category_id=category)
    search=request.args.get("q","").strip()[:100]
    if search: q=q.filter(Project.title.ilike("%"+search+"%"))
    return render_template("projects.html", projects=q.order_by(Project.created_at.desc()).limit(100).all(),total=verified_total)
@bp.get("/projects/<slug>")
def detail(slug):
    p=public_projects().filter_by(slug=slug).first_or_404()
    return render_template("project.html",p=p,raised=verified_total(p.id))
@bp.get("/categories")
def categories():
    return render_template("categories.html",categories=Category.query.filter_by(active=True).order_by(Category.sort_order).all())
@bp.get("/about")
def about(): return render_template("info.html",title="About GoTalent",body="GoTalent connects young emaSwati with public support for legitimate projects and talent development.")
@bp.get("/how-it-works")
def how(): return render_template("info.html",title="How it works",body="Apply, verify your identity and submit your project. Approved projects can be published for public support. Fundraising and disbursement are not yet available.")
@bp.get("/contact")
def contact(): return render_template("info.html",title="Contact",body="Official contact information will be published before launch.")
@bp.get("/verify-contribution")
def verify(): return render_template("info.html",title="Verify a contribution",body="Contribution verification will become available when MojaPOS integration is completed.")
