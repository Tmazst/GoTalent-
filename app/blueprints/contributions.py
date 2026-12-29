"""Public synthetic contributions and restricted test reconciliation."""
from uuid import uuid4
from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, url_for
from itsdangerous import URLSafeTimedSerializer, BadSignature
from sqlalchemy.exc import IntegrityError
from ..extensions import db, limiter
from ..models import Contribution, PaymentTransaction, Project, FinancialLedgerEntry
from ..payments import MockProvider, PROVIDER, money
from ..services import role_required, audit

bp = Blueprint("contributions", __name__)


def enabled():
    return current_app.config["CONTRIBUTION_TEST_ENABLED"] and current_app.config["MOJAPOS_MOCK_MODE"]


def can_contribute(p):
    return enabled() and p.is_test and p.published and p.status in ("approved", "fundraising")


def serializer():
    return URLSafeTimedSerializer(current_app.secret_key, salt="gotalent-test-contribution-v1")


def preview_token(p):
    return serializer().dumps([p.id, str(uuid4())])


@bp.route("/projects/<slug>/support", methods=["GET", "POST"])
@limiter.limit("12/minute", methods=["POST"])
def support(slug):
    p = Project.query.filter_by(slug=slug, published=True).first_or_404()
    if not can_contribute(p):
        abort(403)
    if request.method == "GET":
        return render_template("contribute.html", p=p, nonce=preview_token(p))
    try:
        project_id, ref = serializer().loads(request.form.get("nonce", ""), max_age=1800)
        if project_id != p.id or request.form.get("test_data") != "on":
            raise ValueError()
        amount = money(request.form.get("amount"))
    except (BadSignature, ValueError, TypeError):
        flash("Enter a test amount from E0.01 to E100,000 and confirm this is a simulation.")
        return redirect(url_for("contributions.support", slug=slug))
    existing = Contribution.query.filter_by(public_reference=ref).first()
    if existing:
        if existing.project_id != p.id or existing.amount != amount or not existing.is_mock:
            abort(409)
        return redirect(url_for("contributions.receipt", ref=ref))
    p = Project.query.filter_by(id=p.id).populate_existing().with_for_update().one()
    if not can_contribute(p):
        abort(403)
    response = MockProvider().initiate(reference=ref)
    try:
        c = Contribution(project_id=p.id, public_reference=ref, amount=amount, status="pending", is_mock=True)
        db.session.add(c)
        db.session.flush()
        db.session.add(PaymentTransaction(contribution_id=c.id, provider=PROVIDER,
            provider_reference=response["transactionId"], amount=amount, status="pending", is_mock=True))
        audit("mock_contribution_initiated", "contribution", c.id)
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        existing = Contribution.query.filter_by(public_reference=ref, project_id=p.id, amount=amount, is_mock=True).first()
        if not existing:
            abort(409)
    return redirect(url_for("contributions.receipt", ref=ref))


@bp.get("/contributions/<ref>")
@limiter.limit("60/minute")
def receipt(ref):
    c = Contribution.query.filter_by(public_reference=ref, is_mock=True).first_or_404()
    p = db.get_or_404(Project, c.project_id)
    if not p.is_test or not p.published or p.status not in ("approved", "fundraising", "funding_closed", "completed"):
        abort(404)
    return render_template("contribution_receipt.html", c=c, p=p)


@bp.get("/admin/contributions")
@role_required("finance", "admin", "super_admin")
def queue():
    page = max(1, min(request.args.get("page", 1, type=int), 10000))
    rows = db.session.execute(db.select(Contribution, Project, PaymentTransaction)
        .join(Project, Project.id == Contribution.project_id)
        .join(PaymentTransaction, PaymentTransaction.contribution_id == Contribution.id)
        .where(Contribution.is_mock.is_(True), Project.is_test.is_(True), PaymentTransaction.is_mock.is_(True),
               PaymentTransaction.provider == PROVIDER).order_by(Contribution.id.desc()).offset((page-1)*30).limit(31)).all()
    return render_template("contribution_queue.html", rows=rows[:30], page=page, has_next=len(rows)>30, enabled=enabled())


def settle_mock(c, tx, p, confirmation):
    """Called under row locks, before commit; never accepts a real transaction."""
    if not (c.is_mock and tx.is_mock and p.is_test and c.project_id == p.id and tx.contribution_id == c.id
            and tx.provider == PROVIDER and confirmation.environment == "SANDBOX"
            and confirmation.currency == "SZL" and confirmation.external_id == c.public_reference
            and confirmation.gateway_id == tx.provider_reference and confirmation.amount == c.amount == tx.amount
            and confirmation.status in ("verified", "failed")):
        abort(409)
    if c.status == tx.status == confirmation.status:
        return False
    if c.status != "pending" or tx.status != "pending":
        abort(409)
    c.status = tx.status = confirmation.status
    if confirmation.status == "verified":
        db.session.add(FinancialLedgerEntry(project_id=p.id, contribution_id=c.id, entry_type="contribution",
            amount=c.amount, event_reference="mock-contribution:" + c.public_reference, is_mock=True))
    audit("mock_contribution_" + confirmation.status, "contribution", c.id)
    return True


@bp.post("/admin/contributions/<int:cid>/simulate")
@role_required("finance", "admin", "super_admin")
def simulate(cid):
    if not enabled():
        abort(403)
    outcome = request.form.get("outcome")
    if outcome not in ("success", "failed"):
        abort(400)
    c = Contribution.query.filter_by(id=cid, is_mock=True).with_for_update().first_or_404()
    tx = PaymentTransaction.query.filter_by(contribution_id=c.id, is_mock=True, provider=PROVIDER).with_for_update().one_or_none()
    if not tx:
        abort(409)
    p = db.get_or_404(Project, c.project_id)
    confirmation = MockProvider().confirmation(reference=c.public_reference, gateway_id=tx.provider_reference,
                                               amount=c.amount, success=outcome=="success")
    changed = settle_mock(c, tx, p, confirmation)
    db.session.commit()
    flash("Test payment " + (confirmation.status if changed else "already " + confirmation.status) + ". No real money moved.")
    return redirect(url_for("contributions.queue"))
