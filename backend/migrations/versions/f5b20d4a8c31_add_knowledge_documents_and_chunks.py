"""add knowledge documents and chunks

Revision ID: f5b20d4a8c31
Revises: e4a91c2b7f10
Create Date: 2026-11-28 16:37:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "f5b20d4a8c31"
down_revision: Union[str, Sequence[str], None] = "e4a91c2b7f10"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "knowledge_documents",
        sa.Column("document_id", sa.Uuid(), nullable=False),
        sa.Column("hospital_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("locale", sa.String(length=16), nullable=False),
        sa.Column("source_label", sa.String(length=120), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("raw_text", sa.Text(), nullable=False),
        sa.Column("content_checksum", sa.String(length=64), nullable=False),
        sa.Column("effective_from", sa.DateTime(timezone=True), nullable=True),
        sa.Column("effective_to", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("approved_by_user_id", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "locale IN ('gu-IN', 'hi-IN', 'en-IN')",
            name="ck_knowledge_docs_locale",
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'approved', 'revoked', 'superseded')",
            name="ck_knowledge_docs_status",
        ),
        sa.CheckConstraint("version >= 1", name="ck_knowledge_docs_version"),
        sa.ForeignKeyConstraint(
            ["hospital_id"],
            ["hospitals.hospital_id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["staff_users.user_id"],
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["approved_by_user_id"],
            ["staff_users.user_id"],
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("document_id"),
        sa.UniqueConstraint("hospital_id", "document_id", name="uq_knowledge_docs_hospital_doc"),
    )
    op.create_index(
        "ix_knowledge_docs_active_lookup",
        "knowledge_documents",
        ["hospital_id", "locale", "status", "effective_from", "effective_to"],
        unique=False,
    )

    op.create_table(
        "knowledge_chunks",
        sa.Column("chunk_id", sa.Uuid(), nullable=False),
        sa.Column("hospital_id", sa.Uuid(), nullable=False),
        sa.Column("document_id", sa.Uuid(), nullable=False),
        sa.Column("chunk_index", sa.Integer(), nullable=False),
        sa.Column("section_anchor", sa.String(length=200), nullable=True),
        sa.Column("text", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(
            ["hospital_id", "document_id"],
            ["knowledge_documents.hospital_id", "knowledge_documents.document_id"],
            ondelete="CASCADE",
            name="fk_knowledge_chunks_hospital_doc",
        ),
        sa.PrimaryKeyConstraint("chunk_id"),
        sa.UniqueConstraint("document_id", "chunk_index", name="uq_knowledge_chunks_doc_index"),
    )
    op.create_index(
        "ix_knowledge_chunks_hospital_doc",
        "knowledge_chunks",
        ["hospital_id", "document_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_knowledge_chunks_hospital_doc", table_name="knowledge_chunks")
    op.drop_table("knowledge_chunks")
    op.drop_index("ix_knowledge_docs_active_lookup", table_name="knowledge_documents")
    op.drop_table("knowledge_documents")
