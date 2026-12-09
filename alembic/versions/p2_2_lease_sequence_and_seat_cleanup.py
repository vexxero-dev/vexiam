"""Add lease_sequence on device_licenses, reconcile audit columns, and release orphaned revoked seats.

Revision ID: p2_2_lease_sequence_and_seat_cleanup
Revises: p2_1_installations_epochs
Create Date: 2026-12-10 00:42:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "p2_2_lease_sequence_and_seat_cleanup"
down_revision: Union[str, Sequence[str], None] = "p2_1_installations_epochs"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    license_cols = {col["name"] for col in inspector.get_columns("device_licenses")}
    if "lease_sequence" not in license_cols:
        op.add_column(
            "device_licenses",
            sa.Column("lease_sequence", sa.Integer(), nullable=False, server_default="1"),
        )

    audit_cols = {col["name"] for col in inspector.get_columns("terminal_security_audits")}
    if "installation_id" not in audit_cols:
        op.add_column("terminal_security_audits", sa.Column("installation_id", sa.UUID(), nullable=True))
        op.create_index(
            "ix_terminal_security_audits_installation_id",
            "terminal_security_audits",
            ["installation_id"],
            unique=False,
        )
    if "operation_id" not in audit_cols:
        op.add_column(
            "terminal_security_audits",
            sa.Column("operation_id", sa.String(length=64), nullable=True),
        )
        op.create_index(
            "ix_terminal_security_audits_operation_id",
            "terminal_security_audits",
            ["operation_id"],
            unique=False,
        )

    # Safe cleanup: release orphaned ACTIVE licenses/allocations belonging to REVOKED devices
    op.execute(
        sa.text(
            """
            UPDATE device_license_allocations
            SET allocation_status = 'RELEASED',
                released_at = CURRENT_TIMESTAMP,
                release_reason = 'DEVICE_REVOKED'
            WHERE allocation_status = 'ACTIVE'
              AND device_license_id IN (
                  SELECT dl.id
                  FROM device_licenses dl
                  JOIN devices d ON dl.device_id = d.id
                  WHERE d.status = 'REVOKED'
              )
            """
        )
    )
    op.execute(
        sa.text(
            """
            UPDATE device_licenses
            SET status = 'REVOKED',
                revoked_at = COALESCE(revoked_at, CURRENT_TIMESTAMP)
            WHERE status = 'ACTIVE'
              AND device_id IN (
                  SELECT id FROM devices WHERE status = 'REVOKED'
              )
            """
        )
    )


def downgrade() -> None:
    op.drop_index("ix_terminal_security_audits_operation_id", table_name="terminal_security_audits")
    op.drop_column("terminal_security_audits", "operation_id")
    op.drop_column("device_licenses", "lease_sequence")
