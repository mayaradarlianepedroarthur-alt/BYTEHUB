"""Armazenamento de arquivos: disco local ou serviço de objetos compatível com S3."""
import hashlib, hmac, os, shutil, secrets, tempfile, time
from urllib.parse import quote, urlsplit
import requests
from xml.etree import ElementTree
from xml.sax.saxutils import escape
from pathlib import Path
from flask import current_app, send_file, redirect, abort

class Local:
    def __init__(self):
        self.root = Path(current_app.config["DATA_DIR"]) / "files"
        self.root.mkdir(exist_ok=True)

    def path(self, key):
        p = (self.root / key).resolve()
        if self.root.resolve() not in p.parents:
            raise ValueError("chave inválida")
        return p

    def put(self, tmp, key):
        p = self.path(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(tmp, p)

    def delete(self, key):
        self.path(key).unlink(missing_ok=True)

    def send(self, key, **kw):
        return send_file(self.path(key), conditional=True, **kw)

    def open(self, key):
        return open(self.path(key), "rb")

def presign(method, url, key_id, secret, region, expires, query=None, when=None):
    """URL temporária assinada (AWS Signature V4)."""
    u = urlsplit(url)
    when = when or time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    scope = f"{when[:8]}/{region}/s3/aws4_request"
    params = {**(query or {}), "X-Amz-Algorithm": "AWS4-HMAC-SHA256", "X-Amz-Credential": f"{key_id}/{scope}",
              "X-Amz-Date": when, "X-Amz-Expires": str(expires), "X-Amz-SignedHeaders": "host"}
    enc = lambda v: quote(str(v), safe="-_.~")
    qs = "&".join(f"{enc(k)}={enc(v)}" for k, v in sorted(params.items()))
    canonical = "\n".join([method, u.path or "/", qs, f"host:{u.netloc}\n", "host", "UNSIGNED-PAYLOAD"])
    to_sign = "\n".join(["AWS4-HMAC-SHA256", when, scope, hashlib.sha256(canonical.encode()).hexdigest()])
    k = ("AWS4" + secret).encode()
    for part in (when[:8], region, "s3", "aws4_request"):
        k = hmac.new(k, part.encode(), "sha256").digest()
    sig = hmac.new(k, to_sign.encode(), "sha256").hexdigest()
    return f"{u.scheme}://{u.netloc}{u.path}?{qs}&X-Amz-Signature={sig}"

class S3:
    """Cloudflare R2, AWS S3 ou outro serviço compatível."""
    def url(self, method, key, expires=600, query=None):
        c = current_app.config
        return presign(method, f"{c['S3_ENDPOINT'].rstrip('/')}/{c['S3_BUCKET']}/{quote(key)}",
                       c["S3_KEY_ID"], c["S3_SECRET"], c["S3_REGION"], expires, query)

    def put(self, tmp, key):
        with open(tmp, "rb") as f:
            data = f if os.path.getsize(tmp) else b""
            requests.put(self.url("PUT", key), data=data, timeout=280).raise_for_status()
        os.unlink(tmp)

    def delete(self, key):
        requests.delete(self.url("DELETE", key), timeout=30).raise_for_status()

    def send(self, key, as_attachment=False, download_name=None, mimetype=None, **kw):
        q = {}
        if mimetype:
            q["response-content-type"] = mimetype
        if as_attachment:
            q["response-content-disposition"] = f"attachment; filename*=UTF-8''{quote(download_name or 'arquivo', safe='')}"
        return redirect(self.url("GET", key, 86400 if as_attachment else 300, q))

    # ----- envio em partes (arquivos gigantes) -----
    def start_multipart(self, key):
        r = requests.post(self.url("POST", key, query={"uploads": ""}), timeout=60)
        r.raise_for_status()
        return next(e.text for e in ElementTree.fromstring(r.content).iter() if e.tag.endswith("UploadId"))

    def part_url(self, key, upload_id, number):
        return self.url("PUT", key, 86400, {"partNumber": number, "uploadId": upload_id})

    def finish_multipart(self, key, upload_id, etags):
        xml = "".join(f"<Part><PartNumber>{i}</PartNumber><ETag>{escape(t)}</ETag></Part>" for i, t in enumerate(etags, 1))
        r = requests.post(self.url("POST", key, query={"uploadId": upload_id}),
                          data=f"<CompleteMultipartUpload>{xml}</CompleteMultipartUpload>".encode(), timeout=280)
        r.raise_for_status()
        if b"<Error>" in r.content:
            raise OSError("o armazenamento não concluiu o envio")

    def size(self, key):
        r = requests.head(self.url("HEAD", key), timeout=30)
        return int(r.headers["Content-Length"]) if r.status_code == 200 else None

    def head_bytes(self, key):
        r = requests.get(self.url("GET", key), headers={"Range": "bytes=0-3"}, timeout=30)
        r.raise_for_status()
        return r.content[:4]

    def fetch(self, key, out, limit=None):
        total = 0
        with requests.get(self.url("GET", key), stream=True, timeout=280) as r:
            r.raise_for_status()
            for chunk in r.iter_content(1 << 20):
                total += len(chunk)
                if limit and total > limit:
                    abort(413)
                out.write(chunk)

    def open(self, key):
        f = tempfile.SpooledTemporaryFile(max_size=20 << 20)
        self.fetch(key, f)
        f.seek(0)
        return f

def backend():
    return S3() if current_app.config["STORAGE"] == "s3" else Local()

def new_key(prefix, ext=""):
    n = secrets.token_hex(20)
    return f"{prefix}/{n[:2]}/{n}{ext}"
