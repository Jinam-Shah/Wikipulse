"""Public API keys: generated once, shown once, stored only as a SHA-256 hash."""

from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass

import psycopg

KEY_PREFIX = "wp_"
DEFAULT_KEY_LIMIT = 600  # requests per minute


def new_key() -> str:
    """'wp_' + 43 URL-safe characters (256 bits of randomness)."""
    return KEY_PREFIX + secrets.token_urlsafe(32)


def hash_key(key: str) -> str:
    # A fast hash is fine here: keys are long random strings, not guessable passwords.
    return hashlib.sha256(key.encode()).hexdigest()


def display_prefix(key: str) -> str:
    return key[:10]


@dataclass(frozen=True)
class ApiKey:
    key_id: int
    user_id: int | None
    name: str
    rate_limit_per_minute: int


def create_key(
    conn: psycopg.Connection, name: str, user_id: int | None = None,
    rate_limit_per_minute: int = DEFAULT_KEY_LIMIT,
) -> tuple[str, int]:  # fmt: skip
    """Returns (the key, its id). The key itself is not stored anywhere."""
    key = new_key()
    key_id = conn.execute(
        "INSERT INTO api_keys (user_id, name, prefix, key_hash, rate_limit_per_minute) "
        "VALUES (%s, %s, %s, %s, %s) RETURNING key_id",
        (user_id, name, display_prefix(key), hash_key(key), rate_limit_per_minute),
    ).fetchone()[0]
    return key, key_id


def lookup(conn: psycopg.Connection, key: str) -> ApiKey | None:
    """The active key matching `key`, or None. Records last use at most once a minute."""
    if not key.startswith(KEY_PREFIX) or len(key) > 100:
        return None
    row = conn.execute(
        "UPDATE api_keys SET last_used_at = now() WHERE key_hash = %s AND revoked_at IS NULL "
        "AND (last_used_at IS NULL OR last_used_at < now() - interval '1 minute') "
        "RETURNING key_id, user_id, name, rate_limit_per_minute",
        (hash_key(key),),
    ).fetchone()
    if row is None:  # recently used (no update needed) or unknown/revoked
        row = conn.execute(
            "SELECT key_id, user_id, name, rate_limit_per_minute FROM api_keys "
            "WHERE key_hash = %s AND revoked_at IS NULL",
            (hash_key(key),),
        ).fetchone()
    if row is None:
        return None
    if isinstance(row, dict):
        return ApiKey(**row)
    return ApiKey(*row)


def revoke(conn: psycopg.Connection, key_id: int, user_id: int | None = None) -> bool:
    cur = conn.execute(
        "UPDATE api_keys SET revoked_at = now() WHERE key_id = %s AND revoked_at IS NULL "
        "AND (%s::int IS NULL OR user_id = %s)",
        (key_id, user_id, user_id),
    )
    return cur.rowcount == 1
