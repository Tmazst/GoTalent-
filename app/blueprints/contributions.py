"""Contributor-led test payments and authenticated MojaPOS sandbox reconciliation."""
from uuid import uuid4
from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, url_for, jsonify
from itsdangerous import URLSafeTimedSerializer, BadSignature
from sqlalchemy.exc import IntegrityError
from ..extensions import db, limiter, csrf
from ..models import Contribution, PaymentTransaction, Project, FinancialLedgerEntry
from ..payments import (MockProvider, SandboxProvider, GatewayUnavailable, PROVIDER, SANDBOX_PROVIDER,
                        money, reference, initiation_payload, verify_signature, parse_callback, status_confirmation)
from ..services import role_required, audit

bp = Blueprint("contributions", __name__)


def enabled():
    if not current_app.config["CONTRIBUTION_TEST_ENABLED"]:
        return None
    if current_app.config["MOJAPOS_MOCK_MODE"]:
        return "mock"
    try:
        SandboxProvider(current_app.config)
        return "sandbox"
    except GatewayUnavailable:
        return None


def can_contribute(p):
    return bool(enabled() and p.is_test and p.published and p.status in ("approved", "fundraising"))


def serializer():
    return URLSafeTimedSerializer(current_app.secret_key, salt="gotalent-test-contribution-v2")


def preview_token(p, mode):
    return serializer().dumps([p.id, str(uuid4()), mode])


def lock_payment(ref, provider=None):
    c = Contribution.query.filter_by(public_reference=ref, is_mock=True).populate_existing().with_for_update().first_or_404()
    q = PaymentTransaction.query.filter_by(contribution_id=c.id, is_mock=True)
    if provider:
        q=q.filter_by(provider=provider)
    tx=q.populate_existing().with_for_update().one_or_none()
    if not tx or tx.provider not in (PROVIDER,SANDBOX_PROVIDER):
        abort(409)
    p=db.get_or_404(Project,c.project_id)
    if not p.is_test:
        abort(409)
    return c,tx,p


def settle(c, tx, p, confirmation, provider):
    """Only trusted, authenticated provider confirmations enter this transaction."""
    if not (c.is_mock and tx.is_mock and p.is_test and c.project_id == p.id and tx.contribution_id == c.id
            and tx.provider == provider and confirmation.environment == "SANDBOX"
            and confirmation.currency == "SZL" and confirmation.external_id == c.public_reference
            and confirmation.amount == c.amount == tx.amount
            and confirmation.status in ("verified", "failed")):
        abort(409)
    # A signed callback may arrive before the initiation response is stored.
    # Only the sandbox path can bind an unconfirmed gateway ID.
    if provider == SANDBOX_PROVIDER and tx.provider_reference == "init_" + c.public_reference:
        if c.status != "pending" or tx.status != "pending":
            abort(409)
        tx.provider_reference=confirmation.gateway_id
    if confirmation.gateway_id != tx.provider_reference:
        abort(409)
    if c.status == tx.status == confirmation.status:
        return False
    if c.status != "pending" or tx.status != "pending":
        abort(409)
    c.status = tx.status = confirmation.status
    if confirmation.status == "verified":
        db.session.add(FinancialLedgerEntry(project_id=p.id, contribution_id=c.id, entry_type="contribution",
            amount=c.amount, event_reference="mock-contribution:" + c.public_reference, is_mock=True))
    audit(provider + "_test_" + confirmation.status, "contribution", c.id)
    return True


def settle_mock(c,tx,p,confirmation):
    return settle(c,tx,p,confirmation,PROVIDER)


