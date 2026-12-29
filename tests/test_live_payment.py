from decimal import Decimal
from test_kyc import app, login
from test_contributions import published, signed_callback
from app.models import Contribution, PaymentTransaction, FinancialLedgerEntry, PlatformSetting
from app.payments import LiveTestProvider, GatewayUnavailable
from app.services import verified_total
from app.blueprints.live_test import SLOT

URL="/admin/live-payment-test"

def configure(app,p):
    app.config.update(MOJAPOS_LIVE_TEST_ENABLED=True,MOJAPOS_LIVE_TEST_RECONCILIATION_ENABLED=True,
        MOJAPOS_LIVE_TEST_PROJECT_SLUG=p.slug,MOJAPOS_LIVE_TEST_PHONE="+26876000000",
        MOJAPOS_API_URL="https://mojapos.com/api",MOJAPOS_API_KEY="test-key",MOJAPOS_WEBHOOK_SECRET="test-secret",
        MOJAPOS_MOCK_MODE=False,MOJAPOS_SANDBOX_ENABLED=False,MOJAPOS_EXPECTED_ENVIRONMENT="LIVE",
        MOJAPOS_VERIFY_WEBHOOK_SIGNATURE=True,CONTRIBUTION_TEST_ENABLED=False)


def test_live_test_access_and_idempotency(app,monkeypatch):
    p,admin=published(app)
    assert admin.post(URL+"/start",data={"confirm":"REAL E1"}).status_code==403
    configure(app,p)
    calls=[]
    def request(self,method,path,payload=None):
        calls.append((method,path,payload))
        assert method=="POST"
        return {"transactionId":"gateway_live_123","providerReference":"receipt_123","status":"PENDING","environment":"LIVE"}
    monkeypatch.setattr(LiveTestProvider,"_request",request)
    public=app.test_client()
    assert public.post(URL+"/start",data={"confirm":"REAL E1"}).status_code==302
    assert login(app,"reviewer@example.test").post(URL+"/start",data={"confirm":"REAL E1"}).status_code==403
    assert public.get(f"/projects/{p.slug}/support").status_code==403
    assert admin.get(URL).status_code==200
    assert admin.post(URL+"/start",data={"confirm":"wrong"}).status_code==400
    assert admin.post(URL+"/start",data={"confirm":"REAL E1","amount":"500","phone":"ignored"}).status_code==302
    c=Contribution.query.one();tx=PaymentTransaction.query.one()
    assert c.amount==Decimal("1.00") and not c.is_mock and not tx.is_mock and c.status=="pending"
    assert calls[0][1]=="/payments/pay" and calls[0][2]["amount"]==1.0 and calls[0][2]["phoneNumber"]=="26876000000"
    assert admin.post(URL+"/start",data={"confirm":"REAL E1"}).status_code==302 and len(calls)==1
    assert PlatformSetting.query.filter_by(key=SLOT).count()==1
    assert public.get(f"/contributions/{c.public_reference}").status_code==404
    assert public.post("/payments/mojapos/webhook",json={}).status_code==403
    assert signed_callback(public,c,gateway="gateway_live_123",environment="SANDBOX").status_code==400
    assert signed_callback(public,c,gateway="wrong_gateway",environment="LIVE").status_code==409
    wrong={"transactionId":"gateway_live_123","amount":"2.00","currency":"SZL","status":"COMPLETED","providerResponse":{"externalId":c.public_reference}}
    assert signed_callback(public,c,environment="LIVE",data=wrong).status_code==409
    # Disabling initiation does not block reconciliation of money already sent.
    app.config["MOJAPOS_LIVE_TEST_ENABLED"]=False
    assert signed_callback(public,c,gateway="gateway_live_123",environment="LIVE").status_code==200
    assert signed_callback(public,c,gateway="gateway_live_123",environment="LIVE").status_code==200
    assert c.status==tx.status=="verified"
    entry=FinancialLedgerEntry.query.one()
    assert not entry.is_mock and entry.entry_type=="live_test_contribution" and entry.amount==Decimal("1.00")
    assert verified_total(p.id)==0 and verified_total()==0
    assert b"receipt_123" in admin.get(URL).data and b"Verified real acceptance-test ledger" in admin.get(URL).data
    assert b"receipt_123" not in public.get(f"/projects/{p.slug}").data


def test_unknown_initiation_never_retried(app,monkeypatch):
    p,admin=published(app)
    configure(app,p)
    calls=[]
    def request(self,*args,**kwargs):
        calls.append(1)
        raise GatewayUnavailable()
    monkeypatch.setattr(LiveTestProvider,"_request",request)
    assert admin.post(URL+"/start",data={"confirm":"REAL E1"}).status_code==302
    c=Contribution.query.one();tx=PaymentTransaction.query.one()
    assert tx.provider_reference=="init_"+c.public_reference and c.status=="pending"
    assert admin.post(URL+"/start",data={"confirm":"REAL E1"}).status_code==302 and len(calls)==1
    assert signed_callback(app.test_client(),c,gateway="gateway_live_123",environment="LIVE").status_code==200
    assert c.status=="verified" and FinancialLedgerEntry.query.count()==1


def test_status_lookup_automatic_real_ledger(app,monkeypatch):
    p,admin=published(app);configure(app,p)
    def request(self,method,path,payload=None):
        if method=="POST":return {"transactionId":"gateway_live_123"}
        c=Contribution.query.one()
        return {"transactionId":"gateway_live_123","reference":c.public_reference,"status":"COMPLETED","currency":"SZL","environment":"LIVE","amount":"1.00"}
    monkeypatch.setattr(LiveTestProvider,"_request",request)
    assert admin.post(URL+"/start",data={"confirm":"REAL E1"}).status_code==302
    assert admin.post(URL+"/check",headers={"Accept":"application/json"}).json["status"]=="verified"
    assert FinancialLedgerEntry.query.count()==1


def test_live_config_fail_closed(app):
    p,admin=published(app);configure(app,p)
    for key,value in (("MOJAPOS_EXPECTED_ENVIRONMENT","SANDBOX"),("MOJAPOS_MOCK_MODE",True),
                      ("MOJAPOS_SANDBOX_ENABLED",True),("MOJAPOS_VERIFY_WEBHOOK_SIGNATURE",False),
                      ("MOJAPOS_API_KEY",""),("MOJAPOS_LIVE_TEST_RECONCILIATION_ENABLED",False)):
        old=app.config[key];app.config[key]=value
        assert admin.post(URL+"/start",data={"confirm":"REAL E1"}).status_code==403
        app.config[key]=old
    assert Contribution.query.count()==0
