"""Offline document workflow demonstration with generated synthetic inputs."""
from argparse import ArgumentParser
from contextlib import closing
from hashlib import sha256
from html import escape
from pathlib import Path
import os
import sqlite3
from tempfile import TemporaryDirectory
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


def verify_integrity(db):
    """Check the synthetic index without changing any records."""
    if db.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
        raise ValueError("SQLite integrity check failed")
    if db.execute("PRAGMA foreign_key_check").fetchone() is not None:
        raise ValueError("Broken reference in synthetic index")
    for digest, content in db.execute("SELECT sha, content FROM document"):
        if not isinstance(content, bytes) or sha256(content).hexdigest() != digest:
            raise ValueError("Document SHA-256 mismatch")
    for message_id, stored_id in db.execute(
            "SELECT m.id, e.id FROM message m LEFT JOIN event e ON e.message_id=m.id"):
        if stored_id != event_id(message_id):
            raise ValueError("Missing or inconsistent event identity")


def verify_file(path):
    """Open an existing index read-only; never create a missing database."""
    uri = Path(path).resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        verify_integrity(db)


def verified_copy(source, destination):
    """Snapshot an existing index using SQLite's backup API, without overwriting."""
    source = Path(source).resolve()
    destination = Path(destination)
    if destination.exists() or destination.is_symlink():
        raise FileExistsError("Destination already exists")
    # Keep the temporary database on the destination filesystem.
    # The parent must already exist. Never modify the source database.
    with TemporaryDirectory(prefix=".workflow-copy-", dir=destination.parent) as scratch:
        snapshot = Path(scratch) / "snapshot.sqlite3"
        with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as src:
            # A read transaction ensures validation and backup use the same snapshot.
            src.execute("BEGIN")
            verify_integrity(src)
            with closing(sqlite3.connect(snapshot)) as dst:
                src.backup(dst)
                verify_integrity(dst)
        verify_file(snapshot)
        # Publish exclusively: even a competing writer cannot be overwritten.
        # Filesystems without hard-link support fail safely.
        os.link(snapshot, destination)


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
        verify_integrity(db)
        import_fixtures(db)
        verify_integrity(db)
        page = render(db)
    target = directory / "dashboard.html"
    if not target.is_file() or target.read_text(encoding="utf-8") != page:
        target.write_text(page, encoding="utf-8")


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--output", type=Path, help="Generate the synthetic demo")
    mode.add_argument("--verify", type=Path, help="Verify an existing SQLite index read-only")
    mode.add_argument("--backup", type=Path, help="Snapshot an existing synthetic index")
    mode.add_argument("--restore", type=Path, help="Restore a verified backup to a new file")
    parser.add_argument("--destination", type=Path, help="New SQLite file for backup or restore")
    args = parser.parse_args()
    copy_mode = args.backup is not None or args.restore is not None
    if copy_mode != (args.destination is not None):
        parser.error("--destination is required only with --backup or --restore")
    try:
        if args.verify is not None:
            verify_file(args.verify)
            print("Synthetic index integrity: OK")
        elif copy_mode:
            verified_copy(args.backup if args.backup is not None else args.restore, args.destination)
            print("Verified SQLite copy: OK")
        else:
            run(args.output)
    except (ValueError, sqlite3.Error, OSError) as exc:
        parser.exit(1, f"Integrity or database error: {exc}\n")
