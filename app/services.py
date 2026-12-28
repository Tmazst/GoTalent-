from decimal import Decimal
from functools import wraps
from flask import abort
from flask_login import current_user, login_required
from sqlalchemy import func
from .extensions import db
from .models import AuditLog, Contribution, PlatformSetting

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
    if project_id is not None:
        query = query.filter_by(project_id=project_id)
    return Decimal(query.scalar())

def setting(key, default=None):
    row = db.session.execute(db.select(PlatformSetting).filter_by(key=key)).scalar_one_or_none()
    return row.value if row else default
