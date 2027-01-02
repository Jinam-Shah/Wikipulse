"""WikiPulse API commands.

python -m wikipulse.api serve [--port 8000] [--reload]
python -m wikipulse.api keys create --name "my site"     # prints the key once
python -m wikipulse.api keys list
python -m wikipulse.api keys revoke 3
python -m wikipulse.api openapi > docs/openapi.json      # regenerate the published schema
"""

from __future__ import annotations

import argparse
import json
import sys


def openapi_schema() -> dict:
    from wikipulse.api.app import create_app
    from wikipulse.config import load_settings

    # Building the schema needs no database: the pool only opens when the app starts.
    return create_app(load_settings(), wikimedia=object()).openapi()


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m wikipulse.api", description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    serve = sub.add_parser("serve", help="run the API with uvicorn")
    serve.add_argument("--host", default="0.0.0.0")
    serve.add_argument("--port", type=int)
    serve.add_argument("--reload", action="store_true", help="restart on code changes (dev)")
    keys = sub.add_parser("keys", help="manage API keys")
    ks = keys.add_subparsers(dest="action", required=True)
    create = ks.add_parser("create")
    create.add_argument("--name", required=True)
    create.add_argument("--limit", type=int, default=600, help="requests per minute")
    ks.add_parser("list")
    revoke = ks.add_parser("revoke")
    revoke.add_argument("key_id", type=int)
    sub.add_parser("openapi", help="print the OpenAPI schema as JSON")
    args = p.parse_args(argv)

    if args.cmd == "openapi":
        json.dump(openapi_schema(), sys.stdout, indent=2, sort_keys=True)
        sys.stdout.write("\n")
        return 0

    from wikipulse.config import load_settings
    from wikipulse.db.__main__ import upgrade

    settings = load_settings()
    upgrade(settings.database_url)

    if args.cmd == "serve":
        import uvicorn

        uvicorn.run("wikipulse.api.app:create_app", factory=True, host=args.host,
                    port=args.port or settings.api_port, reload=args.reload,
                    proxy_headers=settings.api_trust_proxy, log_level="info")  # fmt: skip
        return 0

    import psycopg

    from wikipulse.api import keys as apikeys

    with psycopg.connect(settings.database_url, autocommit=True) as conn:
        if args.action == "create":
            key, key_id = apikeys.create_key(conn, args.name, None, args.limit)
            print(f"key_id={key_id}\n{key}\n(store it now: it is not saved anywhere)")
        elif args.action == "list":
            for r in conn.execute(
                "SELECT key_id, name, prefix, rate_limit_per_minute, created_at, last_used_at, "
                "revoked_at FROM api_keys ORDER BY key_id"
            ):
                print(" | ".join("" if v is None else str(v) for v in r))
        else:
            ok = apikeys.revoke(conn, args.key_id)
            print("revoked" if ok else "no such active key")
            return 0 if ok else 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
