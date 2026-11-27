from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest

from demo import FIXTURES, event_id, import_fixtures, initialize, run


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


if __name__ == "__main__":
    unittest.main()
