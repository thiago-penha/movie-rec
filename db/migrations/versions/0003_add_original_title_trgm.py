"""Add a trigram index on movies.original_title.

Letterboxd matching filters with `title % :name OR original_title % :name`. Postgres can
only answer an OR from indexes when every side has one; with title alone it read the whole
table for every row of an export.

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-28 21:00:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0003"
down_revision: str | Sequence[str] | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index(
        "ix_movies_original_title_trgm",
        "movies",
        ["original_title"],
        postgresql_using="gin",
        postgresql_ops={"original_title": "gin_trgm_ops"},
    )


def downgrade() -> None:
    op.drop_index("ix_movies_original_title_trgm", table_name="movies")
