"""Teste de ponta a ponta: python tests/test_flows.py"""
import io, re, sys, tempfile, zipfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PIL import Image
from bytehub import create_app, db

app = create_app({"DATA_DIR": tempfile.mkdtemp(), "REQUIRE_SCAN": True})
UA = "Mozilla/5.0 (Windows NT 10.0) Teste"

class User:
    def __init__(self, ip, agent=UA):
        self.c = app.test_client()
        self.kw = {"environ_base": {"REMOTE_ADDR": ip, "HTTP_USER_AGENT": agent}}
    def get(self, url, **k):
        return self.c.get(url, **self.kw, **k)
    def post(self, url, data=None, **k):
        self.get("/entrar")
        with self.c.session_transaction(**self.kw) as s:
            token = s.get("csrf")
        if not token:
            self.get("/criar-conta")
            with self.c.session_transaction(**self.kw) as s:
                token = s.get("csrf")
        return self.c.post(url, data={**(data or {}), "csrf": token}, **self.kw, **k)
    def signup(self, name):
        html = self.post("/criar-conta").text
        self.email, self.pw = re.findall(r'data-email="([^"]+)" data-password="([^"]+)"', html)[0]
        self.pw = self.pw.replace("&amp;", "&")
        r = self.post("/escolher-nome", {"name": name, "accept": "1"})
        assert r.status_code == 302, r.text
    def login(self, other):
        return self.post("/entrar", {"email": other.email, "password": other.pw})
    def sudo(self):
        assert self.post("/confirmar", {"password": self.pw}).status_code == 302

def q(sql, *a):
    with app.app_context():
        return db.val(sql, *a)

def png(w, h):
    b = io.BytesIO(); Image.new("RGB", (w, h), (20, 200, 30)).save(b, "PNG"); b.seek(0); return b

def zipped(files):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for n, c in files.items():
            z.writestr(n, c)
    b.seek(0); return b

def project(**extra):
    return {"name": "Jogo Teste", "short_desc": "um jogo", "category": "Jogos", "tags": "pulo, retro", "os": "Windows",
            "readme": "# Oi\n<script>alert(1)</script>\n[x](javascript:alert(1))", "visibility": "public",
            "show_code": "on", "show_old": "on", "version": "1.0", "changelog": "inicio", **extra}

# contas
ana, bia = User("10.0.0.1"), User("10.0.0.2")
ana.signup("Ana Dev"); bia.signup("Bia Gamer")
local = ana.email.split("@")[0]
assert ana.email.endswith("@hub.com") and sum(c in "._-" for c in local) >= 2 and re.search(r"\d", local)
assert len(ana.pw) >= 12 and ana.pw not in (q("SELECT pw_hash FROM users WHERE email=?", ana.email))
clone = User("10.0.0.9"); clone.post("/criar-conta")
assert "parecido" in clone.post("/escolher-nome", {"name": "An4 D3v", "accept": "1"}).text

# perfil com banner 2560x1440 e persistência em outro aparelho
assert ana.post("/configuracoes/perfil", {"bio": "Faço jogos", "banner": (png(3000, 3000), "b.png"), "avatar": (png(300, 200), "a.png")}).status_code == 302
with app.app_context():
    banner = db.val("SELECT banner FROM users WHERE email=?", ana.email)
assert Image.open(Path(app.config["DATA_DIR"]) / "files" / banner).size == (2560, 1440)
phone = User("10.0.0.3", "Mozilla/5.0 (Android) Celular")
assert ana.post("/sair").status_code == 302
assert phone.login(ana).status_code == 302
assert "Faço jogos" in phone.get("/perfil", follow_redirects=True).text

# publicar (exige senha)
ana.login(ana)
assert "/confirmar" in ana.get("/publicar/novo").location
ana.sudo()
r = ana.post("/publicar/novo", project(files=(zipped({"src/main.py": "print('oi')"}), "jogo.zip"), icon=(png(64, 64), "i.png"), shots=(png(800, 600), "s.png")))
assert r.status_code == 302, r.text
url = r.location
code = url.rsplit("/", 1)[1]
page = bia.get(url).text
assert "<script>alert" not in page and "javascript:" not in page
assert "src/main.py" in bia.get(url + "?aba=codigo").text

def link(user, u=url):
    return re.findall(r'href="(/baixar/[^"]+)"', user.get(u + "?aba=arquivos").text)[0]

# créditos: dono não ganha, outra pessoa vale 2 uma única vez, robô não conta
assert ana.get(link(ana)).status_code == 200 and q("SELECT COUNT(*) FROM ledger") == 0
assert bia.get(link(bia)).status_code == 200
bia.get(link(bia))
assert q("SELECT SUM(amount) FROM ledger") == 2 and q("SELECT downloads FROM projects WHERE code=?", code) == 1
User("10.0.0.50", "python-requests/2").get(link(bia))
assert q("SELECT SUM(amount) FROM ledger") == 2

