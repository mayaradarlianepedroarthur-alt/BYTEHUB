"""Autenticação, sessões no servidor, CSRF, limites de tentativas e cabeçalhos."""
import hashlib, hmac, secrets, string, time
from functools import wraps
from flask import g, request, session, abort, redirect, url_for, current_app, flash
from werkzeug.security import generate_password_hash, check_password_hash
from . import db

SYMBOLS = "!@#$%&*?+="
DUMMY_HASH = generate_password_hash("bytehub-dummy", method="scrypt")

def now():
    return int(time.time())

def hash_password(p):
    return generate_password_hash(p, method="scrypt")

def new_password(n=16):
    pools = [string.ascii_lowercase, string.ascii_uppercase, string.digits, SYMBOLS]
    chars = [secrets.choice(p) for p in pools]
    chars += [secrets.choice("".join(pools)) for _ in range(n - 4)]
    secrets.SystemRandom().shuffle(chars)
    return "".join(chars)

def ip_hash():
    return hmac.new(current_app.secret_key.encode(), (request.remote_addr or "?").encode(), "sha256").hexdigest()[:32]

def _th(t):
    return hashlib.sha256(t.encode()).hexdigest()

def limit(key, max_hits, window):
    """Conta a tentativa e responde 429 se passar do limite."""
    with db.tx():
        db.run("DELETE FROM rate_events WHERE ts < ?", now() - 86400)
        if db.val("SELECT COUNT(*) FROM rate_events WHERE key=? AND ts>?", key, now() - window) >= max_hits:
            abort(429)
        db.run("INSERT INTO rate_events VALUES(?,?)", key, now())

def suspicious(kind, detail):
    db.run("INSERT INTO suspicious(kind,detail,ts) VALUES(?,?,?)", kind, detail[:300], now())

def start_session(user_id):
    token = secrets.token_urlsafe(32)
    session.clear()
    session.permanent = True
    session["t"] = token
    db.run("INSERT INTO sessions(user_id,token_hash,created_at,last_seen,expires_at,ip_hash,agent) VALUES(?,?,?,?,?,?,?)",
           user_id, _th(token), now(), now(), now() + 30 * 86400, ip_hash(), request.user_agent.string[:200])
    db.run("INSERT OR IGNORE INTO user_ips VALUES(?,?)", user_id, ip_hash())

def end_session():
    if g.get("sess"):
        db.run("DELETE FROM sessions WHERE id=?", g.sess["id"])
    session.clear()

def authenticate(email, password):
    """Retorna (usuário, erro). Bloqueia a conta por 15 min após 5 erros."""
    limit("login:" + ip_hash(), 20, 900)
    u = db.one("SELECT * FROM users WHERE email=?", email.strip().lower())
    generic = "E-mail ou senha incorretos."
    if not u:
        check_password_hash(DUMMY_HASH, password)
        return None, generic
    if u["locked_until"] > now():
        return None, "Conta protegida após várias tentativas. Aguarde 15 minutos."
    if not check_password_hash(u["pw_hash"], password):
        fails = u["failed"] + 1
        db.run("UPDATE users SET failed=?, locked_until=? WHERE id=?",
               0 if fails >= 5 else fails, now() + 900 if fails >= 5 else 0, u["id"])
        if fails >= 5:
            suspicious("força bruta", f"conta {u['uid']} bloqueada")
        return None, generic
    if u["status"] != "active":
        return None, "Esta conta está suspensa ou foi encerrada."
    db.run("UPDATE users SET failed=0 WHERE id=?", u["id"])
    return u, None

def confirm_password(password):
    """Confirmação de identidade em operações importantes. 5 erros encerram a sessão."""
    if check_password_hash(g.user["pw_hash"], password or ""):
        db.run("UPDATE sessions SET fails=0, sudo_until=? WHERE id=?", now() + 900, g.sess["id"])
        return True
    fails = g.sess["fails"] + 1
    db.run("UPDATE sessions SET fails=? WHERE id=?", fails, g.sess["id"])
    if fails >= 5:
        suspicious("sessão encerrada", f"senha errada 5x — {g.user['uid']}")
        end_session()
        abort(403, "BH:Sessão encerrada por segurança. Entre novamente.")
    return False

