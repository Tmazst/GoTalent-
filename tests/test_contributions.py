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


def start(app,p,amount="50.50",**overrides):
    public=app.test_client()
    path=f"/projects/{p.slug}/support"
    r=public.get(path)
    assert r.status_code==200
    nonce=re.search(rb'name="nonce" value="([^"]+)"',r.data).group(1).decode()
    data={"nonce":nonce,"amount":amount,"test_data":"on",**overrides}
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
    assert c.status==tx.status=="verified" and c.is_mock and tx.is_mock
    assert b"included" in public.get(r.location).data
    assert public.post(path,data=data).location==r.location
    assert public.post(path,data={**data,"amount":"2"}).status_code==409
    assert Contribution.query.count()==1 and FinancialLedgerEntry.query.count()==1
    assert admin.get("/admin/contributions").status_code==200
    assert admin.post(f"/admin/contributions/{c.id}/simulate",data={"outcome":"success"}).status_code==404
    assert FinancialLedgerEntry.query.one().is_mock
    assert AuditLog.query.filter_by(action="mojapos_test_verified").count()==1
    assert b"E50.50 test funds" in public.get("/projects").data
    assert b"E50.50 test funds" in public.get("/").data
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
    public,path,data,r=start(app,p,"1.00",mock_outcome="failed")
    c=Contribution.query.one()
    assert public.post(f"/contributions/{c.public_reference}/simulate",data={"outcome":"failed"}).status_code==302
    assert c.status=="failed" and FinancialLedgerEntry.query.count()==0
    assert public.post(f"/contributions/{c.public_reference}/simulate",data={"outcome":"success"}).status_code==409
    app.config["MOJAPOS_MOCK_MODE"]=False
    assert public.get(path).status_code==403
    assert public.post(f"/contributions/{c.public_reference}/simulate",data={"outcome":"failed"}).status_code==403
    assert not app.config["PAYMENTS_ENABLED"] and not app.config["FUNDRAISING_ENABLED"]


def test_mismatched_settlement(app):
    p,admin=published(app)
    app.config["CONTRIBUTION_TEST_ENABLED"]=True
    start(app,p)
    c=Contribution.query.one();tx=PaymentTransaction.query.one()
    from app.extensions import db
    # Use an independently pending legacy test, not a settled transaction.
    c=Contribution(project_id=p.id,amount=10,is_mock=True,status="pending");db.session.add(c);db.session.flush()
    tx=PaymentTransaction(contribution_id=c.id,provider="mojapos",provider_reference="mock_"+c.public_reference,amount=10,is_mock=True,status="pending");db.session.add(tx);db.session.commit()
    conf=MockProvider().confirmation(reference=c.public_reference,gateway_id=tx.provider_reference,amount=c.amount,success=True)
    for wrong in (replace(conf,amount=Decimal("1")),replace(conf,environment="LIVE"),replace(conf,external_id="bad_reference"),replace(conf,currency="USD"),replace(conf,gateway_id="wrong_gateway")):
        with pytest.raises(Conflict): settle_mock(c,tx,p,wrong)
    assert c.status=="pending" and FinancialLedgerEntry.query.filter_by(contribution_id=c.id).count()==0


@pytest.mark.parametrize("value",["0","-1","1.001","nan","Infinity","100000.01","junk",None,True])
def test_bad_amount(value):
    with pytest.raises(ValueError): money(value)


def test_contract():
    payload=initiation_payload(amount="12.34",phone_number="+26876000000",external_id="test-reference")
    assert payload["phoneNumber"]=="26876000000" and payload["provider"]=="MTN_MOMO" and payload["currency"]=="SZL" and payload["metadata"]["externalId"]=="test-reference"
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


def sandbox_config(app):
    app.config.update(CONTRIBUTION_TEST_ENABLED=True, MOJAPOS_MOCK_MODE=False, MOJAPOS_SANDBOX_ENABLED=True,
                      MOJAPOS_API_URL="https://mojapos.com/api", MOJAPOS_API_KEY="test-key",
                      MOJAPOS_WEBHOOK_SECRET="test-secret", MOJAPOS_EXPECTED_ENVIRONMENT="SANDBOX",
                      MOJAPOS_VERIFY_WEBHOOK_SIGNATURE=True)


