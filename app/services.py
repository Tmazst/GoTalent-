from decimal import Decimal
from functools import wraps
from flask import abort
from flask_login import current_user, login_required
from sqlalchemy import func
from .extensions import db
from .models import AuditLog, Contribution, PlatformSetting, FinancialLedgerEntry, PaymentTransaction

def role_required(*roles):
    def decorator(fn):
        @wraps(fn)
        @login_required
        def protected(*args, **kwargs):
            if not current_user.has_role(*roles):
                abort(403)
            return fn(*args, **kwargs)
        return protected
    return decorator

def audit(action, entity, entity_id=None, actor_id=None):
    db.session.add(AuditLog(actor_id=actor_id if actor_id is not None else (current_user.id if current_user and current_user.is_authenticated else None), action=action, entity=entity, entity_id=str(entity_id) if entity_id is not None else None))

def verified_total(project_id=None):
    query = db.session.query(func.coalesce(func.sum(Contribution.amount), 0)).filter_by(status="verified", is_mock=False)
    # A real-money acceptance test is not a donation to a fictional beneficiary.
    query = query.filter(~db.exists().where(PaymentTransaction.contribution_id==Contribution.id,
                                           PaymentTransaction.provider=="mojapos_live_test"))
    if project_id is not None:
        query = query.filter_by(project_id=project_id)
    return Decimal(query.scalar())

def setting(key, default=None):
    row = db.session.execute(db.select(PlatformSetting).filter_by(key=key)).scalar_one_or_none()
    return row.value if row else default


def test_totals(project_ids):
    if not project_ids:
        return {}
    rows = db.session.query(FinancialLedgerEntry.project_id, func.sum(FinancialLedgerEntry.amount)).filter(
        FinancialLedgerEntry.project_id.in_(project_ids), FinancialLedgerEntry.is_mock.is_(True),
        FinancialLedgerEntry.entry_type=="contribution").group_by(FinancialLedgerEntry.project_id).all()
    return dict(rows)
