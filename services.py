"""Regras de negócio: identidade, nomes, créditos, notificações, imagens e arquivos."""
import hashlib, os, re, secrets, shutil, subprocess, tempfile, unicodedata, zipfile
from pathlib import Path
from flask import abort, current_app, g, request
from itsdangerous import URLSafeTimedSerializer, BadSignature
from werkzeug.datastructures import FileStorage
from PIL import Image, ImageOps
from . import db, storage
from .security import now, ip_hash

CATEGORIES = ["Aplicativos", "Jogos", "Ferramentas", "Mods", "Minecraft", "Desenvolvimento",
              "Utilitários", "Personalização", "Arquivos", "Outros"]
SYSTEMS = ["Windows", "Linux", "macOS", "Android", "iOS", "Web", "Qualquer"]
CREDITS_PER_DOWNLOAD = 2
NAME_CHANGE_COST = 15
BANNER_SIZE = (2560, 1440)

# ---------- envios ----------
def upload_signer():
    return URLSafeTimedSerializer(current_app.secret_key, salt="upload")

class BigUpload:
    """Arquivo gigante que já está no armazenamento e não passa pelo servidor."""
    def __init__(self, d):
        self.filename, self.key, self.size, self.sha = d["n"], d["k"], d["size"], d["sha"]

def check_quota(extra):
    quota = current_app.config["QUOTA_GB"] << 30
    if quota:
        used = db.val("SELECT COALESCE(SUM(f.size),0) FROM files f JOIN versions v ON v.id=f.version_id "
                      "JOIN projects p ON p.id=v.project_id WHERE p.owner_id=?", g.user["id"])
        if used + extra > quota:
            abort(400, f"BH:Limite de armazenamento da conta: {current_app.config['QUOTA_GB']} GB.")

def uploads(field):
    """Arquivos do formulário + os que o navegador enviou direto ao armazenamento."""
    out = [f for f in request.files.getlist(field) if f.filename]
    tokens = request.form.getlist("direct_" + field)
    if len(tokens) > 20:
        abort(400, "BH:Envie no máximo 20 arquivos por vez.")
    budget = min(current_app.config["MAX_CONTENT_LENGTH"], (current_app.config["BIG_MB"] + 1) << 20)
    for token in tokens:
        try:
            d = upload_signer().loads(token, max_age=7 * 86400)
        except BadSignature:
            abort(400, "BH:O envio expirou. Tente novamente.")
        if d["u"] != g.user["id"]:
            abort(403)
        if "sha" in d:
            if field not in ("files", "file"):
                abort(400, "BH:Imagem grande demais.")
            out.append(BigUpload(d))
            continue
        st = storage.backend()
        tmp = tempfile.TemporaryFile()
        try:
            st.fetch(d["k"], tmp, budget)
        finally:
            st.delete(d["k"])
        budget -= tmp.tell()
        tmp.seek(0)
        out.append(FileStorage(stream=tmp, filename=d["n"]))
    return out

def upload_one(field):
    return next(iter(uploads(field)), None)

# ---------- identidade ----------
def new_email():
    """Ex.: byte_hub.4821@hub.com — letras, números, 2+ símbolos; nunca reutilizado."""
    stems = [("by", "t", "hub"), ("byte", "hub"), ("b", "ytehub"), ("hub", "byte"), ("byt", "e", "hub")]
    while True:
        parts = list(secrets.choice(stems)) + [str(secrets.randbelow(900000) + 100)]
        local = parts[0]
        for p in parts[1:]:
            local += secrets.choice("._") + p
        email = f"{local}@hub.com"
        try:
            db.run("INSERT INTO issued_emails VALUES(?)", email)
            return email
        except Exception:
            continue

# ---------- nomes ----------
RESERVED = ["admin", "administrador", "bytehub", "suporte", "oficial", "moderador", "staff", "sistema", "root"]
OFFENSIVE = ["porra", "caralho", "merda", "puta", "buceta", "viado", "arrombado", "cuzao", "foder", "fuck",
             "shit", "bitch", "nigger", "nazi", "hitler", "estupro", "pedofil"]

def normalize(s):
    return "".join(c for c in unicodedata.normalize("NFKD", s.casefold()) if not unicodedata.combining(c))

def name_key(name):
    """Chave que iguala nomes parecidos (João = joao = J0ao)."""
    k = normalize(name).translate(str.maketrans("013457@$!i", "oleastasll"))
    return re.sub(r"[^a-z0-9]", "", k)

