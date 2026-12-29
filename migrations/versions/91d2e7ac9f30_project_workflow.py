"""Add guided project application fields and KYC snapshot link."""
from alembic import op
import sqlalchemy as sa
revision = "91d2e7ac9f30"
down_revision = "c3b4e207a912"
branch_labels = None
depends_on = None

def upgrade():
    with op.batch_alter_table("project") as batch:
        batch.add_column(sa.Column("is_test", sa.Boolean(), nullable=False, server_default=sa.true()))
        batch.add_column(sa.Column("kyc_submission_id", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("public_name", sa.String(100)))
        batch.add_column(sa.Column("region", sa.String(40)))
        for name in ("introduction","current_progress","challenges","expected_outcome"):
            batch.add_column(sa.Column(name, sa.Text()))
        batch.add_column(sa.Column("evidence_url", sa.String(500)))
        batch.add_column(sa.Column("cover_consent", sa.Boolean(), nullable=False, server_default=sa.false()))
        batch.create_foreign_key("fk_project_kyc_submission_id_kyc_submission","kyc_submission",["kyc_submission_id"],["id"])

def downgrade():
    with op.batch_alter_table("project") as batch:
        batch.drop_constraint("fk_project_kyc_submission_id_kyc_submission",type_="foreignkey")
        for name in ("cover_consent","evidence_url","expected_outcome","challenges","current_progress","introduction","region","public_name","kyc_submission_id","is_test"):
            batch.drop_column(name)
