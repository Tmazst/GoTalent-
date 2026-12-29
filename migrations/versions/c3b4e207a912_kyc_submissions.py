"""Add private versioned KYC submissions.

Revision ID: c3b4e207a912
Revises: adacc5a8769d
"""
from alembic import op
import sqlalchemy as sa

revision = "c3b4e207a912"
down_revision = "adacc5a8769d"
branch_labels = None
depends_on = None

def upgrade():
    op.create_table(
        "kyc_submission",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("applicant_id", sa.Integer(), nullable=False),
        sa.Column("legal_name", sa.String(150), nullable=False),
        sa.Column("date_of_birth", sa.Date(), nullable=False),
        sa.Column("citizenship", sa.String(40), nullable=False),
        sa.Column("region", sa.String(40), nullable=False),
        sa.Column("id_key", sa.String(64), nullable=False),
        sa.Column("photo_key", sa.String(64), nullable=False),
        sa.Column("guardian_name", sa.String(150), nullable=True),
        sa.Column("guardian_relationship", sa.String(60), nullable=True),
        sa.Column("guardian_key", sa.String(64), nullable=True),
        sa.Column("is_test", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("reviewer_id", sa.Integer(), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("feedback", sa.String(1000), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_kyc_submission")),
        sa.ForeignKeyConstraint(["applicant_id"], ["applicant_profile.id"], name=op.f("fk_kyc_submission_applicant_id_applicant_profile")),
        sa.ForeignKeyConstraint(["reviewer_id"], ["user.id"], name=op.f("fk_kyc_submission_reviewer_id_user")),
        sa.CheckConstraint("status IN ('pending','verified','changes_requested','rejected')", name=op.f("ck_kyc_submission_valid_status")),
    )
    op.create_index(op.f("ix_kyc_submission_applicant_id"), "kyc_submission", ["applicant_id"])
    op.create_index(op.f("ix_kyc_submission_status"), "kyc_submission", ["status"])

def downgrade():
    op.drop_table("kyc_submission")