def check_name(name, user_id):
    name = " ".join(name.split())
    if not 3 <= len(name) <= 24 or not re.fullmatch(r"[A-Za-zÀ-ÿ0-9 _.\-]+", name):
        return None, "Use de 3 a 24 caracteres: letras, números, espaço, ponto, _ ou -."
    k = name_key(name)
    if len(k) < 3:
        return None, "O nome precisa ter pelo menos 3 letras ou números."
    if any(name_key(r) in k for r in RESERVED):
        return None, "Esse nome é reservado pela plataforma."
    if any(name_key(w) in k for w in OFFENSIVE):
        return None, "Esse nome não é permitido."
    owner = db.val("SELECT user_id FROM reserved_names WHERE name_key=?", k)
    if owner and owner != user_id:
        return None, "Esse nome já existe ou é parecido demais com o de outra pessoa."
    return name, None

def set_name(user, name, paid):
    with db.tx():
        name, err = check_name(name, user["id"])
        if err:
            return err
        cur = db.val("SELECT display_name FROM users WHERE id=?", user["id"])
        if cur and not paid:
            return "Seu nome é permanente. A troca custa 15 créditos."
        if name == cur:
            return "Esse já é o seu nome."
        if cur:
            if balance(user["id"]) < NAME_CHANGE_COST:
                return f"Você precisa de {NAME_CHANGE_COST} Byte Credits para trocar de nome."
            db.run("INSERT INTO ledger(user_id,amount,kind,note,ts) VALUES(?,?,?,?,?)",
                   user["id"], -NAME_CHANGE_COST, "troca de nome", f"{cur} → {name}", now())
        db.run("INSERT OR IGNORE INTO reserved_names VALUES(?,?)", name_key(name), user["id"])
        db.run("UPDATE users SET display_name=?, name_key=? WHERE id=?", name, name_key(name), user["id"])
    return None

# ---------- créditos e notificações ----------
def balance(uid):
    return db.val("SELECT COALESCE(SUM(amount),0) FROM ledger WHERE user_id=?", uid)

def notify(uid, kind, text, url=""):
    db.run("INSERT INTO notifications(user_id,kind,text,url,ts) VALUES(?,?,?,?,?)", uid, kind, text[:300], url, now())

BOTS = re.compile(r"bot|crawl|spider|curl|wget|python|scrapy|headless|httpclient", re.I)

def register_download(p, file_id, user, agent):
    """Conta 1 download por pessoa/rede; o dono nunca gera créditos para si."""
    ip = ip_hash()
    uid = user["id"] if user else None
    with db.tx():
        own = uid == p["owner_id"] or db.val("SELECT 1 FROM user_ips WHERE user_id=? AND ip_hash=?", p["owner_id"], ip)
        repeated = db.val("SELECT 1 FROM downloads WHERE project_id=? AND counted=1 AND (ip_hash=? OR user_id=?)",
                          p["id"], ip, uid if uid else -1)
        public = p["visibility"] == "public"
        counted = int(bool(public and not own and not repeated and agent and not BOTS.search(agent)))
        day = now() - 86400
        flood = db.val("SELECT COUNT(*) FROM downloads WHERE ip_hash=? AND counted=1 AND ts>?", ip, day) >= 30
        farm = db.val("SELECT COUNT(*) FROM downloads d JOIN projects x ON x.id=d.project_id "
                      "WHERE d.ip_hash=? AND d.credited=1 AND d.ts>? AND x.owner_id=?", ip, day, p["owner_id"]) >= 5
        if counted and flood:
            counted = 0
            db.run("INSERT INTO suspicious(kind,detail,ts) VALUES(?,?,?)", "downloads em massa", p["code"], now())
        credited = int(counted and not farm)
        db.run("INSERT INTO downloads(project_id,file_id,user_id,ip_hash,counted,credited,ts) VALUES(?,?,?,?,?,?,?)",
               p["id"], file_id, uid, ip, counted, credited, now())
        if counted:
            db.run("UPDATE projects SET downloads=downloads+1 WHERE id=?", p["id"])
            url = f"/p/{p['code']}"
            notify(p["owner_id"], "download", f"Alguém baixou {p['name']}.", url)
        if credited:
            db.run("INSERT INTO ledger(user_id,amount,kind,project_id,note,ts) VALUES(?,?,?,?,?,?)",
                   p["owner_id"], CREDITS_PER_DOWNLOAD, "download", p["id"], p["name"], now())
            notify(p["owner_id"], "credits", f"Você ganhou {CREDITS_PER_DOWNLOAD} Byte Credits com {p['name']}.", "/carteira")

