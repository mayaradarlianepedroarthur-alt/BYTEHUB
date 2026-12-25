"""Atualizador opcional da BYTEHUB (copie para dentro do seu programa). Nunca instala nada sozinho.

    from bytehub_updater import check, download
    info = check("https://seu-site", "BH-1234ABCD", "1.0")
    if info and input(f"Baixar a versão {info['version']}? (s/n) ") == "s":
        download(info, "atualizacoes")
"""
import hashlib, json, os, urllib.parse, urllib.request

def _open(url):
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "BytehubUpdater/1.0"}), timeout=30)

def check(server, code, current):
    url = f"{server.rstrip('/')}/api/v1/projects/{code}/latest?current={urllib.parse.quote(current)}"
    with _open(url) as r:
        info = json.load(r)
    return info if info["update_available"] else None

def download(info, folder):
    """Baixa os arquivos e confere o SHA-256. Quem instala é o usuário."""
    os.makedirs(folder, exist_ok=True)
    saved = []
    for f in info["files"]:
        dest = os.path.join(folder, os.path.basename(f["name"].replace("\\", "/")))
        h = hashlib.sha256()
        with _open(f["url"]) as r, open(dest + ".part", "wb") as out:
            while chunk := r.read(1 << 20):
                h.update(chunk)
                out.write(chunk)
        if h.hexdigest() != f["sha256"]:
            os.remove(dest + ".part")
            raise ValueError("Arquivo corrompido ou alterado: " + f["name"])
        os.replace(dest + ".part", dest)
        saved.append(dest)
    return saved
