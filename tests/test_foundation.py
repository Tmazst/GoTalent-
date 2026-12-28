from decimal import Decimal
import pytest
from sqlalchemy.exc import IntegrityError
from app import create_app
from app.extensions import db
from app.models import User, Role, ApplicantProfile, Category, Project, Contribution, AuditLog, PlatformSetting, PaymentTransaction
from app.services import verified_total
from app.payments import DisabledProvider

@pytest.fixture
def app():
    app=create_app({"TESTING":True,"SECRET_KEY":"test-only","SQLALCHEMY_DATABASE_URI":"sqlite:///:memory:","WTF_CSRF_ENABLED":False,"RATELIMIT_ENABLED":False})
    with app.app_context():
        db.create_all()
        app.test_cli_runner().invoke(args=["seed"])
        yield app
        db.session.remove()
        db.drop_all()

@pytest.fixture
def client(app):
    return app.test_client()

def signup(client):
    return client.post("/register",data={"name":"Test Applicant","email":"test@example.test","phone":"+26876000001","password":"test-password-123"})

def signin(client,email="test@example.test"):
    return client.post("/login",data={"email":email,"password":"test-password-123"})

def admin_user():
    u=User(email="admin@example.test",phone="+26876000002",roles=[Role.query.filter_by(name="super_admin").one()])
    u.set_password("test-password-123");db.session.add(u);db.session.commit();return u

def test_public(client):
    for route in ["/","/projects","/categories","/about","/contact","/how-it-works","/verify-contribution","/register","/login"]:
        assert client.get(route).status_code==200
    assert client.get("/").headers["X-Frame-Options"]=="DENY"

def test_registration_login_profile(client):
    assert signup(client).status_code==302
    u=User.query.one()
    assert u.password_hash!="test-password-123" and u.check_password("test-password-123")
    assert AuditLog.query.filter_by(action="register").count()==1
    assert signin(client).status_code==302
    assert client.get("/applicant/").status_code==200
    assert client.post("/applicant/profile",data={"name":"Updated","region":"Manzini"}).status_code==302
    assert ApplicantProfile.query.one().display_name=="Updated"
    assert client.get("/admin/").status_code==403
    assert client.post("/logout").status_code==302

def test_bad_registration(client):
    assert client.post("/register",data={"name":"X","email":"invalid","phone":"1","password":"short"}).status_code==200
    assert User.query.count()==0

def test_duplicate_registration(client):
    signup(client);signup(client)
    assert User.query.count()==1

def test_admin(client):
    admin_user()
    signin(client,"admin@example.test")
    for route in ["/admin/","/admin/categories","/admin/users","/admin/settings","/admin/audit"]:
        assert client.get(route).status_code==200
    assert client.post("/admin/categories",data={"name":"Test category","order":20,"active":"on"}).status_code==302
    assert Category.query.filter_by(name="Test category").count()==1
    assert client.post("/admin/settings",data={}).status_code==302
    assert PlatformSetting.query.filter_by(key="registration_enabled").one().value is False
    assert AuditLog.query.count()==2

def test_anonymous_protected(client):
    for route in ["/admin/","/applicant/","/admin/audit"]:
        assert client.get(route).status_code==302

def test_mock_isolation(client):
    signup(client)
    p=Project(applicant_id=ApplicantProfile.query.one().id,category_id=Category.query.first().id,title="Project",slug="example",description="Test",funding_target=100,status="approved",published=True)
    db.session.add(p);db.session.flush()
    db.session.add_all([Contribution(project_id=p.id,amount=10,status="verified",is_mock=True),Contribution(project_id=p.id,amount=5,status="verified",is_mock=False),Contribution(project_id=p.id,amount=20,status="pending",is_mock=False)])
    db.session.commit()
    assert verified_total(p.id)==Decimal("5.00")
    assert b"E5.00" in client.get("/projects/example").data
    p.published=False;db.session.commit()
    assert client.get("/projects/example").status_code==404

def test_payments_closed(app,client):
    assert not app.config["PAYMENTS_ENABLED"] and not app.config["DISBURSEMENTS_ENABLED"]
    assert client.post("/payments/initiate").status_code==404
    with pytest.raises(RuntimeError): DisabledProvider().initiate()

def test_audit_immutable(client):
    signup(client); log=AuditLog.query.one(); log.action="changed"
    with pytest.raises(ValueError): db.session.commit()
    db.session.rollback()

def test_suspended_user(client):
    signup(client);u=User.query.one();u.active=False;db.session.commit()
    assert signin(client).status_code==200
    assert client.get("/applicant/").status_code==302

def test_csrf(app):
    app.config["WTF_CSRF_ENABLED"]=True
    assert app.test_client().post("/register",data={}).status_code==400