# ---------- imagens ----------
def save_image(fs, prefix, size, crop=True):
    """Valida e reencoda a imagem (remove metadados e conteúdo escondido)."""
    try:
        im = Image.open(fs.stream)
        if im.width * im.height > 40_000_000:
            abort(400, "BH:Imagem grande demais (máximo de 40 megapixels).")
        im = ImageOps.exif_transpose(im).convert("RGBA")
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError):
        abort(400, "BH:Essa imagem não pôde ser lida. Use PNG, JPG ou WEBP.")
    if crop:
        im = ImageOps.fit(im, size, Image.LANCZOS)
    else:
        im.thumbnail(size, Image.LANCZOS)
    fd, tmp = tempfile.mkstemp(suffix=".webp")
    os.close(fd)
    im.save(tmp, "WEBP", quality=86)
    key = storage.new_key(prefix, ".webp")
    storage.backend().put(tmp, key)
    return key

# ---------- arquivos enviados (nunca são executados) ----------
EXEC_EXT = {".exe", ".msi", ".dll", ".apk", ".jar", ".bat", ".cmd", ".com", ".scr", ".ps1", ".vbs", ".sh",
            ".appimage", ".deb", ".rpm", ".dmg", ".pkg", ".lnk", ".hta", ".jse", ".wsf", ".reg"}
EICAR = b"EICAR-STANDARD-ANTIVIRUS-TEST-FILE"

def clean_filename(n):
    n = os.path.basename((n or "").replace("\\", "/"))
    n = re.sub(r'[\x00-\x1f<>:"/\\|?*\u202a-\u202e\u2066-\u2069]', "_", n).strip(" .")
    return n[-120:] or "arquivo"

def scan(path, name, sha):
    """Retorna (situação, observação): clean | pending | blocked."""
    if db.val("SELECT 1 FROM blocked_hashes WHERE sha256=?", sha):
        return "blocked", "Arquivo está na lista de bloqueio."
    with open(path, "rb") as f:
        head = f.read(1 << 20)
    if EICAR in head:
        return "blocked", "Assinatura de teste de vírus detectada."
    ext = Path(name).suffix.lower()
    executable = ext in EXEC_EXT or head[:2] == b"MZ" or head[:4] == b"\x7fELF"
    opaque = ext in {".rar", ".7z", ".iso"}
    if zipfile.is_zipfile(path):
        try:
            with zipfile.ZipFile(path) as z:
                infos = z.infolist()
                total = sum(i.file_size for i in infos)
                if len(infos) > 50000 or total > 4 << 30 or (total > 100 << 20 and total > 200 * os.path.getsize(path)):
                    return "blocked", "Compactado suspeito (bomba de compressão)."
                for i in infos:
                    e = Path(i.filename).suffix.lower()
                    if e in EXEC_EXT:
                        executable = True
                    if e in {".zip", ".rar", ".7z"}:
                        opaque = True
                    if i.flag_bits & 1:
                        opaque = True
                    elif i.file_size < 5 << 20 and EICAR in z.read(i):
                        return "blocked", "Assinatura de teste de vírus dentro do compactado."
        except (zipfile.BadZipFile, RuntimeError, NotImplementedError, OSError):
            opaque = True
    av = shutil.which("clamdscan") or shutil.which("clamscan")
    if av:
        try:
            args = [av, "--no-summary"] + (["--fdpass"] if av.endswith("clamdscan") else []) + [str(path)]
            code = subprocess.run(args, capture_output=True, timeout=600).returncode
            if code == 1:
                return "blocked", "O antivírus encontrou uma ameaça."
            if code == 0:
                return "clean", "Verificado pelo ClamAV."
        except (OSError, subprocess.TimeoutExpired):
            pass
    if (executable or opaque) and current_app.config["REQUIRE_SCAN"]:
        return "pending", "Aguardando revisão da moderação (executável ou compactado sem antivírus)."
    return "clean", "Passou nas verificações básicas (sem antivírus instalado)."

