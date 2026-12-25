"""python manage.py admin EMAIL | backup"""
import sqlite3, sys, time, zipfile
from pathlib import Path
from bytehub import create_app, db

app = create_app()
data = Path(app.config["DATA_DIR"])

with app.app_context():
    if sys.argv[1:2] == ["admin"] and len(sys.argv) == 3:
        n = db.get().execute("UPDATE users SET is_admin=1 WHERE email=?", (sys.argv[2].strip().lower(),)).rowcount
        print("Administrador definido." if n else "Conta não encontrada.")
    elif sys.argv[1:] == ["backup"]:
        copy = data / "backup.db"
        dest = sqlite3.connect(copy); db.get().backup(dest); dest.close()
        out = f"bytehub-backup-{time.strftime('%Y%m%d-%H%M')}.zip"
        with zipfile.ZipFile(out, "w") as z:
            z.write(copy, "bytehub.db")
            z.write(data / "secret.key", "secret.key")
            for f in (data / "files").rglob("*"):
                if f.is_file():
                    z.write(f, f.relative_to(data))
        copy.unlink()
        print("Backup salvo em", out, "(guarde em local seguro)")
    else:
        print(__doc__)