# avaliação e comentário
bia.post(f"/p/{code}/avaliar", {"stars": "5", "body": "ótimo"})
bia.post(f"/p/{code}/comentar", {"body": "legal"})
bia.post(f"/p/{code}/seguir")
ana.post(f"/p/{code}/avaliar", {"stars": "5"})
assert q("SELECT COUNT(*) FROM reviews") == 1

# atualização, histórico, API
r = ana.post(f"/publicar/{code}/atualizar", {"version": "2.0", "changelog": "novo", "files": (zipped({"a.txt": "v2"}), "v2.zip")})
assert r.status_code == 302, r.text
api = bia.get(f"/api/v1/projects/{code}/latest?current=1.0").json
assert api["update_available"] and api["version"] == "2.0" and len(api["files"][0]["sha256"]) == 64
assert len(bia.get(f"/api/v1/projects/{code}/releases").json["releases"]) == 2
assert q("SELECT COUNT(*) FROM notifications WHERE kind='version'") == 1

# executável fica em análise; vírus de teste é bloqueado
r = ana.post("/publicar/novo", project(name="Prog", files=(io.BytesIO(b"MZ....."), "p.exe")))
exe = r.location.rsplit("/", 1)[1]
assert bia.get(f"/api/v1/projects/{exe}/latest").json["files"] == []
n = q("SELECT COUNT(*) FROM projects")
r = ana.post("/publicar/novo", project(name="Virus", files=(io.BytesIO(b"x EICAR-STANDARD-ANTIVIRUS-TEST-FILE"), "v.txt")))
assert r.status_code == 400 and q("SELECT COUNT(*) FROM projects") == n

# privado: some da busca, da página, da API e das imagens
icon = q("SELECT icon FROM projects WHERE code=?", code)
ana.post(f"/publicar/{code}", project(visibility="private"))
assert bia.get(url).status_code == 404 and bia.get(f"/api/v1/projects/{code}/latest").status_code == 404
assert bia.get("/midia/" + icon).status_code == 404 and code not in bia.get("/explorar?q=jogo").text
ana.post(f"/publicar/{code}/acesso", {"name": "Bia Gamer"})
assert bia.get(url).status_code == 200
ana.post(f"/publicar/{code}", project())

# busca e filtros
for o in ("populares", "baixados", "recentes", "atualizados", "menor", "maior"):
    assert code in bia.get(f"/explorar?q=ana&ordem={o}&categoria=Jogos&sistema=Windows").text

# troca de nome paga
assert "precisa de 15" in ana.post("/configuracoes/nome", {"name": "Ana Nova", "accept": "1"}, follow_redirects=True).text
with app.app_context():
    db.run("INSERT INTO ledger(user_id,amount,kind,ts) VALUES((SELECT id FROM users WHERE email=?),20,'teste',0)", ana.email)
ana.post("/configuracoes/nome", {"name": "Ana Nova", "accept": "1"})
assert q("SELECT display_name FROM users WHERE email=?", ana.email) == "Ana Nova"

# administração
boss = User("10.0.0.7"); boss.signup("Chefe")
assert boss.get("/admin").status_code == 404
with app.app_context():
    db.run("UPDATE users SET is_admin=1 WHERE email=?", boss.email)
boss.sudo()
assert "p.exe" in boss.get("/admin").text
fid = q("SELECT id FROM files WHERE name='p.exe'")
boss.post("/admin/acao", {"action": "approve", "id": fid})
assert len(bia.get(f"/api/v1/projects/{exe}/latest").json["files"]) == 1
for a in ("integrity", "announce"):
    assert boss.post("/admin/acao", {"action": a, "text": "olá"}).status_code == 302

# transferência, exclusão e todas as páginas
bia.sudo()
ana.post(f"/publicar/{code}/transferir", {"name": "Bia Gamer", "password": ana.pw})
bia.post(f"/transferencia/{code}", {"answer": "accept"})
assert bia.get(f"/publicar/{code}").status_code == 200
bia.post(f"/publicar/{code}/excluir", {"password": bia.pw})
assert bia.get(url).status_code == 404
for u in ["/", "/explorar", "/desenvolvedores", "/tutorial", "/carteira", "/notificacoes", "/configuracoes",
          "/publicar", "/publicar/novo", "/perdi-minhas-credenciais", "/u/1?lista=seguidores"] + [f"/tutorial/{i}" for i in range(1, 21)]:
    assert ana.get(u).status_code == 200, u

# força bruta e CSRF
x = User("10.0.0.8")
for _ in range(5):
    x.post("/entrar", {"email": bia.email, "password": "errada"})
assert x.login(bia).status_code == 200
assert x.c.post("/criar-conta", **x.kw).status_code == 400
print("TODOS OS TESTES PASSARAM")
