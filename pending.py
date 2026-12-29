"""Profile-local, short-lived proposals shared by the tool host and gateway."""

import json
import secrets
import sqlite3
import time
from contextlib import closing, contextmanager

TTL = 300


def session_key(ctx):
    session = ctx.session
    if not ctx.session_id or session.cron is not None:
        raise ValueError("An interactive chat is required")
    origin = session.origin
    if origin:
        if origin.chat_type != "dm" or not origin.user_id or not origin.chat_id:
            raise ValueError("Use a direct message")
        route = [origin.platform, origin.chat_id, origin.user_id, origin.thread_id]
    else:
        if session.platform != "local" and session.surface not in (
            "cli",
            "desktop",
            "tui",
            "local",
        ):
            raise ValueError("Unsupported chat")
        route = ["local"]
    return json.dumps([ctx.services.profile, ctx.session_id, *route])


@contextmanager
def queue(services):
    path = services.data_dir / "proposals.sqlite3"
    if (
        services.policy.check_read(path)
        or services.policy.check_write(path)
        or path.is_symlink()
    ):
        raise PermissionError("Proposal storage unavailable")
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.touch(mode=0o600, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=3)) as db, db:
        db.execute("PRAGMA secure_delete=ON")
        db.execute(
            "CREATE TABLE IF NOT EXISTS pending (id TEXT PRIMARY KEY, owner TEXT, expires REAL, payload TEXT)"
        )
        db.execute("DELETE FROM pending WHERE expires <= ?", (time.time(),))
        yield db


def stage(ctx, payload):
    owner = session_key(ctx)
    key = secrets.token_hex(8)
    with queue(ctx.services) as db:
        if db.execute("SELECT count(*) FROM pending").fetchone()[0] >= 64:
            raise ValueError("Too many proposals")
        db.execute(
            "INSERT INTO pending VALUES (?, ?, ?, ?)",
            (key, owner, time.time() + TTL, payload),
        )
    return key


def take(ctx, key):
    """Consume before asking. Denials, timeouts and crashes cannot leave a reusable grant."""
    owner = session_key(ctx)
    with queue(ctx.services) as db:
        row = db.execute(
            "DELETE FROM pending WHERE id=? AND owner=? RETURNING payload, expires",
            (key, owner),
        ).fetchone()
    if not row:
        raise ValueError("Unavailable proposal")
    return row
