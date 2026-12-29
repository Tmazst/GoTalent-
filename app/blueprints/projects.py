from decimal import Decimal, InvalidOperation
from urllib.parse import urlsplit
from uuid import uuid4
from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, send_file, url_for
from flask_login import current_user, login_required
from sqlalchemy.exc import SQLAlchemyError
from ..extensions import db, limiter
from ..models import ApplicantProfile, Category, KYCSubmission, Project, ProjectBudget, ProjectMedia, ProjectReview, User
from ..services import role_required, audit
from ..kyc import eligible, private_path, save_image, delete_images

bp = Blueprint("project_workflow", __name__)
REVIEW_ROLES = ("admin","super_admin","reviewer")
EDITABLE = ("draft","changes_requested")
MAX_TARGET = Decimal("1000000.00")
TEXT_FIELDS = ("introduction","description","current_progress","challenges","expected_outcome")

def enabled():
    return current_app.config["PROJECT_TEST_SUBMISSIONS_ENABLED"]

def storage():
    return current_app.config["PROJECT_STORAGE_DIRECTORY"]

def applicant(lock=False):
    stmt = db.select(ApplicantProfile).filter_by(user_id=current_user.id)
    if lock: stmt=stmt.with_for_update()
    p=db.session.execute(stmt).scalar_one_or_none()
    if not p: abort(404)
    return p

def verified_kyc(p, lock=False):
    stmt=db.select(KYCSubmission).filter_by(applicant_id=p.id).order_by(KYCSubmission.id.desc()).limit(1)
    if lock: stmt=stmt.with_for_update()
    s=db.session.execute(stmt).scalar_one_or_none()
    return s if s and s.is_test and s.status=="verified" and p.kyc_status=="verified" and eligible(s.date_of_birth,s.citizenship) else None

def owned(p, project_id, lock=False):
    stmt=db.select(Project).where(Project.id==project_id,Project.applicant_id==p.id)
    if lock: stmt=stmt.with_for_update()
    item=db.session.execute(stmt).scalar_one_or_none()
    if not item: abort(404)
    return item

def money(raw):
    try:
        n=Decimal(raw)
        if not n.is_finite() or not 0<n<=MAX_TARGET or n!=n.quantize(Decimal("0.01")): raise ValueError()
        return n.quantize(Decimal("0.01"))
    except (InvalidOperation,ValueError):
        raise ValueError("Amounts must be between E0.01 and E1,000,000 with no more than two decimals.") from None

def validate_form(submit):
    title=request.form.get("title","").strip()
    public_name=request.form.get("public_name","").strip()
    if not 3<=len(title)<=140 or not 2<=len(public_name)<=100:
        raise ValueError("Enter a project title and fictional public display name.")
    category=db.session.get(Category,request.form.get("category_id",type=int)) if request.form.get("category_id",type=int) else None
    if not category or not category.active: raise ValueError("Choose an active project category.")
    target=money(request.form.get("funding_target",""))
    fields={k:request.form.get(k,"").strip() for k in TEXT_FIELDS}
    for k,v in fields.items():
        if len(v)>3000 or (submit and len(v)<10): raise ValueError("Complete each proposal section (10–3,000 characters) before submitting.")
    url=request.form.get("evidence_url","").strip()
    if url:
        try:
            u=urlsplit(url)
            if len(url)>500 or u.scheme!="https" or not u.hostname or u.username or u.password or any(c.isspace() for c in url):
                raise ValueError()
        except ValueError:
            raise ValueError("Use a valid HTTPS evidence link, or leave it blank.") from None
    descriptions=request.form.getlist("budget_description")
    amounts=request.form.getlist("budget_amount")
    if len(descriptions)!=len(amounts) or len(descriptions)>8: raise ValueError("Use up to eight budget items.")
    budget=[]
    for d,a in zip(descriptions,amounts):
        d=d.strip();a=a.strip()
        if not d and not a: continue
        if not 1<=len(d)<=255: raise ValueError("Enter a description for every budget amount.")
        budget.append((d,money(a)))
    if submit and (not budget or sum(a for _,a in budget)!=target):
        raise ValueError("The sum of budget items must exactly match your funding target.")
    if request.form.get("test_data")!="on": raise ValueError("Confirm that the proposal contains only fictional test data.")
    return title,public_name,category,target,fields,url,budget

@bp.after_request
def no_cache(response):
    if request.endpoint!="project_workflow.public_image":
        response.headers["Cache-Control"]="no-store, private"
    return response

