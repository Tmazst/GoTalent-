from flask import Blueprint, render_template, request, flash, redirect, url_for
from flask_login import current_user
from ..extensions import db
from ..models import ApplicantProfile
from ..services import role_required, audit
bp=Blueprint("applicant",__name__,url_prefix="/applicant")
@bp.get("/")
@role_required("applicant")
def dashboard():
    p=ApplicantProfile.query.filter_by(user_id=current_user.id).first_or_404()
    return render_template("applicant.html",p=p)
@bp.route("/profile",methods=["GET","POST"])
@role_required("applicant")
def profile():
    p=ApplicantProfile.query.filter_by(user_id=current_user.id).first_or_404()
    if request.method=="POST":
        name=request.form.get("name","").strip()
        region=request.form.get("region","")
        if 1<=len(name)<=100 and region in ("","Hhohho","Manzini","Lubombo","Shiselweni"):
            p.display_name=name; p.region=region
            audit("profile_updated","applicant",p.id); db.session.commit()
            return redirect(url_for("applicant.profile"))
        flash("Please enter a valid name and region.")
    return render_template("profile.html",p=p)
