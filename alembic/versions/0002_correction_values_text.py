"""Store correction values as TEXT: line items exceed 500 characters.

Revision ID: 0002_correction_text
Revises: 0001_initial_schema
"""

import sqlalchemy as sa

from alembic import op


revision = "0002_correction_text"
down_revision = "0001_initial_schema"
branch_labels = None
depends_on = None


def _alter(old: sa.types.TypeEngine, new: sa.types.TypeEngine) -> None:
    for column in ("original_value", "corrected_value"):
        op.alter_column(
            "extraction_corrections", column, existing_type=old, type_=new, existing_nullable=False
        )


def upgrade() -> None:
    _alter(sa.String(500), sa.Text())


def downgrade() -> None:
    _alter(sa.Text(), sa.String(500))