@bp.get("/applicant/projects")
@role_required("applicant")
def mine():
    p=applicant()
    items=Project.query.filter_by(applicant_id=p.id).order_by(Project.id.desc()).all()
    return render_template("my_projects.html", items=items, ready=bool(verified_kyc(p)), enabled=enabled())

@bp.route("/applicant/projects/new", methods=["GET","POST"])
@bp.route("/applicant/projects/<int:project_id>/edit", methods=["GET","POST"])
@role_required("applicant")
@limiter.limit("12 per minute")
def edit(project_id=None):
    p=applicant(lock=request.method=="POST")
    kyc=verified_kyc(p,lock=request.method=="POST")
    if not enabled():
        flash("Project testing is disabled.")
        return redirect(url_for("project_workflow.mine"))
    item=owned(p,project_id,lock=request.method=="POST") if project_id else None
    if item and (not item.is_test or item.status not in EDITABLE): abort(409)
    error=None
    if request.method=="POST":
        keys=[]; committed=False
        try:
            action=request.form.get("action")
            if action not in ("draft","submit"): abort(400)
            submit=action=="submit"
            if submit and not kyc:
                raise ValueError("Your KYC must be verified before submission. Save your proposal as a draft while waiting.")
            title,name,category,target,fields,url,budget=validate_form(submit)
            uploads=[f for f in request.files.getlist("evidence") if f.filename]
            existing=list(item.media) if item else []
            if len(existing)+len(uploads)>3: raise ValueError("Use at most three project evidence images.")
            if submit and not (existing or uploads): raise ValueError("Add at least one project evidence image before submitting.")
            for f in uploads: keys.append(save_image(f,storage()))
            if not item:
                item=Project(applicant_id=p.id,slug=uuid4().hex,is_test=True)
                db.session.add(item)
            item.kyc_submission_id=kyc.id if kyc else None;item.title=title;item.public_name=name;item.region=kyc.region if kyc else p.region
            item.category_id=category.id;item.funding_target=target;item.evidence_url=url or None
            item.cover_consent=request.form.get("cover_consent")=="on"
            for k,v in fields.items(): setattr(item,k,v)
            item.status="submitted" if submit else ("changes_requested" if item.status=="changes_requested" else "draft")
            item.published=False
            db.session.flush()
            # Replacing budget rows is restricted to editable applications.
            for row in list(item.budgets): db.session.delete(row)
            for d,a in budget: db.session.add(ProjectBudget(project_id=item.id,description=d,amount=a))
            for key in keys: db.session.add(ProjectMedia(project_id=item.id,storage_key=key,media_type="image",publish_allowed=False))
            audit("project_submitted" if submit else "project_draft_saved","project",item.id)
            db.session.commit();committed=True
            flash("Project submitted for review." if submit else "Draft saved successfully.")
            return redirect(url_for("project_workflow.detail",project_id=item.id))
        except ValueError as exc:
            db.session.rollback();delete_images(keys,storage());error=str(exc)
        except SQLAlchemyError:
            db.session.rollback()
            current_app.logger.error("Project database operation failed")
            flash("Unable to confirm the save. Check My projects before retrying.")
            return redirect(url_for("project_workflow.mine"))
    return render_template("project_form.html",p=p,item=item,error=error,ready=bool(kyc),categories=Category.query.filter_by(active=True).order_by(Category.sort_order).all())

@bp.get("/applicant/projects/<int:project_id>")
@role_required("applicant")
def detail(project_id):
    p=applicant()
    item=owned(p,project_id)
    return render_template("my_project.html",item=item,editable=item.is_test and item.status in EDITABLE and enabled())

@bp.post("/applicant/projects/<int:project_id>/evidence/<int:media_id>/remove")
@role_required("applicant")
def remove_media(project_id,media_id):
    p=applicant(lock=True);item=owned(p,project_id,lock=True)
    if not enabled() or not item.is_test or item.status not in EDITABLE: abort(409)
    m=ProjectMedia.query.filter_by(id=media_id,project_id=item.id).first_or_404()
    key=m.storage_key
    db.session.delete(m);audit("project_evidence_removed","project",item.id);db.session.commit()
    delete_images([key],storage())
    return redirect(url_for("project_workflow.detail",project_id=item.id))

