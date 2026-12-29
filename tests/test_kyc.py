from datetime import date
from io import BytesIO
from pathlib import Path
import pytest
from PIL import Image
from flask import g
from app import create_app
from app.extensions import db
from app.models import User, Role, ApplicantProfile, KYCSubmission, AuditLog
from app.kyc import eligible, age_on, today_eswatini

@pytest.fixture
def app(tmp_path):
    a=create_app({"TESTING":True,"SECRET_KEY":"test-only","SQLALCHEMY_DATABASE_URI":"sqlite:///:memory:",
        "WTF_CSRF_ENABLED":False,"RATELIMIT_ENABLED":False,"KYC_TEST_UPLOADS_ENABLED":True,
        "KYC_STORAGE_DIRECTORY":str(tmp_path/"private"),"PROJECT_STORAGE_DIRECTORY":str(tmp_path/"projects")})
    # The fixture retains one app context for in-memory database assertions.
    # Clear Flask-Login’s per-context cache after each synthetic request to
    # reproduce independent production request contexts.
    @a.teardown_request
    def clear_login_cache(error):
        g.pop("_login_user", None)
    with a.app_context():
        db.create_all()
        assert a.test_cli_runner().invoke(args=["seed"]).exit_code==0
        for email,phone,role in [("a@example.test","+26876000001","applicant"),("b@example.test","+26876000002","applicant"),
                ("admin@example.test","+26876000003","super_admin"),("reviewer@example.test","+26876000004","reviewer")]:
            u=User(email=email,phone=phone,roles=[Role.query.filter_by(name=role).one()])
            u.set_password("test-password-123");db.session.add(u);db.session.flush()
            if role=="applicant": db.session.add(ApplicantProfile(user_id=u.id,display_name="Example"))
        db.session.commit()
        yield a
        db.session.remove();db.drop_all()

def login(app,email="a@example.test"):
    c=app.test_client()
    assert c.post("/login",data={"email":email,"password":"test-password-123"}).status_code==302
    return c

def image():
    stream=BytesIO(); Image.new("RGB",(200,140),"white").save(stream,"PNG");stream.seek(0)
    return (stream,"example.png")

def birth(age):
    today=today_eswatini();return date(today.year-age,1,1).isoformat()

def data(age=22, **kwargs):
    d={"legal_name":"Example Applicant","date_of_birth":birth(age),"citizenship":"Eswatini","region":"Manzini",
        "test_data":"on","national_id":image(),"profile_photo":image()}
    d.update(kwargs);return d

def post(c,**kwargs):
    return c.post("/applicant/kyc",data=data(**kwargs),content_type="multipart/form-data")

def test_age_boundaries():
    today=date(2026,12,29)
    assert eligible(date(2010,12,29),"Eswatini",today)
    assert not eligible(date(2010,12,30),"Eswatini",today)
    assert eligible(date(1987,12,30),"Eswatini",today)
    assert not eligible(date(1987,12,29),"Eswatini",today)
    assert not eligible(date(2000,1,1),"Other",today)
    assert not eligible(date(2027,1,1),"Eswatini",today)

def test_submit_review_and_private_evidence(app):
    c=login(app); assert c.get("/applicant/kyc").status_code==200
    assert post(c).status_code==302
    s=KYCSubmission.query.one()
    assert s.is_test and s.status=="pending" and s.applicant.kyc_status=="pending"
    assert post(c).status_code==409
    f=Path(app.config["KYC_STORAGE_DIRECTORY"])/s.id_key
    assert f.exists() and f.stat().st_mode & 0o777==0o600
    r=c.get(f"/kyc/evidence/{s.id}/id")
    assert r.status_code==200 and "attachment" in r.headers["Content-Disposition"] and "no-store" in r.headers["Cache-Control"]
    assert c.get("/static/"+s.id_key).status_code==404
    assert login(app,"b@example.test").get(f"/kyc/evidence/{s.id}/id").status_code==404
    reviewer=login(app,"reviewer@example.test")
    assert reviewer.get("/admin/kyc").status_code==403
    assert reviewer.get(f"/kyc/evidence/{s.id}/id").status_code==404
    admin=login(app,"admin@example.test")
    assert admin.get("/admin/kyc").status_code==200
    assert admin.get(f"/admin/kyc/{s.id}").status_code==200
    assert admin.get(f"/kyc/evidence/{s.id}/photo").status_code==200
    assert admin.post(f"/admin/kyc/{s.id}",data={"decision":"verified"}).status_code==302
    assert s.status=="pending"
    assert admin.post(f"/admin/kyc/{s.id}",data={"decision":"verified","checked":"on"}).status_code==302
    assert s.status=="verified" and s.applicant.kyc_status=="verified"
    assert admin.post(f"/admin/kyc/{s.id}",data={"decision":"rejected","feedback":"test"}).status_code==409
    assert AuditLog.query.filter_by(action="kyc_verified").count()==1

def test_minor_guardian(app):
    c=login(app)
    assert post(c,age=17).status_code==200
    assert KYCSubmission.query.count()==0
    assert post(c,age=17,guardian_name="Example guardian",guardian_relationship="Parent",guardian_consent=image()).status_code==302
    assert KYCSubmission.query.one().guardian_key

def test_invalid_eligibility_and_files(app):
    c=login(app)
    assert post(c,age=15).status_code==200
    assert post(c,age=39).status_code==200
    assert post(c,citizenship="Other").status_code==200
    assert post(c,test_data="").status_code==200
    assert post(c,profile_photo=(BytesIO(b"fake"),"fake.jpg")).status_code==200
    assert KYCSubmission.query.count()==0
    assert list(Path(app.config["KYC_STORAGE_DIRECTORY"]).iterdir())==[]

def test_corrections_preserve_previous_submission(app):
    c=login(app); post(c)
    s=KYCSubmission.query.one(); admin=login(app,"admin@example.test")
    assert admin.post(f"/admin/kyc/{s.id}",data={"decision":"changes_requested"}).status_code==302
    assert s.status=="pending"
    assert admin.post(f"/admin/kyc/{s.id}",data={"decision":"changes_requested","feedback":"Retake sample image"}).status_code==302
    assert s.status=="changes_requested"
    assert post(c).status_code==302
    assert KYCSubmission.query.count()==2
    assert s.status=="changes_requested"

def test_disabled_and_csrf(app):
    c=login(app);app.config["KYC_TEST_UPLOADS_ENABLED"]=False
    assert post(c).status_code==503
    app.config["KYC_TEST_UPLOADS_ENABLED"]=True
    app.config["WTF_CSRF_ENABLED"]=True
    assert post(c).status_code==400
    assert KYCSubmission.query.count()==0

def test_no_self_review(app):
    c=login(app); post(c);s=KYCSubmission.query.one()
    u=User.query.filter_by(email="a@example.test").one()
    u.roles.append(Role.query.filter_by(name="admin").one());db.session.commit()
    assert c.post(f"/admin/kyc/{s.id}",data={"decision":"verified","checked":"on"}).status_code==403

def test_visible_not_submitted_and_receipt(app):
    c=login(app)
    assert b"No KYC application has been received yet" in c.get("/applicant/kyc").data
    r=post(c,profile_photo=(BytesIO(b"invalid"),"bad.jpg"))
    assert b"Not submitted." in r.data and b"Profile photo:" in r.data
    admin=login(app,"admin@example.test")
    assert b"Not submitted" in admin.get("/admin/kyc").data
    assert post(c).status_code==302
    assert b"Received successfully" in c.get("/applicant/kyc").data
    assert KYCSubmission.query.filter_by(status="pending").count()==1
