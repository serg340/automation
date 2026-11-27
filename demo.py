"""Offline document workflow demonstration with generated synthetic inputs."""
from argparse import ArgumentParser
from contextlib import closing
from hashlib import sha256
from html import escape
from pathlib import Path
import sqlite3
from uuid import NAMESPACE_URL, uuid5


FIXTURES = (
    ("DEMO-001", "demo-message-001", "receipt.txt", b"Synthetic item: three blue test widgets."),
    ("DEMO-001", "demo-message-002", "receipt-copy.txt", b"Synthetic item: three blue test widgets."),
    ("DEMO-002", "demo-message-003", "inspection.txt", b"Synthetic item: test measurement seven."),
)


def event_id(message_id):
    return str(uuid5(NAMESPACE_URL, f"urn:workflow-demo:receipt:{message_id}"))


def initialize(db):
    db.executescript("""
        PRAGMA foreign_keys=ON;
        CREATE TABLE IF NOT EXISTS demo_case(reg_id TEXT PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS document(sha TEXT PRIMARY KEY, content BLOB NOT NULL);
        CREATE TABLE IF NOT EXISTS message(
            id TEXT PRIMARY KEY, reg_id TEXT NOT NULL REFERENCES demo_case,
            sha TEXT NOT NULL REFERENCES document, filename TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS event(
            id TEXT PRIMARY KEY, message_id TEXT NOT NULL UNIQUE REFERENCES message,
            description TEXT NOT NULL);
    """)


def import_fixtures(db, items=FIXTURES):
    with db:
        for reg_id, message_id, name, content in items:
            digest = sha256(content).hexdigest()
            identity = (reg_id, digest, name)
            seen = db.execute("SELECT reg_id,sha,filename FROM message WHERE id=?", (message_id,)).fetchone()
            if seen is not None:
                if seen != identity:
                    raise ValueError("Synthetic message ID has conflicting content")
                continue
            db.execute("INSERT OR IGNORE INTO demo_case VALUES(?)", (reg_id,))
            db.execute("INSERT OR IGNORE INTO document VALUES(?,?)", (digest, content))
            db.execute("INSERT INTO message VALUES(?,?,?,?)", (message_id, *identity))
            db.execute("INSERT INTO event VALUES(?,?,?)", (event_id(message_id), message_id, "Receipt indexed"))


def render(db):
    rows = db.execute("""SELECT m.reg_id,e.description,m.id,m.filename,m.sha
                       FROM message m JOIN event e ON e.message_id=m.id ORDER BY m.id""")
    body = "".join("<tr>" + "".join(f"<td>{escape(v)}</td>" for v in row) + "</tr>" for row in rows)
    docs = db.execute("SELECT COUNT(*) FROM document").fetchone()[0]
    return ("<!doctype html><html lang='en'><meta charset='utf-8'>"
            "<meta name='viewport' content='width=device-width,initial-scale=1'>"
            "<title>Document Workflow Automation</title>"
            "<style>body{font:16px/1.5 system-ui;margin:2rem;color:#182634}"
            "table{border-collapse:collapse}th,td{padding:.55rem;border:1px solid #ccd5df}"
            "th{text-align:left;background:#ecf2f8}.table{overflow:auto}td:last-child{font-family:monospace}</style>"
            "<h1>Document Workflow Automation</h1><p>Synthetic demonstration</p>"
            f"<p>Distinct document contents: {docs}</p><div class='table'><table>"
            "<thead><tr><th>Case</th><th>Event</th><th>Message ID</th><th>Source reference</th>"
            f"<th>SHA-256</th></tr></thead><tbody>{body}</tbody></table></div></html>")


def run(directory):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(directory / "synthetic-index.sqlite3")) as db:
        initialize(db)
        import_fixtures(db)
        page = render(db)
    target = directory / "dashboard.html"
    if not target.is_file() or target.read_text(encoding="utf-8") != page:
        target.write_text(page, encoding="utf-8")


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    run(parser.parse_args().output)
