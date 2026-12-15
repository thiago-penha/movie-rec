"""Add movie_reviews and review_chunks (Phase 10: RAG explanations).

Chunks are looked up per movie (btree on movie_id), not across the whole table, so they
have no HNSW index; the vectors are compared in the query for a movie's few chunks.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-02 17:07:17.342977
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector

revision: str = "0004"
down_revision: str | Sequence[str] | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "movie_reviews",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("movie_id", sa.Integer(), nullable=False),
        sa.Column("source", sa.Text(), server_default="tmdb", nullable=False),
        sa.Column("source_id", sa.Text(), nullable=False),
        sa.Column("author", sa.Text(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("rating", sa.REAL(), nullable=True),
        sa.Column("written_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["movie_id"],
            ["movies.id"],
            name=op.f("fk_movie_reviews_movie_id_movies"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_movie_reviews")),
        sa.UniqueConstraint("source", "source_id", name=op.f("uq_movie_reviews_source_source_id")),
    )
    op.create_table(
        "review_chunks",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("review_id", sa.Integer(), nullable=False),
        sa.Column("movie_id", sa.Integer(), nullable=False),
        sa.Column("chunk_index", sa.Integer(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("token_count", sa.Integer(), nullable=False),
        sa.Column("embedding", Vector(384), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["movie_id"],
            ["movies.id"],
            name=op.f("fk_review_chunks_movie_id_movies"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["review_id"],
            ["movie_reviews.id"],
            name=op.f("fk_review_chunks_review_id_movie_reviews"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_review_chunks")),
        sa.UniqueConstraint(
            "review_id", "chunk_index", name=op.f("uq_review_chunks_review_id_chunk_index")
        ),
    )
    op.create_index(op.f("ix_review_chunks_movie_id"), "review_chunks", ["movie_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_review_chunks_movie_id"), table_name="review_chunks")
    op.drop_table("review_chunks")
    op.drop_table("movie_reviews")
