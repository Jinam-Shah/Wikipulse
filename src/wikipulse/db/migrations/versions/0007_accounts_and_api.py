"""Phase 10: accounts (Auth.js schema), watchlists, preferences, API keys, and the
tables alerts will fill in Phase 12 (push subscriptions, notification log).

Revision ID: 0007
Revises: 0006
Create Date: 2027-01-02
"""

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        -- Auth.js tables, exactly as @auth/pg-adapter expects them (the Next.js frontend
        -- signs users in and writes these; the API only reads `users`). password_hash is
        -- ours, for the email + password (Credentials) sign-in.
        CREATE TABLE users (
            id               serial PRIMARY KEY,
            name             varchar(255),
            email            varchar(255),
            "emailVerified"  timestamptz,
            image            text,
            password_hash    text,
            created_at       timestamptz NOT NULL DEFAULT now()
        );
        CREATE UNIQUE INDEX users_email_idx ON users (lower(email));

        CREATE TABLE accounts (
            id                   serial PRIMARY KEY,
            "userId"             integer      NOT NULL REFERENCES users (id) ON DELETE CASCADE,
            type                 varchar(255) NOT NULL,
            provider             varchar(255) NOT NULL,
            "providerAccountId"  varchar(255) NOT NULL,
            refresh_token        text,
            access_token         text,
            expires_at           bigint,
            id_token             text,
            scope                text,
            session_state        text,
            token_type           text
        );

        CREATE TABLE sessions (
            id              serial PRIMARY KEY,
            "userId"        integer      NOT NULL REFERENCES users (id) ON DELETE CASCADE,
            expires         timestamptz  NOT NULL,
            "sessionToken"  varchar(255) NOT NULL
        );

        CREATE TABLE verification_token (
            identifier  text        NOT NULL,
            expires     timestamptz NOT NULL,
            token       text        NOT NULL,
            PRIMARY KEY (identifier, token)
        );

        -- What a user follows: a page (exact title), a keyword (matched against page
        -- titles) or a Wikipedia category.
        CREATE TABLE watchlist_items (
            item_id     bigserial PRIMARY KEY,
            user_id     integer     NOT NULL REFERENCES users (id) ON DELETE CASCADE,
            type        text        NOT NULL CHECK (type IN ('page', 'keyword', 'category')),
            wiki        text        NOT NULL DEFAULT 'enwiki',
            value       text        NOT NULL CHECK (length(value) BETWEEN 1 AND 255),
            created_at  timestamptz NOT NULL DEFAULT now()
        );
        CREATE UNIQUE INDEX watchlist_items_unique_idx
            ON watchlist_items (user_id, type, wiki, lower(value));

        CREATE TABLE preferences (
            user_id              integer PRIMARY KEY REFERENCES users (id) ON DELETE CASCADE,
            email_alerts         boolean NOT NULL DEFAULT true,
            push_alerts          boolean NOT NULL DEFAULT false,
            -- 'big': only large spikes; 'notable': any notable activity
            sensitivity          text    NOT NULL DEFAULT 'big'
                CHECK (sensitivity IN ('big', 'notable')),
            max_alerts_per_hour  integer NOT NULL DEFAULT 5
                CHECK (max_alerts_per_hour BETWEEN 1 AND 60),
            quiet_hours_start    time,
            quiet_hours_end      time,
            digest_enabled       boolean NOT NULL DEFAULT true,
            digest_time          time    NOT NULL DEFAULT '08:00',
            time_zone            text    NOT NULL DEFAULT 'UTC',
            updated_at           timestamptz NOT NULL DEFAULT now()
        );

        -- Public API keys. Only a SHA-256 hash is stored; the key is shown once.
        CREATE TABLE api_keys (
            key_id                bigserial PRIMARY KEY,
            user_id               integer REFERENCES users (id) ON DELETE CASCADE,
            name                  text        NOT NULL,
            prefix                text        NOT NULL,   -- first characters, for display
            key_hash              text        NOT NULL UNIQUE,
            rate_limit_per_minute integer     NOT NULL DEFAULT 600,
            created_at            timestamptz NOT NULL DEFAULT now(),
            last_used_at          timestamptz,
            revoked_at            timestamptz
        );

        -- Filled by Phase 12 (alerts and the Daily Pulse).
        CREATE TABLE push_subscriptions (
            subscription_id  bigserial PRIMARY KEY,
            user_id          integer     NOT NULL REFERENCES users (id) ON DELETE CASCADE,
            endpoint         text        NOT NULL UNIQUE,
            p256dh           text        NOT NULL,
            auth             text        NOT NULL,
            created_at       timestamptz NOT NULL DEFAULT now()
        );

        CREATE TABLE notification_log (
            notification_id  bigserial PRIMARY KEY,
            user_id          integer     REFERENCES users (id) ON DELETE CASCADE,
            channel          text        NOT NULL CHECK (channel IN ('email', 'push')),
            kind             text        NOT NULL,   -- trend | edit_war | high_risk | digest
            dedupe_key       text        NOT NULL,
            subject          text,
            payload          jsonb       NOT NULL DEFAULT '{}'::jsonb,
            status           text        NOT NULL,   -- sent | skipped | failed
            error            text,
            created_at       timestamptz NOT NULL DEFAULT now(),
            UNIQUE (user_id, channel, dedupe_key)
        );
        CREATE INDEX notification_log_user_time_idx ON notification_log (user_id, created_at);

        -- The high-risk feed reads the newest edits above the model's threshold.
        CREATE INDEX edits_risk_ts_idx ON edits (ts DESC) WHERE risk_score IS NOT NULL;
        -- Page views and What Changed look pages up by title.
        CREATE INDEX edits_title_idx ON edits (wiki, page_title, ts DESC);
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP INDEX IF EXISTS edits_risk_ts_idx;
        DROP INDEX IF EXISTS edits_title_idx;
        DROP TABLE IF EXISTS notification_log, push_subscriptions, api_keys, preferences,
            watchlist_items, verification_token, sessions, accounts, users;
        """
    )
