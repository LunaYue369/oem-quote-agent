"""Postgres connection. A pooled URL for normal writes and a direct URL for migrations
and checkpointer setup.
"""

import contextlib
import os
from collections.abc import Iterator
from pathlib import Path

import psycopg

ENV_PATH = Path(__file__).resolve().parent.parent / ".env"

POOLED_VAR = "DATABASE_URL"
DIRECT_VAR = "DATABASE_URL_DIRECT"


def _load_env_file() -> dict[str, str]:
    """Read .env into a dict; empty if the file is missing."""
    if not ENV_PATH.exists():
        return {}

    out = {}
    for line in ENV_PATH.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        out[key.strip()] = value.strip()
    return out


def connection_url(*, direct: bool = False) -> str:
    """Return the pooled or the direct connection string."""
    var = DIRECT_VAR if direct else POOLED_VAR
    url = os.environ.get(var) or _load_env_file().get(var)
    if not url:
        raise RuntimeError(
            f"{var} is missing: found neither in the environment nor in {ENV_PATH.name}. "
            f"Copy the connection string with connection pooling {'off' if direct else 'on'} from your Postgres provider."
        )
    return url


@contextlib.contextmanager
def connect(*, direct: bool = False, autocommit: bool = False) -> Iterator[psycopg.Connection]:
    """Open a connection for use in a with block."""
    conn = psycopg.connect(connection_url(direct=direct), autocommit=autocommit)
    try:
        yield conn
        if not autocommit:
            conn.commit()
    except Exception:
        if not autocommit:
            conn.rollback()
        raise
    finally:
        conn.close()