@bp.get("/project-evidence/<int:media_id>")
@login_required
def evidence(media_id):
    m=db.get_or_404(ProjectMedia,media_id);item=db.get_or_404(Project,m.project_id)
    if item.applicant.user_id!=current_user.id and not current_user.has_role(*REVIEW_ROLES): abort(404)
    path=private_path(m.storage_key,storage())
    if not path.is_file(): abort(404)
    audit("project_evidence_viewed","project",item.id);db.session.commit()
    return send_file(path,mimetype="image/jpeg",as_attachment=True,download_name="project-evidence.jpg",conditional=False,max_age=0)

@bp.get("/projects/<slug>/image/<int:media_id>")
def public_image(slug,media_id):
    item=Project.query.filter_by(slug=slug,published=True,status="approved",is_test=True,cover_consent=True).first_or_404()
    m=ProjectMedia.query.filter_by(id=media_id,project_id=item.id,publish_allowed=True,media_type="image").first_or_404()
    path=private_path(m.storage_key,storage())
    if not path.is_file(): abort(404)
    response=send_file(path,mimetype="image/jpeg",max_age=0,conditional=False)
    response.headers["Cache-Control"]="no-store"
    return response

@bp.get("/admin/projects")
@role_required(*REVIEW_ROLES)
def queue():
    status=request.args.get("status","submitted")
    if status not in ("submitted","under_review","changes_requested","approved","rejected","all"): abort(400)
    q=Project.query.filter(Project.is_test.is_(True),Project.status!="draft")
    if status!="all":q=q.filter_by(status=status)
    page=q.order_by(Project.id.desc()).paginate(per_page=25,max_per_page=25,error_out=False)
    return render_template("project_queue.html",page=page,status=status)

@bp.route("/admin/projects/<int:project_id>",methods=["GET","POST"])
@role_required(*REVIEW_ROLES)
def review(project_id):
    item=db.get_or_404(Project,project_id)
    if request.method=="POST":
        if not enabled(): abort(503)
        p=db.session.execute(db.select(ApplicantProfile).where(ApplicantProfile.id==item.applicant_id).with_for_update()).scalar_one()
        item=db.session.execute(db.select(Project).where(Project.id==project_id).with_for_update().execution_options(populate_existing=True)).scalar_one()
        if p.user_id==current_user.id or not item.is_test: abort(403)
        decision=request.form.get("decision","")
        notes=request.form.get("notes","").strip()
        if len(notes)>2000: abort(400)
        if decision in ("under_review","approved","changes_requested","rejected"):
            if item.status not in ("submitted","under_review"): abort(409)
            if decision in ("changes_requested","rejected") and not notes:
                flash("Provide feedback for the applicant.");return redirect(url_for("project_workflow.review",project_id=item.id))
            if decision=="approved":
                kyc=verified_kyc(p,lock=True)
                if not kyc or kyc.id!=item.kyc_submission_id or not item.category.active or not item.media or sum(b.amount for b in item.budgets)!=item.funding_target or any(len(getattr(item,k) or "")<10 for k in TEXT_FIELDS):
                    flash("The project no longer meets the submission requirements.");return redirect(url_for("project_workflow.review",project_id=item.id))
                if request.form.get("checked")!="on" or not all(private_path(m.storage_key,storage()).is_file() for m in item.media):
                    flash("Confirm that you reviewed all evidence, the proposal and its budget.");return redirect(url_for("project_workflow.review",project_id=item.id))
            item.status=decision;item.published=False
        elif decision in ("publish","unpublish"):
            if not current_user.has_role("admin","super_admin"): abort(403)
            if item.status!="approved": abort(409)
            if decision=="publish":
                kyc=verified_kyc(p,lock=True)
                if not kyc or kyc.id!=item.kyc_submission_id or request.form.get("checked")!="on":
                    flash("Confirm fictional content and current eligibility before publishing.");return redirect(url_for("project_workflow.review",project_id=item.id))
                item.published=True
                for m in item.media: m.publish_allowed=False
                if request.form.get("publish_cover")=="on" and item.cover_consent and item.media: item.media[0].publish_allowed=True
            else:
                item.published=False
                for m in item.media: m.publish_allowed=False
        else: abort(400)
        db.session.add(ProjectReview(project_id=item.id,reviewer_id=current_user.id,decision=decision,notes=notes or None))
        audit("project_"+decision,"project",item.id);db.session.commit()
        flash("Project decision saved.")
        return redirect(url_for("project_workflow.review",project_id=item.id))
    if item.status=="draft": abort(404)
    return render_template("project_review.html",item=item,enabled=enabled())
