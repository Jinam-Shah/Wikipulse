"""Phase 9: AI trend explanations, story clusters, page summary cache, LLM call log.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-29
"""

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        -- Cache of the Wikimedia REST page summary (description + lead extract).
        CREATE TABLE page_summaries (
            wiki         text        NOT NULL,
            page_title   text        NOT NULL,
            description  text,
            extract      text,
            url          text,
            fetched_at   timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (wiki, page_title)
        );

        -- AI-written explanation of why a trend is happening. A trend can get a newer
        -- row when it grows significantly; the latest row is the current explanation.
        CREATE TABLE trend_explanations (
            explanation_id    bigserial PRIMARY KEY,
            trend_id          bigint      NOT NULL REFERENCES trends (trend_id) ON DELETE CASCADE,
            text              text        NOT NULL,
            verdict           text        NOT NULL CHECK (verdict IN ('explained', 'unclear')),
            sources           jsonb       NOT NULL,   -- [{id, kind, title, url, excerpt}]
            model             text        NOT NULL,
            prompt_version    text        NOT NULL,
            trend_total_edits integer     NOT NULL,   -- trend size when explained (refresh rule)
            trend_peak_zscore double precision NOT NULL,
            created_at        timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX trend_explanations_trend_idx
            ON trend_explanations (trend_id, created_at DESC);

        -- Story clusters: trending pages about the same story, grouped by embeddings.
        CREATE TABLE clusters (
            cluster_id    bigserial PRIMARY KEY,
            title         text        NOT NULL,
            title_source  text        NOT NULL,   -- the model name, or 'fallback'
            status        text        NOT NULL DEFAULT 'active'
                CHECK (status IN ('active', 'retired')),
            member_count  integer     NOT NULL,
            cohesion      double precision NOT NULL,   -- mean pairwise cosine similarity
            -- trends the LLM said belong to a different story (kept out on later runs)
            excluded_trend_ids bigint[] NOT NULL DEFAULT '{}',
            created_at    timestamptz NOT NULL DEFAULT now(),
            updated_at    timestamptz NOT NULL DEFAULT now(),
            retired_at    timestamptz
        );
        CREATE INDEX clusters_active_idx ON clusters (status, updated_at DESC);

        CREATE TABLE cluster_members (
            cluster_id  bigint NOT NULL REFERENCES clusters (cluster_id) ON DELETE CASCADE,
            trend_id    bigint NOT NULL REFERENCES trends (trend_id) ON DELETE CASCADE,
            wiki        text   NOT NULL,
            page_id     bigint NOT NULL,
            page_title  text   NOT NULL,
            similarity  double precision NOT NULL,   -- mean cosine similarity to the others
            PRIMARY KEY (cluster_id, trend_id)
        );

        ALTER TABLE trends
            ADD CONSTRAINT trends_cluster_fk FOREIGN KEY (cluster_id)
            REFERENCES clusters (cluster_id) ON DELETE SET NULL;

        -- Every LLM request (for the daily budget, latency and token numbers in METRICS.md).
        CREATE TABLE llm_calls (
            call_id        bigserial PRIMARY KEY,
            purpose        text        NOT NULL,   -- explanation | cluster_title
            model          text        NOT NULL,
            status         text        NOT NULL,   -- ok | error
            input_tokens   integer,
            output_tokens  integer,
            latency_ms     integer,
            error          text,
            created_at     timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX llm_calls_created_idx ON llm_calls (created_at);
        """
    )


def downgrade() -> None:
    op.execute(
        """
        ALTER TABLE trends DROP CONSTRAINT IF EXISTS trends_cluster_fk;
        UPDATE trends SET cluster_id = NULL;
        DROP TABLE IF EXISTS llm_calls, cluster_members, clusters, trend_explanations,
            page_summaries;
        """
    )
