from datetime import datetime, timezone
from uuid import uuid4
from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash
from sqlalchemy import event
from .extensions import db

def now():
    return datetime.now(timezone.utc)

def identifier():
    return str(uuid4())

class Record:
    id = db.Column(db.Integer, primary_key=True)
    created_at = db.Column(db.DateTime(timezone=True), default=now, nullable=False)

class Role(Record, db.Model):
    name = db.Column(db.String(40), unique=True, nullable=False)

class UserRole(db.Model):
    user_id = db.Column(db.ForeignKey("user.id"), primary_key=True)
    role_id = db.Column(db.ForeignKey("role.id"), primary_key=True)

class User(Record, UserMixin, db.Model):
    public_id = db.Column(db.String(36), default=identifier, unique=True, nullable=False)
    email = db.Column(db.String(254), unique=True, nullable=False)
    phone = db.Column(db.String(20), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    active = db.Column(db.Boolean, default=True, nullable=False)
    roles = db.relationship(Role, secondary=UserRole.__table__)
    @property
    def is_active(self):
        return self.active
    def has_role(self, *roles):
        return self.active and any(r.name in roles for r in self.roles)
    def set_password(self, password):
        self.password_hash = generate_password_hash(password)
    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

class ApplicantProfile(Record, db.Model):
    user_id = db.Column(db.ForeignKey("user.id"), unique=True, nullable=False)
    display_name = db.Column(db.String(100), nullable=False)
    date_of_birth = db.Column(db.Date)
    citizenship = db.Column(db.String(40))
    region = db.Column(db.String(40))
    kyc_status = db.Column(db.String(24), default="not_submitted", nullable=False)
    photo_key = db.Column(db.String(255))

class KYCSubmission(Record, db.Model):
    """Versioned, private evidence snapshot; only review fields are updated."""
    applicant_id = db.Column(db.ForeignKey("applicant_profile.id"), nullable=False, index=True)
    legal_name = db.Column(db.String(150), nullable=False)
    date_of_birth = db.Column(db.Date, nullable=False)
    citizenship = db.Column(db.String(40), nullable=False)
    region = db.Column(db.String(40), nullable=False)
    id_key = db.Column(db.String(64), nullable=False)
    photo_key = db.Column(db.String(64), nullable=False)
    guardian_name = db.Column(db.String(150))
    guardian_relationship = db.Column(db.String(60))
    guardian_key = db.Column(db.String(64))
    is_test = db.Column(db.Boolean, nullable=False, default=True, server_default=db.true())
    status = db.Column(db.String(24), default="pending", nullable=False, index=True)
    reviewer_id = db.Column(db.ForeignKey("user.id"))
    reviewed_at = db.Column(db.DateTime(timezone=True))
    feedback = db.Column(db.String(1000))
    __table_args__ = (
        db.CheckConstraint("status IN ('pending','verified','changes_requested','rejected')", name="valid_status"),
    )
    applicant = db.relationship(ApplicantProfile)

class KYCDocument(Record, db.Model):
    applicant_id = db.Column(db.ForeignKey("applicant_profile.id"), nullable=False, index=True)
    storage_key = db.Column(db.String(255), nullable=False)
    document_type = db.Column(db.String(40), nullable=False)
    status = db.Column(db.String(24), default="pending", nullable=False)

class GuardianConsent(Record, db.Model):
    applicant_id = db.Column(db.ForeignKey("applicant_profile.id"), nullable=False, index=True)
    storage_key = db.Column(db.String(255), nullable=False)
    status = db.Column(db.String(24), default="pending", nullable=False)

class Category(Record, db.Model):
    name = db.Column(db.String(100), unique=True, nullable=False)
    active = db.Column(db.Boolean, default=True, nullable=False)
    sort_order = db.Column(db.Integer, default=0, nullable=False)

class Project(Record, db.Model):
    applicant_id = db.Column(db.ForeignKey("applicant_profile.id"), nullable=False, index=True)
    category_id = db.Column(db.ForeignKey("category.id"), nullable=False)
    title = db.Column(db.String(140), nullable=False)
    slug = db.Column(db.String(160), unique=True, nullable=False)
    description = db.Column(db.Text, nullable=False)
    funding_target = db.Column(db.Numeric(14,2), nullable=False)
    status = db.Column(db.String(32), default="draft", nullable=False, index=True)
    published = db.Column(db.Boolean, default=False, nullable=False)
    __table_args__ = (db.CheckConstraint("funding_target > 0", name="positive_target"),)
    category = db.relationship(Category)
    applicant = db.relationship(ApplicantProfile)
    is_test = db.Column(db.Boolean, nullable=False, default=True, server_default=db.true())
    kyc_submission_id = db.Column(db.ForeignKey("kyc_submission.id"))
    public_name = db.Column(db.String(100))
    region = db.Column(db.String(40))
    introduction = db.Column(db.Text)
    current_progress = db.Column(db.Text)
    challenges = db.Column(db.Text)
    expected_outcome = db.Column(db.Text)
    evidence_url = db.Column(db.String(500))
    cover_consent = db.Column(db.Boolean, nullable=False, default=False, server_default=db.false())
    media = db.relationship("ProjectMedia", order_by="ProjectMedia.id")
    budgets = db.relationship("ProjectBudget", order_by="ProjectBudget.id")
    reviews = db.relationship("ProjectReview", order_by="ProjectReview.id")


class ProjectMedia(Record, db.Model):
    project_id = db.Column(db.ForeignKey("project.id"), nullable=False, index=True)
    storage_key = db.Column(db.String(255), nullable=False)
    media_type = db.Column(db.String(30), nullable=False)
    publish_allowed = db.Column(db.Boolean, default=False, nullable=False)

class ProjectBudget(Record, db.Model):
    project_id = db.Column(db.ForeignKey("project.id"), nullable=False, index=True)
    description = db.Column(db.String(255), nullable=False)
    amount = db.Column(db.Numeric(14,2), nullable=False)

class ProjectReview(Record, db.Model):
    project_id = db.Column(db.ForeignKey("project.id"), nullable=False, index=True)
    reviewer_id = db.Column(db.ForeignKey("user.id"), nullable=False)
    decision = db.Column(db.String(32), nullable=False)
    notes = db.Column(db.Text)

class Contribution(Record, db.Model):
    project_id = db.Column(db.ForeignKey("project.id"), nullable=False, index=True)
    public_reference = db.Column(db.String(36), default=identifier, unique=True, nullable=False)
    amount = db.Column(db.Numeric(14,2), nullable=False)
    status = db.Column(db.String(24), default="pending", nullable=False)
    is_mock = db.Column(db.Boolean, default=True, nullable=False)
    __table_args__ = (db.CheckConstraint("amount > 0", name="positive_amount"),)

class PaymentTransaction(Record, db.Model):
    contribution_id = db.Column(db.ForeignKey("contribution.id"), nullable=False, index=True)
    provider = db.Column(db.String(30), nullable=False)
    provider_reference = db.Column(db.String(150), nullable=False)
    amount = db.Column(db.Numeric(14,2), nullable=False)
    status = db.Column(db.String(24), default="pending", nullable=False)
    is_mock = db.Column(db.Boolean, default=True, nullable=False)
    __table_args__ = (db.UniqueConstraint("provider", "provider_reference", "is_mock"),)

class Disbursement(Record, db.Model):
    project_id = db.Column(db.ForeignKey("project.id"), nullable=False, index=True)
    amount = db.Column(db.Numeric(14,2), nullable=False)
    method = db.Column(db.String(30), nullable=False)
    status = db.Column(db.String(24), default="pending", nullable=False)
    public_reference = db.Column(db.String(36), default=identifier, unique=True, nullable=False)
    is_mock = db.Column(db.Boolean, default=True, nullable=False)
    __table_args__ = (db.CheckConstraint("amount > 0", name="positive_amount"),)

class FinancialLedgerEntry(Record, db.Model):
    project_id = db.Column(db.ForeignKey("project.id"), nullable=False, index=True)
    contribution_id = db.Column(db.ForeignKey("contribution.id"))
    disbursement_id = db.Column(db.ForeignKey("disbursement.id"))
    entry_type = db.Column(db.String(32), nullable=False)
    amount = db.Column(db.Numeric(14,2), nullable=False)
    event_reference = db.Column(db.String(150), unique=True, nullable=False)
    is_mock = db.Column(db.Boolean, default=True, nullable=False)

class DisbursementEvidence(Record, db.Model):
    disbursement_id = db.Column(db.ForeignKey("disbursement.id"), nullable=False, index=True)
    storage_key = db.Column(db.String(255), nullable=False)
    publish_allowed = db.Column(db.Boolean, default=False, nullable=False)

class ProjectUpdate(Record, db.Model):
    project_id = db.Column(db.ForeignKey("project.id"), nullable=False, index=True)
    body = db.Column(db.Text, nullable=False)
    published = db.Column(db.Boolean, default=False, nullable=False)

class Notification(Record, db.Model):
    user_id = db.Column(db.ForeignKey("user.id"), nullable=False, index=True)
    message = db.Column(db.String(255), nullable=False)
    read = db.Column(db.Boolean, default=False, nullable=False)

class AuditLog(Record, db.Model):
    actor_id = db.Column(db.ForeignKey("user.id"))
    action = db.Column(db.String(80), nullable=False)
    entity = db.Column(db.String(80), nullable=False)
    entity_id = db.Column(db.String(80))
    details = db.Column(db.JSON)

class PlatformSetting(Record, db.Model):
    key = db.Column(db.String(80), unique=True, nullable=False)
    value = db.Column(db.JSON, nullable=True)

def immutable(*args):
    raise ValueError("Historical records are append-only")

for model in (AuditLog, FinancialLedgerEntry):
    event.listen(model, "before_update", immutable)
    event.listen(model, "before_delete", immutable)