def store_big(fs, version_id):
    """Grande demais para verificar no servidor: fica em análise se a verificação for exigida."""
    st, name = storage.backend(), clean_filename(fs.filename)
    size = st.size(fs.key)
    if size is None or db.val("SELECT 1 FROM files WHERE key=?", fs.key):
        abort(400, "BH:Esse envio não está mais disponível. Selecione o arquivo novamente.")
    check_quota(size)
    if db.val("SELECT 1 FROM blocked_hashes WHERE sha256=?", fs.sha):
        st.delete(fs.key)
        abort(400, f"BH:{name}: arquivo está na lista de bloqueio.")
    status, note = "clean", "Arquivo grande: não passou por verificação de vírus."
    if current_app.config["REQUIRE_SCAN"]:
        status, note = "pending", "Arquivo grande, aguardando revisão da moderação."
    return db.run("INSERT INTO files(version_id,name,key,size,sha256,scan,scan_note,created_at) VALUES(?,?,?,?,?,?,?,?)",
                  version_id, name, fs.key, size, fs.sha, status, note, now())

def store_upload(fs, version_id):
    if isinstance(fs, BigUpload):
        return store_big(fs, version_id)
    name = clean_filename(fs.filename)
    fd, tmp = tempfile.mkstemp()
    os.close(fd)
    fs.save(tmp)
    h = hashlib.sha256()
    with open(tmp, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    sha, size = h.hexdigest(), os.path.getsize(tmp)
    check_quota(size)
    status, note = scan(tmp, name, sha)
    if status == "blocked":
        os.unlink(tmp)
        db.run("INSERT INTO suspicious(kind,detail,ts) VALUES(?,?,?)", "arquivo bloqueado", f"{name}: {note} {sha}", now())
        abort(400, f"BH:{name}: {note}")
    key = storage.new_key("files")
    storage.backend().put(tmp, key)
    return db.run("INSERT INTO files(version_id,name,key,size,sha256,scan,scan_note,created_at) VALUES(?,?,?,?,?,?,?,?)",
                  version_id, name, key, size, sha, status, note, now())

# ---------- projetos ----------
def can_view(p, user):
    if not p:
        return False
    if user and (user["is_admin"] or user["id"] == p["owner_id"]):
        return p["status"] != "removed"
    if p["status"] != "active" or db.val("SELECT status FROM users WHERE id=?", p["owner_id"]) != "active":
        return False
    if p["visibility"] == "public":
        return True
    return bool(user and db.val("SELECT 1 FROM project_access WHERE project_id=? AND user_id=?", p["id"], user["id"]))

PUBLIC = "p.visibility='public' AND p.status='active' AND u.status='active'"

def list_projects(where="1", args=(), order="p.created_at DESC", limit=8, offset=0):
    """Só projetos públicos. `where` e `order` vêm sempre do código, nunca do usuário."""
    return db.q(f"""SELECT p.*, u.display_name author,
      (SELECT version FROM versions v WHERE v.project_id=p.id ORDER BY v.id DESC LIMIT 1) version,
      (SELECT COALESCE(SUM(size),0) FROM files f WHERE f.version_id=(SELECT MAX(id) FROM versions WHERE project_id=p.id)) size
      FROM projects p JOIN users u ON u.id=p.owner_id WHERE {PUBLIC} AND ({where})
      ORDER BY {order} LIMIT ? OFFSET ?""", *args, limit, offset)

def reindex(pid):
    p = db.one("SELECT * FROM projects WHERE id=?", pid)
    text = " ".join(str(p[k] or "") for k in ("name", "short_desc", "tags", "category", "os", "description", "code"))
    db.run("UPDATE projects SET search=? WHERE id=?", normalize(text), pid)

def purge_project(p):
    st = storage.backend()
    for r in db.q("SELECT f.key FROM files f JOIN versions v ON v.id=f.version_id WHERE v.project_id=?", p["id"]):
        st.delete(r["key"])
    for r in db.q("SELECT key FROM screenshots WHERE project_id=?", p["id"]):
        st.delete(r["key"])
    if p["icon"]:
        st.delete(p["icon"])
    with db.tx():
        db.run("DELETE FROM files WHERE version_id IN (SELECT id FROM versions WHERE project_id=?)", p["id"])
        for t in ("versions", "screenshots", "project_access", "transfers", "project_follows", "reviews", "comments"):
            db.run(f"DELETE FROM {t} WHERE project_id=?", p["id"])
        # mantém a linha (histórico de créditos), sem conteúdo
        db.run("UPDATE projects SET status='removed', icon=NULL, readme='', description='', search='' WHERE id=?", p["id"])
