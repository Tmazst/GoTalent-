import re
from flask import Blueprint, request, render_template, redirect, url_for, flash
from flask_login import login_user, logout_user, login_required, current_user
from sqlalchemy.exc import IntegrityError
from werkzeug.security import generate_password_hash, check_password_hash
from ..extensions import db, limiter
from ..models import User, Role, ApplicantProfile
from ..services import audit, setting

bp=Blueprint("auth",__name__)
DUMMY=generate_password_hash("not-a-real-account")
@bp.route("/register",methods=["GET","POST"])
@limiter.limit("5 per minute")
def register():
    if current_user.is_authenticated: return redirect(url_for("applicant.dashboard"))
    if request.method=="POST":
        email=request.form.get("email","").strip().lower()
        phone=request.form.get("phone","").strip()
        name=request.form.get("name","").strip()
        password=request.form.get("password","")
        if not setting("registration_enabled",False): flash("Registration is not available.")
        elif not 1<=len(name)<=100 or len(email)>254 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+",email) or not re.fullmatch(r"\+268[0-9]{8}",phone) or not 12<=len(password)<=128:
            flash("Enter a name, valid email, +268 phone and password of 12–128 characters.")
        else:
            role=Role.query.filter_by(name="applicant").first()
            if not role: return "Registration unavailable",503
            user=User(email=email,phone=phone,roles=[role]); user.set_password(password)
            try:
                db.session.add(user); db.session.flush()
                db.session.add(ApplicantProfile(user_id=user.id,display_name=name))
                audit("register","user",user.id,user.id); db.session.commit()
                return redirect(url_for("auth.login"))
            except IntegrityError:
                db.session.rollback(); flash("Unable to register with the supplied information.")
    return render_template("auth.html",register=True)
@bp.route("/login",methods=["GET","POST"])
@limiter.limit("8 per minute")
def login():
    if current_user.is_authenticated: return redirect(url_for("public.home"))
    if request.method=="POST":
        user=User.query.filter_by(email=request.form.get("email","").strip().lower()[:254]).first()
        password=request.form.get("password","")[:129]
        valid=check_password_hash(user.password_hash if user else DUMMY,password)
        if user and valid and user.active:
            login_user(user)
            return redirect(url_for("admin.dashboard") if user.has_role("admin","super_admin","reviewer","finance") else url_for("applicant.dashboard"))
        flash("Invalid sign-in details.")
    return render_template("auth.html",register=False)
@bp.post("/logout")
@login_required
def logout():
    logout_user()
    return redirect(url_for("public.home"))
