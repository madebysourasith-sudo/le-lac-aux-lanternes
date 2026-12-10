"""Serve the skating game and its shared record with Python's standard library."""
import argparse
import json
import os
import shutil
import sqlite3
import unicodedata
import uuid
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

PUBLIC_ORIGIN = "https://madebysourasith-sudo.github.io"
RECORD = "SELECT name, cleared FROM runs ORDER BY cleared DESC, updated ASC, rowid ASC LIMIT 1"

TOP_TEN = """SELECT r.name, r.cleared AS level
FROM runs AS r
WHERE r.run = (
    SELECT p.run FROM runs AS p WHERE p.name = r.name
    ORDER BY p.cleared DESC, p.updated ASC LIMIT 1
)
ORDER BY r.cleared DESC, r.updated ASC LIMIT 10"""


def get_record(db):
    row = db.execute(RECORD).fetchone()
    return {"name": row[0], "level": row[1]} if row else None


def submit(db, entry):
    token = str(uuid.UUID(entry["run"]))
    name = unicodedata.normalize("NFC", " ".join(entry["name"].split()))
    level = entry["level"]
    if not 1 <= len(name) <= 24 or any(unicodedata.category(c) in ("Cc", "Cf") for c in name):
        raise ValueError("Invalid name")
    if type(level) is not int or not 1 <= level <= 2147483647:
        raise ValueError("Invalid level")
    # The first run to clear a tied level keeps the record. Repeated requests
    # acknowledge the same clear without changing that order.
    with db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT name, cleared FROM runs WHERE run = ?", (token,)).fetchone()
        cleared = row[1] if row else 0
        if (row and row[0] != name) or level > cleared + 1:
            return 409, {"cleared": cleared}
        if level == cleared + 1:
            stamp = db.execute("SELECT COALESCE(MAX(updated), 0) + 1 FROM runs").fetchone()[0]
            db.execute("""INSERT INTO runs(run,name,cleared,updated) VALUES(?,?,?,?)
                ON CONFLICT(run) DO UPDATE SET cleared=excluded.cleared, updated=excluded.updated""",
                       (token, name, level, stamp))
            cleared = level
        return 200, {"record": get_record(db), "cleared": cleared}


class GameHandler(BaseHTTPRequestHandler):
    def allowed(self):
        origin = self.headers.get("Origin")
        return not origin or origin == PUBLIC_ORIGIN or origin in self.server.allowed_origins

    def reply(self, status, body=None):
        data = json.dumps(body, ensure_ascii=False).encode() if body is not None else b""
        self.send_response(status)
        if self.headers.get("Origin") and self.allowed():
            self.send_header("Access-Control-Allow-Origin", self.headers["Origin"])
        self.send_header("Vary", "Origin")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()
        if data:
            self.wfile.write(data)

    def do_OPTIONS(self):
        self.reply(204 if self.allowed() else 403)

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/api/record":
            if not self.allowed():
                return self.reply(403)
            with closing(sqlite3.connect(self.server.database)) as db:
                if parse_qs(urlsplit(self.path).query).get("top") == ["10"]:
                    leaders = [{"name": name, "level": level} for name, level in db.execute(TOP_TEN)]
                    self.reply(200, {"record": leaders[0] if leaders else None, "leaders": leaders})
                else:
                    self.reply(200, {"record": get_record(db)})
        elif path in ("/", "/index.html"):
            with self.server.game.open("rb") as page:
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(os.fstat(page.fileno()).st_size))
                self.send_header("Cache-Control", "no-cache")
                self.end_headers()
                shutil.copyfileobj(page, self.wfile)
        else:
            self.reply(404)

    def do_POST(self):
        if urlsplit(self.path).path != "/api/record":
            return self.reply(404)
        if not self.allowed():
            return self.reply(403)
        if self.headers.get_content_type() != "application/json":
            return self.reply(415)
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 1024:
                return self.reply(413)
            entry = json.loads(self.rfile.read(size))
            with closing(sqlite3.connect(self.server.database, timeout=10)) as db:
                status, data = submit(db, entry)
        except (ValueError, KeyError, TypeError, AttributeError):
            return self.reply(400)
        self.reply(status, data)


if __name__ == "__main__":
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--game", type=Path, default=Path(__file__).resolve().parents[1] / "index.html")
    args.add_argument("--db", type=Path, default=Path("records.sqlite3"))
    args.add_argument("--host", default="127.0.0.1")
    args.add_argument("--port", type=int, default=58971)
    args.add_argument("--origin", action="append", default=[])
    opt = args.parse_args()
    if not opt.game.is_file():
        args.error("--game must point to the game's HTML file")
    opt.db.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(opt.db)) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("CREATE TABLE IF NOT EXISTS runs(run TEXT PRIMARY KEY, name TEXT NOT NULL, cleared INTEGER NOT NULL, updated INTEGER NOT NULL)")
        db.execute("CREATE INDEX IF NOT EXISTS best_run ON runs(cleared DESC, updated ASC)")
        db.execute("CREATE UNIQUE INDEX IF NOT EXISTS update_order ON runs(updated)")
        db.execute("CREATE INDEX IF NOT EXISTS player_best ON runs(name, cleared DESC, updated ASC)")
    server = ThreadingHTTPServer((opt.host, opt.port), GameHandler)
    server.allowed_origins = set(opt.origin) | {f"http://{host}:{server.server_port}" for host in (opt.host, "localhost", "127.0.0.1")}
    server.database, server.game = opt.db, opt.game
    print(f"Game and shared record ready on http://{opt.host}:{server.server_port}/", flush=True)
    server.serve_forever()
