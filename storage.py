"""Small storage layer for sync codes and rate limits.

Uses PostgreSQL when DATABASE_URL is set (recommended on Render, because the
free web service's disk is wiped on every restart). Otherwise it uses a local
SQLite file, which is fine on your own computer.
"""

import json
import os
import sqlite3
import threading
import time

DATABASE_URL = os.environ.get('DATABASE_URL', '').strip()
SQLITE_PATH = os.environ.get('SQLITE_PATH', 'practice_lab.db')
_lock = threading.Lock()

if DATABASE_URL.startswith(('postgres://', 'postgresql://')):
    import psycopg
    PARAM = '%s'

    def _connect():
        return psycopg.connect(DATABASE_URL, autocommit=True)
else:
    PARAM = '?'

    def _connect():
        conn = sqlite3.connect(SQLITE_PATH, timeout=10, check_same_thread=False)
        conn.isolation_level = None   # autocommit
        return conn

_conn = None


def _db():
    global _conn
    if _conn is None or getattr(_conn, 'closed', False):
        _conn = _connect()
        for sql in (
            'CREATE TABLE IF NOT EXISTS sync (code TEXT PRIMARY KEY, state TEXT NOT NULL, updated DOUBLE PRECISION NOT NULL)',
            'CREATE TABLE IF NOT EXISTS hits (bucket TEXT NOT NULL, ts DOUBLE PRECISION NOT NULL)',
            'CREATE TABLE IF NOT EXISTS daily (day TEXT PRIMARY KEY, count INTEGER NOT NULL)',
            'CREATE TABLE IF NOT EXISTS logins (email TEXT PRIMARY KEY, code_hash TEXT NOT NULL, token_hash TEXT NOT NULL, expires DOUBLE PRECISION NOT NULL, attempts INTEGER NOT NULL)',
            'CREATE TABLE IF NOT EXISTS sessions (token_hash TEXT PRIMARY KEY, email TEXT NOT NULL, created DOUBLE PRECISION NOT NULL)',
        ):
            _conn.execute(sql)
    return _conn


def _retry(func):
    """Run a database call again once on a fresh connection if the old one dropped."""
    def wrapper(*args, **kwargs):
        global _conn
        try:
            return func(*args, **kwargs)
        except Exception:
            _conn = None
            return func(*args, **kwargs)
    wrapper.__name__ = func.__name__
    wrapper.__doc__ = func.__doc__
    return wrapper


def _q(sql):
    return sql.replace('?', PARAM)


def backend():
    return 'postgres' if PARAM == '%s' else 'sqlite'


# ---------------------------------------------------------------- rate limits
@_retry
def allow(bucket, per_hour, daily_limit=None):
    """Record one request in `bucket`. Return None if allowed, or a reason string."""
    now = time.time()
    today = time.strftime('%Y-%m-%d', time.gmtime(now))
    with _lock:
        db = _db()
        db.execute(_q('DELETE FROM hits WHERE ts < ?'), (now - 3600,))
        if daily_limit is not None:
            row = db.execute(_q('SELECT count FROM daily WHERE day = ?'), (today,)).fetchone()
            if row and row[0] >= daily_limit:
                return 'The site has reached its daily limit for Claude requests.'
        row = db.execute(_q('SELECT COUNT(*) FROM hits WHERE bucket = ?'), (bucket,)).fetchone()
        if row[0] >= per_hour:
            return 'You have reached the hourly limit. Please try again later.'
        db.execute(_q('INSERT INTO hits (bucket, ts) VALUES (?, ?)'), (bucket, now))
        if daily_limit is not None:
            if db.execute(_q('SELECT 1 FROM daily WHERE day = ?'), (today,)).fetchone():
                db.execute(_q('UPDATE daily SET count = count + 1 WHERE day = ?'), (today,))
            else:
                db.execute(_q('INSERT INTO daily (day, count) VALUES (?, 1)'), (today,))
    return None


# ---------------------------------------------------------------- progress sync
@_retry
def get_state(code):
    with _lock:
        row = _db().execute(_q('SELECT state FROM sync WHERE code = ?'), (code,)).fetchone()
    return json.loads(row[0]) if row else None


@_retry
def put_state(code, state):
    text = json.dumps(state, separators=(',', ':'))
    now = time.time()
    with _lock:
        db = _db()
        if db.execute(_q('SELECT 1 FROM sync WHERE code = ?'), (code,)).fetchone():
            db.execute(_q('UPDATE sync SET state = ?, updated = ? WHERE code = ?'), (text, now, code))
        else:
            db.execute(_q('INSERT INTO sync (code, state, updated) VALUES (?, ?, ?)'), (code, text, now))


# ---------------------------------------------------------------- email sign-in
@_retry
def save_login(email, code_hash, token_hash, expires):
    """Store a new sign-in code for this email, replacing any older one."""
    with _lock:
        db = _db()
        db.execute(_q('DELETE FROM logins WHERE email = ?'), (email,))
        db.execute(_q('DELETE FROM logins WHERE expires < ?'), (time.time(),))
        db.execute(_q('INSERT INTO logins (email, code_hash, token_hash, expires, attempts) VALUES (?, ?, ?, ?, 0)'),
                   (email, code_hash, token_hash, expires))


@_retry
def get_login(email):
    with _lock:
        row = _db().execute(_q('SELECT code_hash, expires, attempts FROM logins WHERE email = ?'), (email,)).fetchone()
    return tuple(row) if row else None


@_retry
def login_by_token(token_hash):
    with _lock:
        row = _db().execute(_q('SELECT email, expires FROM logins WHERE token_hash = ?'), (token_hash,)).fetchone()
    return tuple(row) if row else None


@_retry
def bump_attempts(email):
    with _lock:
        _db().execute(_q('UPDATE logins SET attempts = attempts + 1 WHERE email = ?'), (email,))


@_retry
def delete_login(email):
    with _lock:
        _db().execute(_q('DELETE FROM logins WHERE email = ?'), (email,))


@_retry
def create_session(token_hash, email):
    with _lock:
        _db().execute(_q('INSERT INTO sessions (token_hash, email, created) VALUES (?, ?, ?)'),
                      (token_hash, email, time.time()))


@_retry
def session_email(token_hash):
    with _lock:
        row = _db().execute(_q('SELECT email FROM sessions WHERE token_hash = ?'), (token_hash,)).fetchone()
    return row[0] if row else None


@_retry
def delete_session(token_hash):
    with _lock:
        _db().execute(_q('DELETE FROM sessions WHERE token_hash = ?'), (token_hash,))
