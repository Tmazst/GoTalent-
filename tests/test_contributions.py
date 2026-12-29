import re
import hashlib
import hmac
from dataclasses import replace
from decimal import Decimal
import pytest
from werkzeug.exceptions import Conflict
from test_kyc import app, login
from test_project_workflow import verified, submit
from app.models import Project, Contribution, PaymentTransaction, FinancialLedgerEntry, AuditLog
from app.services import verified_total
from app.payments import MockProvider, initiation_payload, verify_signature, parse_callback, money
from app.blueprints.contributions import settle_mock


def published(app):
    c, admin = verified(app)
    assert submit(c).status_code == 302
    p=Project.query.one()
    admin.post(f"/admin/projects/{p.id}",data={"decision":"approved","checked":"on"})
    admin.post(f"/admin/projects/{p.id}",data={"decision":"publish","checked":"on","publish_cover":"on"})
    return p, admin


def start(app,p,amount="50.50"):
    public=app.test_client()
    path=f"/projects/{p.slug}/support"
    r=public.get(path)
    assert r.status_code==200
    nonce=re.search(rb'name="nonce" value="([^"]+)"',r.data).group(1).decode()
    data={"nonce":nonce,"amount":amount,"test_data":"on"}
    r=public.post(path,data=data)
    assert r.status_code==302
    return public, path, data, r


def test_contribution_success_and_replay(app):
    p,admin=published(app)
    assert app.test_client().get(f"/projects/{p.slug}/support").status_code==403
    app.config["CONTRIBUTION_TEST_ENABLED"]=True
    public,path,data,r=start(app,p)
    c=Contribution.query.one()
    tx=PaymentTransaction.query.one()
    assert c.status==tx.status=="pending" and c.is_mock and tx.is_mock
    assert b"awaiting administrator" in public.get(r.location).data
    assert public.post(path,data=data).location==r.location
    assert public.post(path,data={**data,"amount":"2"}).status_code==409
    assert Contribution.query.count()==1 and FinancialLedgerEntry.query.count()==0
    url=f"/admin/contributions/{c.id}/simulate"
    assert login(app,"reviewer@example.test").post(url,data={"outcome":"success"}).status_code==403
    assert admin.get("/admin/contributions").status_code==200
    assert admin.post(url,data={"outcome":"success"}).status_code==302
    assert c.status==tx.status=="verified"
    assert admin.post(url,data={"outcome":"success"}).status_code==302
    assert admin.post(url,data={"outcome":"failed"}).status_code==409
    assert FinancialLedgerEntry.query.count()==1
    assert FinancialLedgerEntry.query.one().is_mock
    assert AuditLog.query.filter_by(action="mock_contribution_verified").count()==1
    assert verified_total(p.id)==Decimal("0")
    detail=public.get(f"/projects/{p.slug}").data
    assert b"E50.50" in detail and c.public_reference.encode() in detail and b"E0.00" in detail
    assert tx.provider_reference.encode() not in detail
    assert public.get("/verify-contribution",query_string={"reference":c.public_reference}).location==r.location
    assert b"No publicly available" in public.get("/verify-contribution",query_string={"reference":tx.provider_reference}).data
    admin.post(f"/admin/projects/{p.id}",data={"decision":"unpublish"})
    assert public.get(r.location).status_code==404


def test_failed_and_gates(app):
    p,admin=published(app)
    app.config["CONTRIBUTION_TEST_ENABLED"]=True
    public,path,data,r=start(app,p,"1.00")
    c=Contribution.query.one()
    assert admin.post(f"/admin/contributions/{c.id}/simulate",data={"outcome":"failed"}).status_code==302
    assert c.status=="failed" and FinancialLedgerEntry.query.count()==0
    assert admin.post(f"/admin/contributions/{c.id}/simulate",data={"outcome":"success"}).status_code==409
    app.config["MOJAPOS_MOCK_MODE"]=False
    assert public.get(path).status_code==403
    assert admin.post(f"/admin/contributions/{c.id}/simulate",data={"outcome":"failed"}).status_code==403
    assert not app.config["PAYMENTS_ENABLED"] and not app.config["FUNDRAISING_ENABLED"]


def test_mismatched_settlement(app):
    p,admin=published(app)
    app.config["CONTRIBUTION_TEST_ENABLED"]=True
    start(app,p)
    c=Contribution.query.one();tx=PaymentTransaction.query.one()
    conf=MockProvider().confirmation(reference=c.public_reference,gateway_id=tx.provider_reference,amount=c.amount,success=True)
    for wrong in (replace(conf,amount=Decimal("1")),replace(conf,environment="LIVE"),replace(conf,external_id="bad_reference"),replace(conf,currency="USD"),replace(conf,gateway_id="wrong_gateway")):
        with pytest.raises(Conflict): settle_mock(c,tx,p,wrong)
    assert c.status=="pending" and FinancialLedgerEntry.query.count()==0


@pytest.mark.parametrize("value",["0","-1","1.001","nan","Infinity","100000.01","junk",None,True])
def test_bad_amount(value):
    with pytest.raises(ValueError): money(value)


def test_contract():
    payload=initiation_payload(amount="12.34",phone_number="+26876000000",external_id="test-reference")
    assert payload["provider"]=="MTN_MOMO" and payload["currency"]=="SZL" and payload["metadata"]["externalId"]=="test-reference"
    body=b'{"test":true}';secret="synthetic-secret"
    sig="sha256="+hmac.new(secret.encode(),body,hashlib.sha256).hexdigest()
    assert verify_signature(body,sig,secret)
    assert not verify_signature(body+b" ",sig,secret)
    assert not verify_signature(body,sig,"")
    with pytest.raises(ValueError): parse_callback({"event":"payment.success"})


def test_status_lookup_contract():
    from app.payments import status_confirmation
    record={"status":"COMPLETED","transactionId":"gateway_123","reference":"test-reference",
            "providerResponse":{"externalId":"test-reference"},"amount":"12.34","currency":"SZL","environment":"SANDBOX"}
    assert status_confirmation(record,"test-reference","gateway_123").amount==Decimal("12.34")
    for update in ({"status":"PENDING"},{"currency":"USD"},{"transactionId":"wrong_gateway"},{"providerResponse":{"externalId":"wrong_ref"}}):
        with pytest.raises(ValueError): status_confirmation({**record,**update},"test-reference","gateway_123")
