"""One real-cash acceptance test; intentionally separate from public fundraising."""
from uuid import uuid4
from flask import Blueprint, current_app, abort, flash, redirect, render_template, request, url_for, jsonify
from flask_login import current_user
from sqlalchemy.exc import IntegrityError
from ..extensions import db, limiter
from ..models import Contribution, PaymentTransaction, Project, FinancialLedgerEntry, PlatformSetting, AuditLog
from ..payments import (LiveTestProvider, GatewayUnavailable, LIVE_TEST_PROVIDER, LIVE_TEST_AMOUNT,
                        initiation_payload, reference, status_confirmation)
from ..services import role_required, audit

bp=Blueprint("live_test",__name__,url_prefix="/admin")
SLOT="mojapos_live_acceptance_test_v1"


def configured():
    try:
        return LiveTestProvider(current_app.config)
    except GatewayUnavailable:
        return None


def slot():
    return PlatformSetting.query.filter_by(key=SLOT).first()


def readiness():
    """Read-only, secret-free diagnostics; never contacts the gateway."""
    cfg=current_app.config
    slug=cfg.get("MOJAPOS_LIVE_TEST_PROJECT_SLUG","")
    p=Project.query.filter_by(slug=slug).first() if slug else None
    phone=str(cfg.get("MOJAPOS_LIVE_TEST_PHONE") or "").strip().replace(" ","")
    try:
        initiation_payload(amount=LIVE_TEST_AMOUNT,phone_number=phone,external_id="preview-reference")
        phone_ok=True
    except ValueError:
        phone_ok=False
    s=slot()
    c=Contribution.query.filter_by(public_reference=s.value,is_mock=False).first() if s else None
    checks=[
        ("Live test initiation enabled",bool(cfg.get("MOJAPOS_LIVE_TEST_ENABLED"))),
        ("Live reconciliation enabled",bool(cfg.get("MOJAPOS_LIVE_TEST_RECONCILIATION_ENABLED"))),
        ("Mock mode disabled",not cfg.get("MOJAPOS_MOCK_MODE")),
        ("Sandbox mode disabled",not cfg.get("MOJAPOS_SANDBOX_ENABLED")),
        ("Environment is LIVE",cfg.get("MOJAPOS_EXPECTED_ENVIRONMENT")=="LIVE"),
        ("MojaPOS production API URL correct",str(cfg.get("MOJAPOS_API_URL","")).rstrip("/")=="https://mojapos.com/api"),
        ("API key configured",bool(str(cfg.get("MOJAPOS_API_KEY") or "").strip())),
        ("Webhook signing secret configured",bool(str(cfg.get("MOJAPOS_WEBHOOK_SECRET") or "").strip())),
        ("Webhook signature verification enabled",bool(cfg.get("MOJAPOS_VERIFY_WEBHOOK_SIGNATURE"))),
        ("Configured project is an approved, published fictional project",bool(p and p.is_test and p.published and p.status=="approved")),
        ("Configured MTN test-phone format valid",phone_ok),
        ("One-time payment slot unused",s is None),
    ]
    return {"checks":checks,"ready":all(ok for _,ok in checks),"slug":slug,"project":p,
            "slot_status":c.status if c else ("reserved (investigate)" if s else "unused")}


def project_pilot():
    """Only the authenticated super administrator sees the project checkout affordance."""
    if not current_user.is_authenticated or not current_user.has_role("super_admin"):
        return None
    result=readiness()
    s=slot()
    c=None
    if s:
        c=Contribution.query.filter_by(public_reference=s.value,is_mock=False).first()
    p=db.session.get(Project,c.project_id) if c else result["project"]
    if not p or not p.is_test or not p.published:
        return None
    return {"slug":p.slug,"status":c.status if c else None,"ready":result["ready"],
            "has_attempt":bool(s),
            "amount":c.amount if c and c.status=="verified" and FinancialLedgerEntry.query.filter_by(
                contribution_id=c.id,entry_type="live_test_contribution",is_mock=False).first() else None}


def project_checkout_url(slug):
    pilot=project_pilot()
    if not pilot or pilot["slug"]!=slug:
        abort(404)
    return pilot


def payment(ref, lock=False):
    q=Contribution.query.filter_by(public_reference=ref,is_mock=False)
    if lock:
        q=q.populate_existing().with_for_update()
    c=q.first_or_404()
    # Only the one dedicated acceptance-test intent may ever be reconciled here.
    s=slot()
    if not s or s.value!=ref:
        abort(409)
    q=PaymentTransaction.query.filter_by(contribution_id=c.id,is_mock=False,provider=LIVE_TEST_PROVIDER)
    if lock:
        q=q.populate_existing().with_for_update()
    tx=q.one_or_none()
    if not tx:
        abort(409)
    p=db.get_or_404(Project,c.project_id)
    if not p.is_test or c.amount!=LIVE_TEST_AMOUNT or tx.amount!=LIVE_TEST_AMOUNT:
        abort(409)
    return c,tx,p