@bp.route("/projects/<slug>/support", methods=["GET", "POST"])
@limiter.limit("12/minute", methods=["POST"])
def support(slug):
    p = Project.query.filter_by(slug=slug, published=True).first_or_404()
    mode=enabled()
    if not can_contribute(p):
        abort(403)
    if request.method == "GET":
        return render_template("contribute.html", p=p, nonce=preview_token(p,mode), mode=mode)
    try:
        project_id, ref, token_mode = serializer().loads(request.form.get("nonce", ""), max_age=1800)
        if project_id != p.id or token_mode != mode or request.form.get("test_data") != "on":
            raise ValueError()
        amount = money(request.form.get("amount"))
        phone = request.form.get("phone","").strip().replace(" ","")
        if mode=="sandbox":
            if len(phone)==8 and phone.isdigit():
                phone="268"+phone
            initiation_payload(amount=amount,phone_number=phone,external_id=ref)
        elif request.form.get("mock_outcome","success") not in ("success","failed"):
            raise ValueError()
    except (BadSignature, ValueError, TypeError):
        flash("Enter a valid test amount and confirm the test. For sandbox, use a provider-approved MTN test number.")
        return redirect(url_for("contributions.support", slug=slug))
    provider = SANDBOX_PROVIDER if mode=="sandbox" else PROVIDER
    existing = Contribution.query.filter_by(public_reference=ref).first()
    if existing:
        if existing.project_id != p.id or existing.amount != amount or not existing.is_mock:
            abort(409)
        return redirect(url_for("contributions.receipt", ref=ref))
    p = Project.query.filter_by(id=p.id).populate_existing().with_for_update().one()
    if not can_contribute(p):
        abort(403)
    try:
        c = Contribution(project_id=p.id, public_reference=ref, amount=amount, status="pending", is_mock=True)
        db.session.add(c)
        db.session.flush()
        tx=PaymentTransaction(contribution_id=c.id, provider=provider,
            provider_reference="init_"+ref if mode=="sandbox" else MockProvider().initiate(reference=ref)["transactionId"],
            amount=amount, status="pending", is_mock=True)
        db.session.add(tx)
        audit(provider+"_test_initiated", "contribution", c.id)
        if mode=="mock":
            confirmation=MockProvider().confirmation(reference=ref,gateway_id=tx.provider_reference,amount=amount,
                success=request.form.get("mock_outcome","success")=="success")
            settle_mock(c,tx,p,confirmation)
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        existing = Contribution.query.filter_by(public_reference=ref, project_id=p.id, amount=amount, is_mock=True).first()
        if not existing:
            abort(409)
        return redirect(url_for("contributions.receipt",ref=ref))
    if mode=="sandbox":
        # Persist intent BEFORE calling the gateway. Never re-send on ambiguity.
        try:
            result=SandboxProvider(current_app.config).initiate(amount=amount,phone_number=phone,external_id=ref)
            gateway=reference(result.get("transactionId"))
            if gateway.startswith(("init_","mock_")) or result.get("environment","SANDBOX")!="SANDBOX":
                raise ValueError("Invalid gateway response")
        except (GatewayUnavailable, ValueError):
            flash("Payment initiation could not be confirmed. Keep this reference; do not retry an uncertain payment.")
        else:
            c,tx,p=lock_payment(ref,SANDBOX_PROVIDER)
            if tx.provider_reference=="init_"+ref and c.status=="pending":
                tx.provider_reference=gateway
            elif tx.provider_reference!=gateway:
                abort(409)
            try:
                db.session.commit()
            except IntegrityError:
                db.session.rollback()
                abort(409)
    return redirect(url_for("contributions.receipt", ref=ref))


def public_payment(ref):
    c=Contribution.query.filter_by(public_reference=ref,is_mock=True).first_or_404()
    p=db.get_or_404(Project,c.project_id)
    if not p.is_test or not p.published or p.status not in ("approved","fundraising","funding_closed","completed"):
        abort(404)
    tx=PaymentTransaction.query.filter_by(contribution_id=c.id,is_mock=True).one_or_none()
    if not tx or tx.provider not in (PROVIDER,SANDBOX_PROVIDER):
        abort(404)
    return c,tx,p


