from flask import Blueprint, render_template, request, redirect, url_for, abort, flash
from flask_login import current_user
from sqlalchemy.exc import IntegrityError
from ..extensions import db
from ..models import User, Role, Category, ApplicantProfile, KYCSubmission, Project, Contribution, Disbursement, AuditLog, PlatformSetting
from ..services import role_required, audit, verified_total
bp=Blueprint("admin",__name__,url_prefix="/admin")
@bp.get("/")
@role_required("admin","super_admin","reviewer","finance")
def dashboard():
    metrics={"Applicants":ApplicantProfile.query.count(),"KYC not submitted":ApplicantProfile.query.filter_by(kyc_status="not_submitted").count(),"Pending KYC":KYCSubmission.query.filter_by(status="pending").count(),"Submitted projects":Project.query.filter_by(status="submitted").count(),"Approved projects":Project.query.filter_by(status="approved").count(),"Fundraising":Project.query.filter_by(status="fundraising").count(),"Verified contributions (E)":verified_total(),"Disbursements (E)":sum((d.amount for d in Disbursement.query.filter_by(status="completed",is_mock=False)),0)}
    return render_template("admin.html",metrics=metrics)
@bp.route("/categories",methods=["GET","POST"])
@role_required("admin","super_admin")
def categories():
    if request.method=="POST":
        cid=request.form.get("id",type=int)
        c=db.get_or_404(Category,cid) if cid else Category()
        name=request.form.get("name","").strip()
        order=request.form.get("order",type=int)
        if not 1<=len(name)<=100 or order is None or not 0<=order<=10000: abort(400)
        c.name=name; c.sort_order=order; c.active=request.form.get("active")=="on"
        try:
            db.session.add(c); db.session.flush(); audit("category_saved","category",c.id); db.session.commit()
        except IntegrityError:
            db.session.rollback(); flash("Category name already exists.")
        return redirect(url_for("admin.categories"))
    return render_template("admin_categories.html",categories=Category.query.order_by(Category.sort_order).all())
@bp.route("/users",methods=["GET","POST"])
@role_required("admin","super_admin")
def users():
    if request.method=="POST":
        u=db.get_or_404(User,request.form.get("id",type=int))
        if u.id==current_user.id or u.has_role("super_admin") or any(r.name=="super_admin" for r in u.roles): abort(403)
        if not current_user.has_role("super_admin") and any(r.name!="applicant" for r in u.roles): abort(403)
        u.active=request.form.get("active")=="on"
        if current_user.has_role("super_admin"):
            names=request.form.getlist("role")
            if not names or not set(names)<=set(("applicant","reviewer","finance","admin")): abort(400)
            if "applicant" in names and not ApplicantProfile.query.filter_by(user_id=u.id).first(): abort(400)
            u.roles=Role.query.filter(Role.name.in_(names)).all()
        audit("account_updated","user",u.id); db.session.commit()
        return redirect(url_for("admin.users"))
    return render_template("users.html",users=User.query.order_by(User.id).limit(200).all())
@bp.route("/settings",methods=["GET","POST"])
@role_required("super_admin")
def settings():
    if request.method=="POST":
        s=PlatformSetting.query.filter_by(key="registration_enabled").first_or_404()
        s.value=request.form.get("registration_enabled")=="on"; audit("setting_updated","platform_setting",s.id);db.session.commit()
        return redirect(url_for("admin.settings"))
    return render_template("settings.html",settings=PlatformSetting.query.order_by(PlatformSetting.key).all())
@bp.get("/audit")
@role_required("super_admin")
def logs():
    return render_template("audit.html",logs=AuditLog.query.order_by(AuditLog.id.desc()).limit(100).all())
