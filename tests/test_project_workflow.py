from pathlib import Path
from test_kyc import app, login, post, image
from app.models import Category, KYCSubmission, Project, ProjectMedia, ProjectBudget, ProjectReview, ApplicantProfile
from app.extensions import db

def verified(app):
    app.config["PROJECT_TEST_SUBMISSIONS_ENABLED"]=True
    c=login(app); assert post(c).status_code==302
    s=KYCSubmission.query.one()
    admin=login(app,"admin@example.test")
    assert admin.post(f"/admin/kyc/{s.id}",data={"decision":"verified","checked":"on"}).status_code==302
    assert s.status=="verified"
    return c,admin

def proposal(**overrides):
    data={"title":"Fictional tailoring project","public_name":"Test Talent","category_id":str(Category.query.first().id),
          "funding_target":"500.00","introduction":"Fictional apprentice with experience.",
          "description":"A sample sewing project for testing.","current_progress":"I have practiced making samples.",
          "challenges":"I need fictional materials and supplies.","expected_outcome":"Create a sample product line.",
          "budget_description":["Fabric","Equipment"],"budget_amount":["200.00","300.00"],"evidence":image(),
          "evidence_url":"https://example.test/video","cover_consent":"on","test_data":"on","action":"submit"}
    data.update(overrides); return data

def submit(c,**kwargs):
    return c.post("/applicant/projects/new",data=proposal(**kwargs),content_type="multipart/form-data")

def test_gate(app):
    app.config["PROJECT_TEST_SUBMISSIONS_ENABLED"]=True
    c=login(app)
    assert c.get("/applicant/projects").status_code==200
    assert c.get("/applicant/projects/new").status_code==200
    assert submit(c).status_code==200
    assert Project.query.count()==0
    assert submit(c,action="draft").status_code==302
    p=Project.query.one()
    assert p.status=="draft" and p.kyc_submission_id is None and not p.published
    assert c.get(f"/applicant/projects/{p.id}/edit").status_code==200
    assert c.post(f"/applicant/projects/{p.id}/edit",data=proposal(evidence=[]),content_type="multipart/form-data").status_code==200
    assert p.status=="draft"
    assert post(c).status_code==302
    admin=login(app,"admin@example.test")
    kyc=KYCSubmission.query.one()
    assert admin.post(f"/admin/kyc/{kyc.id}",data={"decision":"verified","checked":"on"}).status_code==302
    assert c.post(f"/applicant/projects/{p.id}/edit",data=proposal(evidence=[]),content_type="multipart/form-data").status_code==302
    assert p.status=="submitted" and p.kyc_submission_id==kyc.id

def test_full_review_publish_and_unpublish(app):
    c,admin=verified(app)
    assert c.get("/applicant/projects/new").status_code==200
    r=submit(c);assert r.status_code==302
    p=Project.query.one();assert p.is_test and p.status=="submitted" and not p.published
    assert ProjectBudget.query.count()==2 and ProjectMedia.query.count()==1
    m=ProjectMedia.query.one()
    assert c.get(f"/applicant/projects/{p.id}").status_code==200
    assert c.get(f"/project-evidence/{m.id}").status_code==200
    assert login(app,"b@example.test").get(f"/project-evidence/{m.id}").status_code==404
    assert c.get(f"/projects/{p.slug}").status_code==404
    reviewer=login(app,"reviewer@example.test")
    assert reviewer.get("/admin/projects").status_code==200
    assert reviewer.get(f"/admin/projects/{p.id}").status_code==200
    assert reviewer.post(f"/admin/projects/{p.id}",data={"decision":"approved","checked":"on"}).status_code==302
    assert p.status=="approved" and not p.published
    assert reviewer.post(f"/admin/projects/{p.id}",data={"decision":"publish","checked":"on"}).status_code==403
    assert admin.post(f"/admin/projects/{p.id}",data={"decision":"publish","checked":"on","publish_cover":"on"}).status_code==302
    assert p.published and m.publish_allowed
    public=app.test_client()
    r=public.get(f"/projects/{p.slug}")
    assert r.status_code==200 and b"Fictional development project" in r.data and b"example.test/video" not in r.data
    assert public.get(f"/projects/{p.slug}/image/{m.id}").status_code==200
    assert admin.post(f"/admin/projects/{p.id}",data={"decision":"unpublish"}).status_code==302
    assert public.get(f"/projects/{p.slug}/image/{m.id}").status_code==404
    assert ProjectReview.query.count()==3

def test_draft_budget_and_corrections(app):
    c,admin=verified(app)
    assert submit(c,budget_amount=["200","299"]).status_code==200
    assert Project.query.count()==0
    assert submit(c,action="draft",description="",budget_amount=["100","200"]).status_code==302
    p=Project.query.one();assert p.status=="draft"
    assert c.get(f"/applicant/projects/{p.id}/edit").status_code==200
    assert c.post(f"/applicant/projects/{p.id}/edit",data=proposal(evidence=[]),content_type="multipart/form-data").status_code==302
    assert p.status=="submitted"
    assert admin.post(f"/admin/projects/{p.id}",data={"decision":"changes_requested","notes":"Improve the fictional budget."}).status_code==302
    assert p.status=="changes_requested"
    assert c.post(f"/applicant/projects/{p.id}/edit",data=proposal(evidence=[]),content_type="multipart/form-data").status_code==302
    assert p.status=="submitted" and ProjectBudget.query.count()==2

def test_no_cover_without_consent(app):
    c,admin=verified(app);submit(c,cover_consent="")
    p=Project.query.one();m=ProjectMedia.query.one()
    admin.post(f"/admin/projects/{p.id}",data={"decision":"approved","checked":"on"})
    admin.post(f"/admin/projects/{p.id}",data={"decision":"publish","checked":"on","publish_cover":"on"})
    assert p.published and not m.publish_allowed
    assert app.test_client().get(f"/projects/{p.slug}/image/{m.id}").status_code==404