@bp.get("/contributions/<ref>")
@limiter.limit("60/minute")
def receipt(ref):
    c,tx,p=public_payment(ref)
    return render_template("contribution_receipt.html",c=c,p=p,sandbox=tx.provider==SANDBOX_PROVIDER,
                           enabled=enabled(), uncertain=tx.provider_reference.startswith("init_"))


@bp.post("/contributions/<ref>/check")
@limiter.limit("12/minute")
def check(ref):
    c,tx,p=public_payment(ref)
    if c.status=="pending" and tx.provider==SANDBOX_PROVIDER and enabled()=="sandbox":
        gateway=tx.provider_reference
        if not gateway.startswith("init_"):
            db.session.rollback()
            try:
                confirmation=status_confirmation(SandboxProvider(current_app.config).status(gateway),ref,gateway)
            except (GatewayUnavailable,ValueError):
                pass
            else:
                c,tx,p=lock_payment(ref,SANDBOX_PROVIDER)
                settle(c,tx,p,confirmation,SANDBOX_PROVIDER)
                db.session.commit()
    c=Contribution.query.filter_by(public_reference=ref,is_mock=True).populate_existing().first_or_404()
    if request.headers.get("Accept")=="application/json":
        return jsonify(status=c.status)
    return redirect(url_for("contributions.receipt",ref=ref))


@bp.post("/contributions/<ref>/simulate")
@limiter.limit("12/minute")
def simulate(ref):
    """Only legacy/local pending tests may be completed by the contributor."""
    if enabled()!="mock":
        abort(403)
    public_payment(ref)
    outcome=request.form.get("outcome")
    if outcome not in ("success","failed"):
        abort(400)
    c,tx,p=lock_payment(ref,PROVIDER)
    confirmation=MockProvider().confirmation(reference=ref,gateway_id=tx.provider_reference,amount=c.amount,success=outcome=="success")
    settle_mock(c,tx,p,confirmation)
    db.session.commit()
    return redirect(url_for("contributions.receipt",ref=ref))


@bp.post("/payments/mojapos/webhook")
@csrf.exempt
@limiter.limit("120/minute")
def webhook():
    # Signature is mandatory; the webhook is the only CSRF exemption.
    from .live_test import configured, settle_live
    live=bool(configured())
    sandbox=enabled()=="sandbox"
    if not live and not sandbox:
        abort(503)
    request.max_content_length=32768
    raw=request.get_data(cache=True)
    if not verify_signature(raw,request.headers.get("X-Platform-Signature"),current_app.config["MOJAPOS_WEBHOOK_SECRET"]):
        abort(403)
    try:
        confirmation=parse_callback(request.get_json(silent=True))
        if confirmation.environment!=("LIVE" if live else "SANDBOX") or confirmation.gateway_id.startswith(("init_","mock_")):
            raise ValueError()
    except (ValueError,TypeError):
        abort(400)
    if live:
        settle_live(confirmation)
    else:
        c,tx,p=lock_payment(confirmation.external_id,SANDBOX_PROVIDER)
        settle(c,tx,p,confirmation,SANDBOX_PROVIDER)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        abort(409)
    return jsonify(ok=True)


@bp.get("/admin/contributions")
@role_required("finance", "admin", "super_admin")
def queue():
    page = max(1, min(request.args.get("page", 1, type=int), 10000))
    rows = db.session.execute(db.select(Contribution, Project, PaymentTransaction)
        .join(Project, Project.id == Contribution.project_id)
        .join(PaymentTransaction, PaymentTransaction.contribution_id == Contribution.id)
        .where(Contribution.is_mock.is_(True), Project.is_test.is_(True), PaymentTransaction.is_mock.is_(True),
               PaymentTransaction.provider.in_((PROVIDER,SANDBOX_PROVIDER))).order_by(Contribution.id.desc()).offset((page-1)*30).limit(31)).all()
    return render_template("contribution_queue.html", rows=rows[:30], page=page, has_next=len(rows)>30, enabled=enabled())
