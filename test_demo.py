from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest

from demo import FIXTURES, event_id, import_fixtures, initialize, run, verify_file, verify_integrity


class DemoTests(unittest.TestCase):
    def test_replay_and_document_deduplication(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            run(root)
            first = {p.name: p.read_bytes() for p in root.iterdir()}
            run(root)
            self.assertEqual({p.name: p.read_bytes() for p in root.iterdir()}, first)
            with closing(sqlite3.connect(root / "synthetic-index.sqlite3")) as db:
                for table, count in (("demo_case", 2), ("message", 3), ("event", 3), ("document", 2)):
                    self.assertEqual(db.execute(f"SELECT count(*) FROM {table}").fetchone()[0], count)
                self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_conflicting_message_is_rejected(self):
        with closing(sqlite3.connect(":memory:")) as db:
            initialize(db)
            import_fixtures(db)
            reg, uid, name, _ = FIXTURES[0]
            with self.assertRaises(ValueError):
                import_fixtures(db, [(reg, uid, name, b"Changed synthetic content")])
            self.assertEqual(db.execute("SELECT id FROM event WHERE message_id=?", (uid,)).fetchone()[0],
                             event_id(uid))

    def test_event_uuid_survives_edit(self):
        with closing(sqlite3.connect(":memory:")) as db:
            initialize(db)
            import_fixtures(db)
            uid = FIXTURES[0][1]
            db.execute("UPDATE event SET description='Edited synthetic label' WHERE message_id=?", (uid,))
            import_fixtures(db)
            self.assertEqual(db.execute("SELECT id,description FROM event WHERE message_id=?", (uid,)).fetchone(),
                             (event_id(uid), "Edited synthetic label"))


    def test_read_only_integrity_and_missing_file(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            run(root)
            index = root / "synthetic-index.sqlite3"
            before = index.read_bytes()
            verify_file(index)
            self.assertEqual(index.read_bytes(), before)
            absent = root / "absent.sqlite3"
            with self.assertRaises(sqlite3.OperationalError):
                verify_file(absent)
            self.assertFalse(absent.exists())

    def test_modified_document_is_rejected_without_rewriting_dashboard(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            run(root)
            index = root / "synthetic-index.sqlite3"
            dashboard = (root / "dashboard.html").read_bytes()
            with closing(sqlite3.connect(index)) as db, db:
                db.execute("UPDATE document SET content=?", (b"Corrupted synthetic content",))
            before = index.read_bytes()
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                verify_file(index)
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                run(root)
            self.assertEqual(index.read_bytes(), before)
            self.assertEqual((root / "dashboard.html").read_bytes(), dashboard)

    def test_missing_event_is_rejected(self):
        with closing(sqlite3.connect(":memory:")) as db:
            initialize(db)
            import_fixtures(db)
            db.execute("DELETE FROM event WHERE message_id=?", (FIXTURES[0][1],))
            with self.assertRaisesRegex(ValueError, "event identity"):
                verify_integrity(db)

    def test_conflicting_batch_rolls_back_new_records(self):
        with closing(sqlite3.connect(":memory:")) as db:
            initialize(db)
            import_fixtures(db)
            reg, uid, name, _ = FIXTURES[0]
            before = db.serialize() if hasattr(db, "serialize") else list(db.iterdump())
            with self.assertRaises(ValueError):
                import_fixtures(db, [
                    ("DEMO-NEW", "demo-new", "new.txt", b"New synthetic document"),
                    (reg, uid, name, b"Conflicting synthetic document"),
                ])
            after = db.serialize() if hasattr(db, "serialize") else list(db.iterdump())
            self.assertEqual(after, before)
            verify_integrity(db)


if __name__ == "__main__":
    unittest.main()