def settle_live(confirmation):
    """Authenticated confirmation only; caller commits in the same transaction."""
    c,tx,p=payment(confirmation.external_id,lock=True)
    if (confirmation.environment!="LIVE" or confirmation.currency!="SZL"
            or confirmation.amount!=c.amount or confirmation.status not in ("verified","failed")
            or confirmation.gateway_id.startswith(("init_","mock_"))):
        abort(409)
    if tx.provider_reference=="init_"+c.public_reference and c.status==tx.status=="pending":
        tx.provider_reference=confirmation.gateway_id
    if tx.provider_reference!=confirmation.gateway_id:
        abort(409)
    if c.status==tx.status==confirmation.status:
        return False
    if c.status!="pending" or tx.status!="pending":
        # A conflicting terminal event requires provider investigation.
        abort(409)
    c.status=tx.status=confirmation.status
    if c.status=="verified":
        db.session.add(FinancialLedgerEntry(project_id=p.id,contribution_id=c.id,
            entry_type="live_test_contribution",amount=c.amount,
            event_reference="live-test:"+c.public_reference,is_mock=False))
    audit("mojapos_live_test_"+confirmation.status,"contribution",c.id)
    return True


@bp.get("/live-payment-test")
@role_required("super_admin")
def page():
    return render_checkout()


def render_checkout(slug=None):
    if slug is not None:
        project_checkout_url(slug)
    diagnostics=readiness()
    provider=configured()
    s=slot()
    c=tx=p=None
    ledger=None
    receipt_ref=None
    gateway_diagnostic=None
    if s:
        c,tx,p=payment(s.value)
        ledger=FinancialLedgerEntry.query.filter_by(contribution_id=c.id,entry_type="live_test_contribution",is_mock=False).first()
        note=AuditLog.query.filter_by(entity="contribution",entity_id=str(c.id),action="mojapos_live_test_gateway_accepted").order_by(AuditLog.id.desc()).first()
        receipt_ref=note.details.get("provider_reference") if note and isinstance(note.details,dict) else None
        diagnostic=AuditLog.query.filter_by(entity="contribution",entity_id=str(c.id),action="mojapos_live_test_gateway_uncertain").order_by(AuditLog.id.desc()).first()
        if diagnostic and isinstance(diagnostic.details,dict):
            gateway_diagnostic=diagnostic.details
    else:
        p=Project.query.filter_by(slug=current_app.config["MOJAPOS_LIVE_TEST_PROJECT_SLUG"],is_test=True,published=True,status="approved").first()
    ready=False
    last4=None
    if provider and provider.can_initiate and p and not s:
        try:
            initiation_payload(amount=LIVE_TEST_AMOUNT,phone_number=provider.phone,external_id="preview-reference")
            ready=True
            last4=provider.phone[-4:]
        except ValueError:
            pass
    response=current_app.make_response(render_template("live_payment_test.html",c=c,tx=tx,p=p,ledger=ledger,
        receipt_ref=receipt_ref,gateway_diagnostic=gateway_diagnostic,ready=ready and diagnostics["ready"],configured=bool(provider),last4=last4,diagnostics=diagnostics,checkout_slug=slug))
    response.headers["Cache-Control"]="no-store, private"
    return response


@bp.post("/live-payment-test/start")
@role_required("super_admin")
@limiter.limit("3/minute")
def start():
    return start_checkout()


def start_checkout(slug=None):
    if slug is not None:
        project_checkout_url(slug)
    destination=url_for("public.live_support",slug=slug) if slug is not None else url_for("live_test.page")
    provider=configured()
    if not provider or not provider.can_initiate:
        abort(403)
    if request.form.get("confirm")!="REAL E1":
        abort(400)
    if slot():
        flash("The one-time live test is already reserved. Check its status; do not retry.")
        return redirect(destination)
    p=Project.query.filter_by(slug=current_app.config["MOJAPOS_LIVE_TEST_PROJECT_SLUG"],is_test=True,
                              published=True,status="approved").populate_existing().with_for_update().first_or_404()
    ref=str(uuid4())
    try:
        initiation_payload(amount=LIVE_TEST_AMOUNT,phone_number=provider.phone,external_id=ref)
    except ValueError:
        abort(403)
    # Reserve the unique slot before sending a network request. Even a failed
    # or uncertain attempt cannot cause a second charge via a later submission.
    try:
        db.session.add(PlatformSetting(key=SLOT,value=ref))
        c=Contribution(project_id=p.id,public_reference=ref,amount=LIVE_TEST_AMOUNT,status="pending",is_mock=False)
        db.session.add(c)
        db.session.flush()
        db.session.add(PaymentTransaction(contribution_id=c.id,provider=LIVE_TEST_PROVIDER,
            provider_reference="init_"+ref,amount=LIVE_TEST_AMOUNT,status="pending",is_mock=False))
        audit("mojapos_live_test_initiated","contribution",c.id)
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        if slot():
            return redirect(destination)
        abort(409)
    current_app.logger.warning("MojaPOS live test outbound POST /payments/pay ref=%s",ref)
    try:
        result=provider.initiate(amount=LIVE_TEST_AMOUNT,phone_number=provider.phone,external_id=ref)
        gateway=reference(result.get("transactionId"))
        if gateway.startswith(("init_","mock_")) or result.get("environment","LIVE")!="LIVE":
            raise ValueError()
    except (GatewayUnavailable,ValueError) as exc:
        details=exc.diagnostic() if isinstance(exc,GatewayUnavailable) else {"category":"invalid_initiation_response","http_status":getattr(provider,"last_http_status",None)}
        current_app.logger.warning("MojaPOS live test uncertain ref=%s category=%s http_status=%s",ref,details["category"],details["http_status"])
        c,tx,p=payment(ref,lock=True)
        db.session.add(AuditLog(action="mojapos_live_test_gateway_uncertain",entity="contribution",
                                entity_id=str(c.id),details=details))
        db.session.commit()
        flash("Initiation is uncertain. Keep the saved reference and check MojaPOS; do not repeat the payment.")
    else:
        c,tx,p=payment(ref,lock=True)
        if tx.provider_reference=="init_"+ref and c.status==tx.status=="pending":
            tx.provider_reference=gateway
        elif tx.provider_reference!=gateway:
            abort(409)
        # Provider reference is a candidate for comparison with the WhatsApp
        # receipt, not assumed to be the same identifier. Store only a bounded safe value.
        details={}
        try:
            details["provider_reference"]=reference(result.get("providerReference"))
        except ValueError:
            pass
        current_app.logger.warning("MojaPOS live test gateway ID recorded ref=%s",ref)
        db.session.add(AuditLog(action="mojapos_live_test_gateway_accepted",entity="contribution",
                                entity_id=str(c.id),details=details))
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            abort(409)
    return redirect(destination)


