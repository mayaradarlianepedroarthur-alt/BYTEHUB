"""BYTEHUB — YOUR SOFTWARE. YOUR SPACE."""
import os, secrets, time
from pathlib import Path
from flask import Flask, render_template, request, g
from werkzeug.middleware.proxy_fix import ProxyFix

def create_app(overrides=None):
    app = Flask(__name__)
    env = os.environ.get
    vercel = bool(env("VERCEL"))
    if vercel:
        # sem estas variáveis os dados se perderiam: mostra o que falta em vez de fingir que salva
        need = ["BYTEHUB_SECRET", "TURSO_DATABASE_URL", "TURSO_AUTH_TOKEN", "BYTEHUB_S3_ENDPOINT",
                "BYTEHUB_S3_BUCKET", "BYTEHUB_S3_KEY_ID", "BYTEHUB_S3_SECRET"]
        missing = [n for n in need if not env(n)]
        if missing:
            @app.route("/", defaults={"path": ""})
            @app.route("/<path:path>")
            def setup_needed(path):
                return ("BYTEHUB: falta configurar estas variaveis na Vercel: " + ", ".join(missing),
                        503, {"Content-Type": "text/plain; charset=utf-8"})
            return app
    default_data = "/tmp/bytehub" if vercel else env("BYTEHUB_DATA", "data")
    data = Path((overrides or {}).get("DATA_DIR") or default_data).resolve()
    app.config.update(
        DATA_DIR=str(data),
        MAX_UPLOAD_MB=int(env("BYTEHUB_MAX_UPLOAD_MB", "5000000")),   # ~4,7 TB por envio
        BIG_MB=100, PART_MB=64,                       # acima de BIG_MB o envio é em partes
        QUOTA_GB=int(env("BYTEHUB_QUOTA_GB", "0")),   # total por conta; 0 = sem limite
        STORAGE="s3" if vercel else env("BYTEHUB_STORAGE", "local"),
        S3_BUCKET=env("BYTEHUB_S3_BUCKET", ""), S3_ENDPOINT=env("BYTEHUB_S3_ENDPOINT", ""),
        S3_KEY_ID=env("BYTEHUB_S3_KEY_ID", ""), S3_SECRET=env("BYTEHUB_S3_SECRET", ""),
        S3_REGION=env("BYTEHUB_S3_REGION", "auto"), ADMIN_EMAIL=env("BYTEHUB_ADMIN_EMAIL", "").strip().lower(),
        REQUIRE_SCAN=env("BYTEHUB_REQUIRE_SCAN", "1") == "1",
        SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=vercel or env("BYTEHUB_HTTPS", "0") == "1",
        PERMANENT_SESSION_LIFETIME=30 * 86400,
    )
    app.config.update(overrides or {})
    app.config["MAX_CONTENT_LENGTH"] = app.config["MAX_UPLOAD_MB"] * 1024 * 1024
    data.mkdir(parents=True, exist_ok=True)
    app.secret_key = env("BYTEHUB_SECRET")
    if not app.secret_key:
        key = data / "secret.key"
        if not key.exists():
            key.write_text(secrets.token_hex(32))
            os.chmod(key, 0o600)
        app.secret_key = key.read_text().strip()
    if vercel or env("BYTEHUB_TRUST_PROXY") == "1":
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    from . import db, security, services, content
    db.init_app(app)
    security.init_app(app)
    content.init_app(app)
    from .views import auth, main, projects, studio, account, admin, api
    for m in (auth, main, projects, studio, account, admin, api):
        app.register_blueprint(m.bp)

    @app.context_processor
    def globs():
        u = g.get("user")
        ctx = dict(direct=app.config["STORAGE"] == "s3", me=u, CATEGORIES=services.CATEGORIES, SYSTEMS=services.SYSTEMS, unread=0, balance=0)
        if u:
            ctx["unread"] = db.val("SELECT COUNT(*) FROM notifications WHERE user_id=? AND read=0", u["id"])
            ctx["balance"] = services.balance(u["id"])
        return ctx

    def error(e):
        msgs = {400: "O pedido não pôde ser entendido. Recarregue a página e tente de novo.",
                403: "Você não tem permissão para fazer isso.",
                404: "Não encontramos essa página. Ela pode ser privada ou ter sido removida.",
                413: f"Arquivo grande demais. O limite é {content.size(app.config['MAX_CONTENT_LENGTH'])}.",
                429: "Muitas tentativas. Espere um pouco e tente novamente."}
        code = getattr(e, "code", 500)
        desc = getattr(e, "description", "")
        if not str(desc).startswith("BH:"):
            desc = msgs.get(code, "Algo deu errado.")
        return render_template("error.html", code=code, message=str(desc).removeprefix("BH:")), code
    for c in (400, 403, 404, 413, 429):
        app.register_error_handler(c, error)
    return app
