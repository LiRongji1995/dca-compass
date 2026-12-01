import sqlite3
from datetime import datetime

import pytest

from dca_compass import backup
from dca_compass.storage import Storage


def _db(path):
    store = Storage(path)
    store.conn.execute("INSERT INTO prices VALUES ('SPY','2024-01-02',1,1,1,1,1,1)")
    store.conn.execute("INSERT INTO valuations VALUES ('SPY','2024-01-02',20,18)")
    store.conn.commit()
    store.conn.close()
    return path


def test_create_verifies_and_counts(tmp_path):
    db = _db(tmp_path / "dca.db")
    out = backup.create(db, tmp_path / "b", now=datetime(2024, 1, 2, 3, 4, 5))
    assert out.name == "dca-20240102-030405.db"
    assert backup.verify(out) == {"prices": 1, "valuations": 1}
    with pytest.raises(FileExistsError):
        backup.create(db, tmp_path / "b", now=datetime(2024, 1, 2, 3, 4, 5))


def test_prune_keeps_recent_and_monthly(tmp_path):
    d = tmp_path / "b"
    d.mkdir()
    names = [f"dca-2024{m:02d}{day:02d}-000000.db" for m in (1, 2, 3) for day in (1, 15)]
    for n in names:
        (d / n).write_bytes(b"x")
    removed = backup.prune(d, keep_recent=2, keep_months=12)
    left = sorted(p.name for p in backup.backups(d))
    assert left == ["dca-20240101-000000.db", "dca-20240201-000000.db",
                    "dca-20240301-000000.db", "dca-20240315-000000.db"]
    assert len(removed) == 2


def test_restore_saves_current_first(tmp_path):
    db = _db(tmp_path / "dca.db")
    good = backup.create(db, tmp_path / "b", now=datetime(2024, 1, 1))
    with sqlite3.connect(db) as c:
        c.execute("DELETE FROM prices")
    saved = backup.restore(good, db, tmp_path / "b")
    assert saved.name.startswith("pre-restore-")
    assert backup.verify(db)["prices"] == 1
    assert backup.verify(saved)["prices"] == 0


def test_restore_refuses_damaged_file(tmp_path):
    db = _db(tmp_path / "dca.db")
    bad = tmp_path / "bad.db"
    bad.write_bytes(b"not a database")
    with pytest.raises(Exception):
        backup.restore(bad, db, tmp_path / "b")
    assert backup.verify(db)["prices"] == 1
