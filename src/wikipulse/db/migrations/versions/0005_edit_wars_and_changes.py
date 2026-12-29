"""Phase 8: edit_wars and change_summaries.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-29
"""

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        -- One row per edit-war episode on a page: a run of reverts with no gap over 24 h.
        CREATE TABLE edit_wars (
            war_id               bigserial PRIMARY KEY,
            wiki                 text        NOT NULL,
            page_id              bigint      NOT NULL,
            page_title           text        NOT NULL,
            status               text        NOT NULL CHECK (status IN ('active', 'ended')),
            started_at           timestamptz NOT NULL,  -- first revert of the episode
            last_revert_at       timestamptz NOT NULL,
            ended_at             timestamptz,           -- 24 h after the last revert
            revert_count         integer     NOT NULL,
            editors_involved     integer     NOT NULL,  -- reverters + reverted editors
            reverting_editors    integer     NOT NULL,
            mutual_pairs         integer     NOT NULL,  -- pairs who reverted EACH OTHER
            max_reverts_one_editor_24h integer NOT NULL,
            reverted_bytes       bigint      NOT NULL,
            score                double precision NOT NULL,
            updated_at           timestamptz NOT NULL DEFAULT now(),
            UNIQUE (wiki, page_id, started_at)
        );
        CREATE INDEX edit_wars_active_idx ON edit_wars (score DESC) WHERE status = 'active';
        CREATE INDEX edit_wars_last_idx ON edit_wars (last_revert_at DESC);

        -- Cached "What Changed" summaries for a revision range of a page.
        CREATE TABLE change_summaries (
            id             bigserial PRIMARY KEY,
            wiki           text        NOT NULL,
            page_id        bigint      NOT NULL,
            page_title     text        NOT NULL,
            from_revision  bigint,                 -- null: the range starts at page creation
            to_revision    bigint      NOT NULL,
            edits          integer     NOT NULL,
            editors        integer     NOT NULL,
            summary        text        NOT NULL,
            details        jsonb       NOT NULL,
            created_at     timestamptz NOT NULL DEFAULT now(),
            UNIQUE NULLS NOT DISTINCT (wiki, from_revision, to_revision)
        );
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS change_summaries, edit_wars")
