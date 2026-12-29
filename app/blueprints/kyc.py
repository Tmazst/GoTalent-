from datetime import date
from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, send_file, url_for
from flask_login import current_user, login_required
from sqlalchemy.exc import SQLAlchemyError
from ..extensions import db, limiter
from ..models import ApplicantProfile, KYCSubmission, now
from ..services import role_required, audit
from ..kyc import REGIONS, RELATIONSHIPS, age_on, eligible, private_path, save_image, delete_images

bp = Blueprint("kyc", __name__)

def profile(lock=False):
    stmt = db.select(ApplicantProfile).filter_by(user_id=current_user.id)
    if lock: stmt = stmt.with_for_update()
    p = db.session.execute(stmt).scalar_one_or_none()
    if not p: abort(404)
    return p

def latest(p, lock=False):
    stmt = db.select(KYCSubmission).filter_by(applicant_id=p.id).order_by(KYCSubmission.id.desc()).limit(1)
    if lock: stmt = stmt.with_for_update().execution_options(populate_existing=True)
    return db.session.execute(stmt).scalar_one_or_none()

def private(response):
    response.headers["Cache-Control"] = "no-store, private"
    return response

@bp.after_request
def no_cache(response):
    return private(response)

@bp.route("/applicant/kyc", methods=["GET", "POST"])
@role_required("applicant")
@limiter.limit("12 per minute")
def submission():
    p = profile(lock=request.method == "POST")
    previous = latest(p, lock=request.method == "POST")
    enabled = current_app.config["KYC_TEST_UPLOADS_ENABLED"]
    editable = not previous or previous.status == "changes_requested"
    error = None
    if request.method == "POST":
        if not enabled: abort(503)
        if not editable: abort(409)
        name = request.form.get("legal_name", "").strip()
        citizenship = request.form.get("citizenship", "")
        region = request.form.get("region", "")
        guardian_name = request.form.get("guardian_name", "").strip()
        relationship = request.form.get("guardian_relationship", "")
        keys = []
        try:
            try: birth = date.fromisoformat(request.form.get("date_of_birth", ""))
            except ValueError: raise ValueError("Enter a valid date of birth.") from None
            if not eligible(birth, citizenship):
                raise ValueError("Applicants must be citizens of Eswatini aged 16 to 38.")
            if not 2 <= len(name) <= 150 or region not in REGIONS:
                raise ValueError("Enter your legal name and region.")
            if request.form.get("test_data") != "on":
                raise ValueError("Confirm that all information and images are synthetic test data.")
            minor = age_on(birth) < 18
            if minor and (not 2 <= len(guardian_name) <= 150 or relationship not in RELATIONSHIPS):
                raise ValueError("Applicants aged 16–17 need parent or legal guardian details and signed consent evidence.")
            for field, label in [("national_id", "National ID"), ("profile_photo", "Profile photo")] + ([("guardian_consent", "Guardian consent")] if minor else []):
                try:
                    keys.append(save_image(request.files.get(field)))
                except ValueError as exc:
                    raise ValueError(f"{label}: {exc}") from None
            s = KYCSubmission(applicant_id=p.id, legal_name=name, date_of_birth=birth,
                citizenship=citizenship, region=region, id_key=keys[0], photo_key=keys[1],
                guardian_name=guardian_name if minor else None,
                guardian_relationship=relationship if minor else None,
                guardian_key=keys[2] if minor else None, is_test=True, status="pending")
            p.date_of_birth=birth; p.citizenship=citizenship; p.region=region; p.kyc_status="pending"
            db.session.add(s); db.session.flush()
            audit("kyc_submitted", "kyc_submission", s.id)
            db.session.commit()
            flash("Your test KYC application was submitted for review.")
            return redirect(url_for("kyc.submission"))
        except ValueError as exc:
            db.session.rollback(); delete_images(keys); error = str(exc)
        except SQLAlchemyError:
            db.session.rollback()
            # A failed COMMIT can be ambiguous. Leave private files in place for
            # administrative reconciliation rather than deleting committed evidence.
            flash("Unable to confirm submission. Please refresh before retrying.")
            current_app.logger.error("KYC database operation failed")
            return redirect(url_for("kyc.submission"))
    return render_template("kyc.html", p=p, s=previous, enabled=enabled,
        editable=editable, regions=REGIONS, relationships=RELATIONSHIPS, error=error)

