from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest

from demo import FIXTURES, event_id, import_fixtures, initialize, run, verify_file, verify_integrity, verified_copy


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


    def test_backup_and_restore_preserve_edited_event(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            run(root)
            index = root / "synthetic-index.sqlite3"
            backup = root / "backup.sqlite3"
            restored = root / "restored.sqlite3"
            with closing(sqlite3.connect(index)) as db, db:
                db.execute("UPDATE event SET description=? WHERE message_id=?",
                           ("Saved synthetic edit", FIXTURES[0][1]))
            before = index.read_bytes()
            verified_copy(index, backup)
            self.assertEqual(index.read_bytes(), before)
            saved = backup.read_bytes()
            # Simulate a later edit; restoration must recover the earlier snapshot.
            with closing(sqlite3.connect(index)) as db, db:
                db.execute("UPDATE event SET description='Later edit'")
            verified_copy(backup, restored)
            self.assertEqual(backup.read_bytes(), saved)
            with closing(sqlite3.connect(backup)) as db1, closing(sqlite3.connect(restored)) as db2:
                self.assertEqual(list(db1.iterdump()), list(db2.iterdump()))
                self.assertEqual(db2.execute("SELECT description FROM event WHERE message_id=?",
                                             (FIXTURES[0][1],)).fetchone()[0], "Saved synthetic edit")
            verify_file(restored)

    def test_copy_refuses_existing_destination(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            run(root)
            index = root / "synthetic-index.sqlite3"
            destination = root / "existing.sqlite3"
            destination.write_bytes(b"Do not overwrite")
            with self.assertRaises(FileExistsError):
                verified_copy(index, destination)
            self.assertEqual(destination.read_bytes(), b"Do not overwrite")
            original = index.read_bytes()
            with self.assertRaises(FileExistsError):
                verified_copy(index, index)
            self.assertEqual(index.read_bytes(), original)

    def test_copy_rejects_corrupt_and_missing_sources(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            run(root)
            index = root / "synthetic-index.sqlite3"
            destination = root / "backup.sqlite3"
            with closing(sqlite3.connect(index)) as db, db:
                db.execute("UPDATE document SET content=?", (b"Corrupt synthetic content",))
            before = index.read_bytes()
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                verified_copy(index, destination)
            self.assertFalse(destination.exists())
            self.assertEqual(index.read_bytes(), before)
            missing = root / "missing.sqlite3"
            with self.assertRaises(sqlite3.OperationalError):
                verified_copy(missing, destination)
            self.assertFalse(missing.exists())
            self.assertFalse(destination.exists())
            self.assertEqual(list(root.glob(".workflow-copy-*")), [])

    def test_backup_includes_committed_wal_data(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            run(root)
            index = root / "synthetic-index.sqlite3"
            backup = root / "backup.sqlite3"
            with closing(sqlite3.connect(index)) as writer:
                writer.execute("PRAGMA journal_mode=WAL")
                with writer:
                    writer.execute("UPDATE event SET description='Committed WAL edit'")
                verified_copy(index, backup)
                with closing(sqlite3.connect(backup)) as snapshot:
                    self.assertEqual(snapshot.execute("SELECT DISTINCT description FROM event").fetchall(),
                                     [("Committed WAL edit",)])


if __name__ == "__main__":
    unittest.main()
