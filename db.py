"""Banco de dados (SQLite em modo WAL)."""
import base64, os, sqlite3
from contextlib import contextmanager
from pathlib import Path
from flask import g, current_app

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, uid TEXT UNIQUE NOT NULL, email TEXT UNIQUE NOT NULL,
 pw_hash TEXT NOT NULL, display_name TEXT, name_key TEXT UNIQUE, bio TEXT NOT NULL DEFAULT '', avatar TEXT, banner TEXT,
 is_admin INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL DEFAULT 'active', created_at INTEGER NOT NULL,
 delete_requested_at INTEGER, failed INTEGER NOT NULL DEFAULT 0, locked_until INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS issued_emails(email TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS reserved_names(name_key TEXT PRIMARY KEY, user_id INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS sessions(id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, token_hash TEXT UNIQUE NOT NULL,
 created_at INTEGER, last_seen INTEGER, expires_at INTEGER, ip_hash TEXT, agent TEXT,
 sudo_until INTEGER NOT NULL DEFAULT 0, fails INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS user_ips(user_id INTEGER, ip_hash TEXT, PRIMARY KEY(user_id, ip_hash));
CREATE TABLE IF NOT EXISTS rate_events(key TEXT, ts INTEGER);
CREATE INDEX IF NOT EXISTS ix_rate ON rate_events(key, ts);
CREATE TABLE IF NOT EXISTS projects(id INTEGER PRIMARY KEY, code TEXT UNIQUE NOT NULL, owner_id INTEGER NOT NULL,
 name TEXT NOT NULL, short_desc TEXT, description TEXT, readme TEXT, category TEXT, tags TEXT, os TEXT,
 install TEXT, license TEXT, visibility TEXT NOT NULL DEFAULT 'private', icon TEXT, show_code INTEGER NOT NULL DEFAULT 1,
 show_old INTEGER NOT NULL DEFAULT 1, status TEXT NOT NULL DEFAULT 'active', featured INTEGER NOT NULL DEFAULT 0,
 downloads INTEGER NOT NULL DEFAULT 0, search TEXT, created_at INTEGER, updated_at INTEGER);
CREATE TABLE IF NOT EXISTS screenshots(id INTEGER PRIMARY KEY, project_id INTEGER, key TEXT);
CREATE TABLE IF NOT EXISTS versions(id INTEGER PRIMARY KEY, project_id INTEGER, version TEXT, changelog TEXT,
 author_id INTEGER, created_at INTEGER, UNIQUE(project_id, version));
CREATE TABLE IF NOT EXISTS files(id INTEGER PRIMARY KEY, version_id INTEGER, name TEXT, key TEXT, size INTEGER,
 sha256 TEXT, scan TEXT NOT NULL, scan_note TEXT, created_at INTEGER);
CREATE TABLE IF NOT EXISTS project_access(project_id INTEGER, user_id INTEGER, PRIMARY KEY(project_id, user_id));
CREATE TABLE IF NOT EXISTS transfers(project_id INTEGER PRIMARY KEY, to_user INTEGER, created_at INTEGER);
CREATE TABLE IF NOT EXISTS downloads(id INTEGER PRIMARY KEY, project_id INTEGER, file_id INTEGER, user_id INTEGER,
 ip_hash TEXT, counted INTEGER, credited INTEGER, ts INTEGER);
CREATE INDEX IF NOT EXISTS ix_dl ON downloads(project_id, ts);
CREATE TABLE IF NOT EXISTS ledger(id INTEGER PRIMARY KEY, user_id INTEGER, amount INTEGER, kind TEXT,
 project_id INTEGER, note TEXT, ts INTEGER);
CREATE TABLE IF NOT EXISTS reviews(id INTEGER PRIMARY KEY, project_id INTEGER, user_id INTEGER, stars INTEGER CHECK(stars BETWEEN 1 AND 5),
 body TEXT, ts INTEGER, hidden INTEGER NOT NULL DEFAULT 0, UNIQUE(project_id, user_id));
CREATE TABLE IF NOT EXISTS comments(id INTEGER PRIMARY KEY, project_id INTEGER, user_id INTEGER, body TEXT, ts INTEGER, hidden INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS reports(id INTEGER PRIMARY KEY, reporter_id INTEGER, kind TEXT, target_id INTEGER, reason TEXT, ts INTEGER,
 status TEXT NOT NULL DEFAULT 'open', UNIQUE(reporter_id, kind, target_id));
CREATE TABLE IF NOT EXISTS follows(follower_id INTEGER, user_id INTEGER, PRIMARY KEY(follower_id, user_id));
CREATE TABLE IF NOT EXISTS project_follows(user_id INTEGER, project_id INTEGER, PRIMARY KEY(user_id, project_id));
CREATE TABLE IF NOT EXISTS notifications(id INTEGER PRIMARY KEY, user_id INTEGER, kind TEXT, text TEXT, url TEXT, ts INTEGER, read INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY, admin_id INTEGER, action TEXT, detail TEXT, ts INTEGER);
CREATE TABLE IF NOT EXISTS suspicious(id INTEGER PRIMARY KEY, kind TEXT, detail TEXT, ts INTEGER);
CREATE TABLE IF NOT EXISTS blocked_hashes(sha256 TEXT PRIMARY KEY, note TEXT);
"""

class Row(tuple):
    """Linha com acesso por nome, como sqlite3.Row."""
    def __new__(cls, cols, values):
        r = super().__new__(cls, values)
        r.cols = cols
        return r
    def keys(self):
        return list(self.cols)
    def __getitem__(self, k):
        return super().__getitem__(self.cols.index(k) if isinstance(k, str) else k)

class Result(list):
    lastrowid = None
    rowcount = 0
    def fetchall(self):
        return list(self)
    def fetchone(self):
        return self[0] if self else None

def _enc(v):
    if v is None:
        return {"type": "null"}
    if isinstance(v, int):
        return {"type": "integer", "value": str(int(v))}
    if isinstance(v, float):
        return {"type": "float", "value": v}
    if isinstance(v, bytes):
        return {"type": "blob", "base64": base64.b64encode(v).decode()}
    return {"type": "text", "value": str(v)}

def _dec(c):
    t = c["type"]
    if t == "null":
        return None
    if t == "integer":
        return int(c["value"])
    if t == "blob":
        return base64.b64decode(c["base64"] + "==")
    return c["value"]

class Turso:
    """Banco SQLite hospedado, acessado por HTTP (protocolo /v2/pipeline)."""
    def __init__(self, url, token):
        import requests
        self.url = url.replace("libsql://", "https://").rstrip("/")
        self.http = requests.Session()
        self.http.headers["Authorization"] = f"Bearer {token}"
        self.baton = None
        self.in_transaction = False

    def _send(self, reqs, keep):
        if not keep:
            reqs = reqs + [{"type": "close"}]
        r = self.http.post(self.url + "/v2/pipeline", json={"baton": self.baton, "requests": reqs}, timeout=30)
        r.raise_for_status()
        data = r.json()
        self.baton = data.get("baton") if keep else None
        if data.get("base_url"):
            self.url = data["base_url"].rstrip("/")
        for res in data["results"]:
            if res["type"] == "error":
                raise sqlite3.DatabaseError(res["error"]["message"])
        return data["results"]

    def execute(self, sql, args=()):
        word = sql.lstrip().split(None, 1)[0].upper()
        ending = word in ("COMMIT", "ROLLBACK")
        keep = word == "BEGIN" or (self.in_transaction and not ending)
        try:
            res = self._send([{"type": "execute", "stmt": {"sql": sql, "args": [_enc(a) for a in args]}}], keep)
        finally:
            if ending:
                self.in_transaction, self.baton = False, None
        if word == "BEGIN":
            self.in_transaction = True
        data = res[0]["response"]["result"]
        cols = [c["name"] for c in data["cols"]]
        out = Result(Row(cols, [_dec(c) for c in row]) for row in data["rows"])
        out.rowcount = data.get("affected_row_count", 0)
        out.lastrowid = int(data["last_insert_rowid"]) if data.get("last_insert_rowid") else None
        return out

    def executescript(self, sql):
        self._send([{"type": "sequence", "sql": sql}], False)

    def close(self):
        if self.in_transaction:
            self.execute("ROLLBACK")
        self.http.close()

def connect(path):
    if os.environ.get("TURSO_DATABASE_URL"):
        return Turso(os.environ["TURSO_DATABASE_URL"], os.environ.get("TURSO_AUTH_TOKEN", ""))
    c = sqlite3.connect(path, timeout=30, isolation_level=None)
    c.row_factory = sqlite3.Row
    return c

def get():
    if "db" not in g:
        g.db = connect(Path(current_app.config["DATA_DIR"]) / "bytehub.db")
    return g.db

def q(sql, *a):
    return get().execute(sql, a).fetchall()

def one(sql, *a):
    return get().execute(sql, a).fetchone()

def val(sql, *a):
    r = one(sql, *a)
    return r[0] if r else None

def run(sql, *a):
    return get().execute(sql, a).lastrowid

@contextmanager
def tx():
    """Transação com trava de escrita (evita gasto duplo e corridas)."""
    c = get()
    if c.in_transaction:
        yield c
        return
    c.execute("BEGIN IMMEDIATE")
    try:
        yield c
        c.execute("COMMIT")
    except BaseException:
        c.execute("ROLLBACK")
        raise

def init_app(app):
    c = connect(Path(app.config["DATA_DIR"]) / "bytehub.db")
    if not isinstance(c, Turso):
        c.execute("PRAGMA journal_mode=WAL")
    c.executescript(SCHEMA)
    c.close()

    @app.teardown_appcontext
    def close(_):
        d = g.pop("db", None)
        if d:
            d.close()