def login_required(f):
    @wraps(f)
    def w(*a, **k):
        if not g.user:
            flash("Entre na sua conta para continuar.", "error")
            return redirect(url_for("auth.login", next=request.path))
        if not g.user["display_name"] and request.endpoint not in ("account.setup", "auth.logout"):
            return redirect(url_for("account.setup"))
        return f(*a, **k)
    return w

def sudo_required(f):
    """Exige a senha digitada nos últimos 15 minutos."""
    @wraps(f)
    @login_required
    def w(*a, **k):
        if g.sess["sudo_until"] < now():
            nxt = request.path if request.method == "GET" else (request.referrer or "/")
            flash("Confirme sua senha para continuar.", "error")
            return redirect(url_for("auth.confirm", next=nxt))
        return f(*a, **k)
    return w

def safe_next(value, default="/"):
    from urllib.parse import urlsplit
    if value:
        p = urlsplit(value)
        path = p.path + ("?" + p.query if p.query else "")
        if path.startswith("/") and not path.startswith("//") and "\\" not in path:
            return path
    return default

def init_app(app):
    @app.before_request
    def load():
        g.user = g.sess = None
        t = session.get("t")
        if t and request.endpoint != "static":
            s = db.one("SELECT * FROM sessions WHERE token_hash=?", _th(t))
            if s and s["expires_at"] > now():
                u = db.one("SELECT * FROM users WHERE id=?", s["user_id"])
                if s["agent"] != request.user_agent.string[:200]:
                    # cookie usado em outro navegador: trata como roubo de sessão
                    major = lambda a: a.split("/")[0] + a[a.find("("):a.find(")")]
                    if major(s["agent"]) != major(request.user_agent.string[:200]):
                        suspicious("sessão suspeita", f"navegador mudou — {u['uid']}")
                        db.run("DELETE FROM sessions WHERE id=?", s["id"])
                        session.clear()
                        return
                if u and u["status"] == "active":
                    if not u["is_admin"] and u["email"] == current_app.config["ADMIN_EMAIL"]:
                        db.run("UPDATE users SET is_admin=1 WHERE id=?", u["id"])
                        u = db.one("SELECT * FROM users WHERE id=?", u["id"])
                    g.user, g.sess = u, s
                    if now() - s["last_seen"] > 300:
                        db.run("UPDATE sessions SET last_seen=? WHERE id=?", now(), s["id"])
                        db.run("INSERT OR IGNORE INTO user_ips VALUES(?,?)", u["id"], ip_hash())
                    return
            session.pop("t", None)

    @app.before_request
    def csrf():
        if request.method == "POST":
            sent = request.form.get("csrf") or request.headers.get("X-CSRF", "")
            if not session.get("csrf") or not hmac.compare_digest(sent.encode(), session["csrf"].encode()):
                abort(400)

    def csrf_token():
        if "csrf" not in session:
            session["csrf"] = secrets.token_urlsafe(24)
        return session["csrf"]
    app.jinja_env.globals["csrf_token"] = csrf_token

    @app.after_request
    def headers(r):
        c = current_app.config
        connect, origin = "'self'", ""
        if c["STORAGE"] == "s3" and c["S3_ENDPOINT"]:
            from urllib.parse import urlsplit
            e = urlsplit(c["S3_ENDPOINT"])
            origin = f" {e.scheme}://{e.netloc}"
            connect += origin
        r.headers.setdefault("Content-Security-Policy", f"connect-src {connect}; "
            f"default-src 'self'; img-src 'self' data: blob: https:{origin}; style-src 'self' 'unsafe-inline'; "
            "object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'")
        r.headers["X-Content-Type-Options"] = "nosniff"
        r.headers["Referrer-Policy"] = "same-origin"
        if g.get("user") and request.endpoint != "static":
            r.headers.setdefault("Cache-Control", "private, no-store")
        return r