def signed_callback(client,c,gateway="gateway_123",**updates):
    import json
    payload={"id":"callback_123", "event":"payment.success","environment":"SANDBOX","data":{
        "transactionId":gateway,"amount":str(c.amount),"currency":"SZL","status":"COMPLETED",
        "providerResponse":{"externalId":c.public_reference,"status":"COMPLETED"}}}
    payload.update(updates)
    raw=json.dumps(payload).encode()
    sig="sha256="+hmac.new(b"test-secret",raw,hashlib.sha256).hexdigest()
    return client.post("/payments/mojapos/webhook",data=raw,headers={"X-Platform-Signature":sig,"Content-Type":"application/json"})


def test_sandbox_callback_and_lookup(app,monkeypatch):
    from app.payments import SandboxProvider
    p,admin=published(app)
    sandbox_config(app)
    calls=[]
    def request(self,method,path,payload=None):
        calls.append((method,path,payload))
        if method=="POST":
            return {"transactionId":"gateway_123","status":"PENDING"}
        c=Contribution.query.one()
        return {"transactionId":"gateway_123","status":"COMPLETED","reference":c.public_reference,"amount":str(c.amount),"currency":"SZL","environment":"SANDBOX"}
    monkeypatch.setattr(SandboxProvider,"_request",request)
    public,path,data,r=start(app,p,phone="+26876000000")
    c=Contribution.query.one();tx=PaymentTransaction.query.one()
    assert c.status=="pending" and tx.provider=="mojapos_sandbox" and tx.provider_reference=="gateway_123"
    assert calls[0][0:2]==("POST","/payments/pay") and calls[0][2]["phoneNumber"]=="26876000000"
    assert public.post(path,data=data).status_code==302 and len(calls)==1
    assert public.post("/payments/mojapos/webhook",json={}).status_code==403
    assert signed_callback(public,c,environment="LIVE").status_code==400
    assert signed_callback(public,c,gateway="wrong_gateway").status_code==409
    assert public.post(f"/contributions/{c.public_reference}/simulate",data={"outcome":"success"}).status_code==403
    assert public.post(f"/contributions/{c.public_reference}/check",headers={"Accept":"application/json"}).json["status"]=="verified"
    assert calls[-1][:2]==("GET","/payments/status/gateway_123")
    assert signed_callback(public,c).status_code==200
    assert signed_callback(public,c).status_code==200
    assert FinancialLedgerEntry.query.count()==1 and FinancialLedgerEntry.query.one().is_mock
    assert verified_total(p.id)==0


def test_sandbox_uncertain_and_callback(app,monkeypatch):
    from app.payments import SandboxProvider,GatewayUnavailable
    p,admin=published(app)
    sandbox_config(app)
    calls=[]
    def request(self,*args,**kwargs):
        calls.append(1)
        raise GatewayUnavailable()
    monkeypatch.setattr(SandboxProvider,"_request",request)
    public,path,data,r=start(app,p,phone="76000000")
    c=Contribution.query.one();tx=PaymentTransaction.query.one()
    assert c.status=="pending" and tx.provider_reference=="init_"+c.public_reference
    assert public.post(path,data=data).status_code==302 and len(calls)==1
    assert signed_callback(public,c).status_code==200
    assert tx.provider_reference=="gateway_123" and c.status=="verified"
    assert FinancialLedgerEntry.query.count()==1


def test_sandbox_not_configured(app):
    p,admin=published(app)
    sandbox_config(app)
    app.config["MOJAPOS_EXPECTED_ENVIRONMENT"]="LIVE"
    assert app.test_client().get(f"/projects/{p.slug}/support").status_code==403
    assert app.test_client().post("/payments/mojapos/webhook",json={}).status_code==503


def test_sandbox_transport_contract(app,monkeypatch):
    import json
    from app.payments import SandboxProvider
    sandbox_config(app)
    captured=[]
    class Response:
        def __enter__(self): return self
        def __exit__(self,*args): pass
        def read(self,n): return b'{"transactionId":"gateway_123"}'
    class Opener:
        def open(self,req,timeout):
            captured.append(req)
            assert timeout==8
            return Response()
    monkeypatch.setattr("urllib.request.build_opener",lambda *args: Opener())
    provider=SandboxProvider(app.config)
    provider.initiate(amount="1.00",phone_number="+26876000000",external_id="test-reference")
    provider.status("gateway_123")
    req=captured[0]
    assert req.full_url=="https://mojapos.com/api/payments/pay" and req.get_method()=="POST"
    assert req.get_header("Authorization")=="Bearer test-key"
    assert json.loads(req.data)["metadata"]["externalId"]=="test-reference"
    assert captured[1].full_url=="https://mojapos.com/api/payments/status/gateway_123"
    assert captured[1].get_method()=="GET"
