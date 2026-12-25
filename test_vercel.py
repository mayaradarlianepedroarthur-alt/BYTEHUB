"""Modo Vercel com serviços imitados: python tests/test_vercel.py"""
import os, re, sys, threading
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import fakes, requests
from fakes import presign

# assinatura conferida com o exemplo oficial da documentação da AWS
u = presign("GET", "https://examplebucket.s3.amazonaws.com/test.txt", "AKIAIOSFODNN7EXAMPLE",
            "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY", "us-east-1", 86400, when="20130524T000000Z")
assert u.endswith("aeeed9bbccd4d02ee5c0109b86d86835f995330da4c265957d157751f604d404"), u

url = fakes.serve()
os.environ.update(VERCEL="1", BYTEHUB_SECRET="x" * 40, TURSO_DATABASE_URL=url, TURSO_AUTH_TOKEN="t",
                  BYTEHUB_S3_ENDPOINT=url, BYTEHUB_S3_BUCKET="bh", BYTEHUB_S3_KEY_ID="id", BYTEHUB_S3_SECRET="segredo")
from bytehub import create_app
from werkzeug.serving import make_server, WSGIRequestHandler
from playwright.sync_api import sync_playwright

app = create_app()
app.config["SESSION_COOKIE_SECURE"] = False          # teste local sem HTTPS
app.config.update(BIG_MB=5, PART_MB=5)               # força o envio em partes com 6 MB
class Quiet(WSGIRequestHandler):
    def log(self, *a):
        pass
srv = make_server("127.0.0.1", 0, app, threaded=True, request_handler=Quiet)
threading.Thread(target=srv.serve_forever, daemon=True).start()
base = f"http://127.0.0.1:{srv.server_port}"
big = "/tmp/bh_grande.bin"
Path(big).write_bytes(os.urandom(6 * 1024 * 1024))     # maior que o limite de 4,5 MB
errors = []
with sync_playwright() as p:
    br = p.chromium.launch()
    pg = br.new_page()
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.on("console", lambda m: m.type == "error" and errors.append(m.text))
    pg.on("request", lambda r: r.url.startswith(base) and len(r.post_data_buffer or b"") > 4_500_000 and errors.append("corpo grande no servidor"))
    pg.goto(base + "/criar-conta"); pg.click("button:has-text('GERAR MINHA IDENTIDADE')")
    email, pw = pg.get_attribute("#cred", "data-email"), pg.get_attribute("#cred", "data-password")
    pg.check("[data-unlock]"); pg.click("#go")
    pg.fill("[name=name]", "Teste Nuvem"); pg.check("[name=accept]"); pg.click("button:has-text('Ficar com esse nome')")
    pg.set_input_files("[name=banner]", str(Path(__file__).resolve().parents[1] / "bytehub/static/logo.png"))
    pg.click("button:has-text('Salvar perfil')"); pg.wait_for_selector(".flash:has-text('Perfil salvo')")
    pg.goto(base + "/publicar/novo"); pg.fill("[name=password]", pw); pg.click("button:has-text('CONFIRMAR')")
    pg.fill("[name=name]", "Arquivo Grande"); pg.fill("[name=short_desc]", "teste")
    pg.select_option("[name=visibility]", "public"); pg.set_input_files("[name=files]", big)
    pg.click("button:has-text('PUBLICAR PROJETO')"); pg.wait_for_selector(".flash:has-text('Projeto publicado')", timeout=60000)
    link = pg.url
    assert "aguardando revisão" in pg.goto(link + "?aba=arquivos").text()
    with app.app_context():
        from bytehub import db
        import hashlib
        assert db.val("SELECT sha256 FROM files") == hashlib.sha256(Path(big).read_bytes()).hexdigest(), "hash do navegador"
        db.run("UPDATE files SET scan='clean'")          # aprovação da moderação
    pg.context.clear_cookies()                            # "outro aparelho"
    pg.goto(base + "/entrar"); pg.fill("[name=email]", email); pg.fill("[name=password]", pw); pg.click("button:has-text('ENTRAR')")
    pg.goto(base + "/perfil"); assert "Teste Nuvem" in pg.content() and pg.locator(".banner img").count() == 1
    pg.goto(link + "?aba=arquivos")
    href = pg.get_attribute("a:has-text('Baixar')>>nth=-1", "href")
    br.close()
r = requests.get(base + href, headers={"User-Agent": "Mozilla/5.0"}, allow_redirects=False)
assert r.status_code == 302
assert requests.get(r.headers["Location"]).content == Path(big).read_bytes()
assert not [k for k in fakes.OBJECTS if "/tmp/" in k], "temporários não apagados"
assert not errors, errors
print("MODO VERCEL: TODOS OS TESTES PASSARAM")
srv.shutdown()
