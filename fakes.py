"""Imitações locais do Turso e do armazenamento S3, só para testes."""
import base64, json, sqlite3, secrets, sys, tempfile, threading
from pathlib import Path
from urllib.parse import urlsplit, parse_qs, unquote
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

DB = tempfile.mktemp()
STREAMS, OBJECTS = {}, {}
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bytehub.db import _enc, _dec
from bytehub.storage import presign

class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def reply(self, code, body=b""):
        self.send_response(code)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET,PUT")
        self.send_header("Access-Control-Allow-Headers", "*")
        self.send_header("Access-Control-Expose-Headers", "ETag")
        if self.command == "PUT":
            self.send_header("ETag", '"parte"')
        self.end_headers()
        self.wfile.write(body)

    def signed(self):
        u = urlsplit(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query, keep_blank_values=True).items()}
        sig = q.pop("X-Amz-Signature", "")
        extra = {k: v for k, v in q.items() if not k.startswith("X-Amz-")}
        good = presign(self.command, f"http://{self.headers['Host']}{u.path}", "id", "segredo", "auto",
                       int(q.get("X-Amz-Expires", 0)), extra, q.get("X-Amz-Date"))
        self.q = q
        return good.endswith("=" + sig), unquote(u.path)

    def do_OPTIONS(self):
        self.reply(204)

    def do_PUT(self):
        ok, key = self.signed()
        data = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        if ok:
            OBJECTS[key + ("#%05d" % int(self.q["partNumber"]) if "partNumber" in self.q else "")] = data
        self.reply(200 if ok else 403)

    def do_GET(self):
        ok, key = self.signed()
        self.reply(200 if ok and key in OBJECTS else 404, OBJECTS.get(key, b"") if ok else b"")

    def do_HEAD(self):
        ok, key = self.signed()
        self.send_response(200 if ok and key in OBJECTS else 404)
        self.send_header("Content-Length", str(len(OBJECTS.get(key, b""))))
        self.end_headers()

    def do_DELETE(self):
        ok, key = self.signed()
        if ok:
            OBJECTS.pop(key, None)
        self.reply(204 if ok else 403)

    def do_POST(self):
        if "/v2/pipeline" not in self.path:
            ok, key = self.signed()
            self.rfile.read(int(self.headers.get("Content-Length", 0)))
            if ok and "uploadId" in self.q:
                OBJECTS[key] = b"".join(OBJECTS.pop(k) for k in sorted(OBJECTS) if k.startswith(key + "#"))
            return self.reply(200 if ok else 403, b"<R><UploadId>abc</UploadId></R>")
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        conn = STREAMS.pop(body.get("baton"), None) or sqlite3.connect(DB, timeout=10, isolation_level=None, check_same_thread=False)
        results, closed = [], False
        for r in body["requests"]:
            try:
                if r["type"] == "close":
                    conn.close(); closed = True
                    results.append({"type": "ok", "response": {"type": "close"}})
                elif r["type"] == "sequence":
                    conn.executescript(r["sql"])
                    results.append({"type": "ok", "response": {"type": "sequence"}})
                else:
                    st = r["stmt"]
                    cur = conn.execute(st["sql"], [_dec(a) for a in st["args"]])
                    rows = cur.fetchall()
                    results.append({"type": "ok", "response": {"type": "execute", "result": {
                        "cols": [{"name": d[0]} for d in cur.description or []],
                        "rows": [[_enc(v) for v in row] for row in rows],
                        "affected_row_count": max(cur.rowcount, 0), "last_insert_rowid": str(cur.lastrowid or 0)}}})
            except sqlite3.Error as e:
                results.append({"type": "error", "error": {"message": str(e)}})
        baton = None
        if not closed:
            baton = secrets.token_hex(8)
            STREAMS[baton] = conn
        self.reply(200, json.dumps({"baton": baton, "base_url": None, "results": results}).encode())

def serve():
    s = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{s.server_port}"