@bp.post("/live-payment-test/check")
@role_required("super_admin")
@limiter.limit("12/minute")
def check():
    return check_checkout()


def check_checkout(slug=None):
    if slug is not None:
        project_checkout_url(slug)
    destination=url_for("public.live_support",slug=slug) if slug is not None else url_for("live_test.page")
    provider=configured()
    s=slot()
    if not provider or not s:
        abort(403)
    ref=s.value
    c,tx,p=payment(ref)
    if c.status=="pending" and not tx.provider_reference.startswith("init_"):
        gateway=tx.provider_reference
        db.session.rollback()
        try:
            confirmation=status_confirmation(provider.status(gateway),ref,gateway)
        except (ValueError,GatewayUnavailable):
            flash("Payment is still unconfirmed. Check again later.")
        else:
            settle_live(confirmation)
            try:
                db.session.commit()
            except IntegrityError:
                db.session.rollback()
                abort(409)
    c=Contribution.query.filter_by(public_reference=ref,is_mock=False).populate_existing().first_or_404()
    if request.headers.get("Accept")=="application/json":
        return jsonify(status=c.status)
    return redirect(destination)

def inspect_live_attempt(gateway_id=None, apply=False):
    """Inspect persisted data, or do an authenticated GET against a supplied gateway ID.

    Never sends a payment POST. Only terminal matching responses may be applied.
    """
    s=slot()
    if not s:
        return {"slot":"unused"}
    c,tx,p=payment(s.value)
    result={"slot":"reserved","reference":c.public_reference,"status":c.status,
            "amount":str(c.amount),"provider":tx.provider,
            "gateway_recorded":not tx.provider_reference.startswith("init_"),
            "gateway_id":tx.provider_reference if not tx.provider_reference.startswith("init_") else None}
    note=AuditLog.query.filter_by(entity="contribution",entity_id=str(c.id),action="mojapos_live_test_gateway_uncertain").order_by(AuditLog.id.desc()).first()
    if note and isinstance(note.details,dict):
        result["diagnostic"]=note.details
    if not gateway_id:
        if apply:
            raise ValueError("A verified merchant gateway ID is required for apply")
        return result
    provider=configured()
    if not provider:
        raise ValueError("Live reconciliation is not configured")
    gateway_id=reference(gateway_id)
    if gateway_id.startswith(("init_","mock_")):
        raise ValueError("Use the actual MojaPOS transaction ID")
    if result["gateway_recorded"] and tx.provider_reference!=gateway_id:
        raise ValueError("Gateway ID differs from saved transaction")
    ref=c.public_reference
    amount=c.amount
    db.session.rollback()
    try:
        record=provider.status(gateway_id)
    except GatewayUnavailable as exc:
        result["lookup_diagnostic"]=exc.diagnostic()
        return result
    try:
        confirmation=status_confirmation(record,ref,gateway_id)
        if confirmation.environment!="LIVE" or confirmation.amount!=amount:
            raise ValueError("Environment or amount mismatch")
    except ValueError:
        result["lookup"]="Response did not establish a matching terminal LIVE transaction"
        return result
    result["lookup"]="Authenticated matching terminal LIVE transaction"
    result["confirmed_status"]=confirmation.status
    if apply:
        settle_live(confirmation)
        db.session.commit()
        result["applied"]=True
    return result
