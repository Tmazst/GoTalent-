"""One real-cash acceptance test; intentionally separate from public fundraising."""
from uuid import uuid4
from flask import Blueprint, current_app, abort, flash, redirect, render_template, request, url_for, jsonify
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
    provider=configured()
    s=slot()
    c=tx=p=None
    ledger=None
    receipt_ref=None
    if s:
        c,tx,p=payment(s.value)
        ledger=FinancialLedgerEntry.query.filter_by(contribution_id=c.id,entry_type="live_test_contribution",is_mock=False).first()
        note=AuditLog.query.filter_by(entity="contribution",entity_id=str(c.id),action="mojapos_live_test_gateway_accepted").order_by(AuditLog.id.desc()).first()
        receipt_ref=note.details.get("provider_reference") if note and isinstance(note.details,dict) else None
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
        receipt_ref=receipt_ref,ready=ready,configured=bool(provider),last4=last4))
    response.headers["Cache-Control"]="no-store, private"
    return response


@bp.post("/live-payment-test/start")
@role_required("super_admin")
@limiter.limit("3/minute")
def start():
    provider=configured()
    if not provider or not provider.can_initiate:
        abort(403)
    if request.form.get("confirm")!="REAL E1":
        abort(400)
    if slot():
        flash("The one-time live test is already reserved. Check its status; do not retry.")
        return redirect(url_for("live_test.page"))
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
            return redirect(url_for("live_test.page"))
        abort(409)
    try:
        result=provider.initiate(amount=LIVE_TEST_AMOUNT,phone_number=provider.phone,external_id=ref)
        gateway=reference(result.get("transactionId"))
        if gateway.startswith(("init_","mock_")) or result.get("environment","LIVE")!="LIVE":
            raise ValueError()
    except (GatewayUnavailable,ValueError):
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
        db.session.add(AuditLog(action="mojapos_live_test_gateway_accepted",entity="contribution",
                                entity_id=str(c.id),details=details))
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            abort(409)
    return redirect(url_for("live_test.page"))


@bp.post("/live-payment-test/check")
@role_required("super_admin")
@limiter.limit("12/minute")
def check():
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
    return redirect(url_for("live_test.page"))