@bp.get("/kyc/evidence/<int:submission_id>/<kind>")
@login_required
def evidence(submission_id, kind):
    s = db.get_or_404(KYCSubmission, submission_id)
    if not (s.applicant.user_id == current_user.id or current_user.has_role("admin","super_admin")):
        abort(404)
    key = {"id":s.id_key, "photo":s.photo_key, "guardian":s.guardian_key}.get(kind)
    if not key: abort(404)
    path = private_path(key)
    if not path.is_file(): abort(404)
    audit("kyc_evidence_viewed","kyc_submission",s.id); db.session.commit()
    return send_file(path, mimetype="image/jpeg", as_attachment=True,
        download_name="kyc-" + kind + ".jpg", max_age=0, conditional=False)

@bp.get("/admin/kyc")
@role_required("admin","super_admin")
def queue():
    status = request.args.get("status", "pending")
    if status not in ("pending","verified","changes_requested","rejected","all"): abort(400)
    query=KYCSubmission.query
    if status != "all": query=query.filter_by(status=status)
    page=query.order_by(KYCSubmission.id.desc()).paginate(per_page=25,max_per_page=25,error_out=False)
    counts = {v: KYCSubmission.query.filter_by(status=v).count() for v in ("pending","verified","changes_requested","rejected")}
    counts["not_submitted"] = ApplicantProfile.query.filter_by(kyc_status="not_submitted").count()
    return render_template("kyc_queue.html", page=page, status=status, counts=counts)

@bp.route("/admin/kyc/<int:submission_id>", methods=["GET","POST"])
@role_required("admin","super_admin")
def review(submission_id):
    s=db.get_or_404(KYCSubmission,submission_id)
    if request.method=="POST":
        if not current_app.config["KYC_TEST_UPLOADS_ENABLED"]: abort(503)
        # Lock parent first, then refresh review record using locking reads.
        p=db.session.execute(db.select(ApplicantProfile).where(ApplicantProfile.id==s.applicant_id).with_for_update()).scalar_one()
        s=db.session.execute(db.select(KYCSubmission).where(KYCSubmission.id==submission_id).with_for_update().execution_options(populate_existing=True)).scalar_one()
        if p.user_id==current_user.id: abort(403)
        if not s.is_test or s.status!="pending" or p.kyc_status!="pending": abort(409)
        decision=request.form.get("decision","")
        feedback=request.form.get("feedback","").strip()
        if decision not in ("verified","changes_requested","rejected") or len(feedback)>1000:
            abort(400)
        if decision!="verified" and not feedback:
            flash("Provide a reason or correction instructions.")
            return redirect(url_for("kyc.review",submission_id=s.id))
        if decision=="verified":
            if not eligible(s.date_of_birth,s.citizenship) or (age_on(s.date_of_birth)<18 and not s.guardian_key):
                flash("This submission is not eligible for approval.")
                return redirect(url_for("kyc.review",submission_id=s.id))
            if request.form.get("checked")!="on" or not all(private_path(k).is_file() for k in (s.id_key,s.photo_key,*([s.guardian_key] if s.guardian_key else []))):
                flash("Confirm that the required private evidence has been manually reviewed.")
                return redirect(url_for("kyc.review",submission_id=s.id))
        s.status=decision; s.reviewer_id=current_user.id; s.reviewed_at=now(); s.feedback=feedback
        p.kyc_status=decision
        audit("kyc_"+decision,"kyc_submission",s.id)
        db.session.commit()
        flash("KYC decision saved.")
        return redirect(url_for("kyc.review",submission_id=s.id))
    return render_template("kyc_review.html",s=s,age=age_on(s.date_of_birth),enabled=current_app.config["KYC_TEST_UPLOADS_ENABLED"])
