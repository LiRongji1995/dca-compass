import sqlite3
import subprocess

import pytest

from dca_compass import cloudsync
from dca_compass.alerts import LOG_SCHEMA as ALERT_SCHEMA
from dca_compass.storage import Storage


def make_db(path):
    store = Storage(path)
    store.conn.executescript(ALERT_SCHEMA)
    with store.conn:
        store.conn.executemany("INSERT INTO prices VALUES (?, ?, ?, ?, ?, ?, ?, ?)", [
            ("VTI", "2024-01-03", 1.1, 2.0, 0.5, 0.1 + 0.2, None, 1e9),
            ("QQQ", "2024-01-02", 3.0, 3.0, 3.0, 3.0, 2.999999999999, 0.0),
        ])
        store.conn.execute("INSERT INTO valuations VALUES ('VTI', '2024-01-03', NULL, 21.5)")
        store.conn.execute("INSERT INTO alert_log VALUES ('2024-01-03', 'VTI', 1, 0, 0.15, NULL, '')")
    store.conn.close()


def dump(path):
    conn = sqlite3.connect(path)
    out = {t: conn.execute(f"SELECT * FROM {t} ORDER BY 1, 2").fetchall() for t in ("prices", "valuations", "alert_log")}
    conn.close()
    return out


def test_export_rebuild_round_trip_is_exact(tmp_path):
    make_db(tmp_path / "a.db")
    counts = cloudsync.export(tmp_path / "a.db", tmp_path / "tables")
    assert counts == {"alert_log": 1, "prices": 2, "valuations": 1}
    assert (tmp_path / "tables" / "prices.csv").read_text().splitlines()[1].startswith("QQQ,")  # 按主键排序
    cloudsync.rebuild(tmp_path / "tables", tmp_path / "b.db")
    assert dump(tmp_path / "a.db") == dump(tmp_path / "b.db")  # NULL、空字符串、浮点数都原样回来


def test_rebuild_failure_keeps_old_database(tmp_path):
    make_db(tmp_path / "a.db")
    cloudsync.export(tmp_path / "a.db", tmp_path / "tables")
    (tmp_path / "tables" / "valuations.csv").unlink()
    before = (tmp_path / "a.db").read_bytes()
    with pytest.raises(FileNotFoundError):
        cloudsync.rebuild(tmp_path / "tables", tmp_path / "a.db")
    assert (tmp_path / "a.db").read_bytes() == before and not (tmp_path / "a.db.tmp").exists()


def git(*args, cwd):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


@pytest.fixture
def repos(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_AUTHOR_NAME", "t")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "t@example.com")
    monkeypatch.setenv("GIT_COMMITTER_NAME", "t")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "t@example.com")
    remote = tmp_path / "remote.git"
    git("init", "-q", "--bare", "-b", "main", str(remote), cwd=tmp_path)
    mac = tmp_path / "mac"
    mac.mkdir()
    make_db(mac / "dca.db")
    (mac / "publish").mkdir()
    (mac / "publish" / "password.txt").write_text("secret")
    return tmp_path, remote, mac


def test_init_pull_push_between_mac_and_runner(repos):
    tmp_path, remote, mac = repos
    assert cloudsync.init(str(remote), mac, mac / "dca.db", log=lambda m: None) == 0
    assert cloudsync.enabled(mac)
    runner = tmp_path / "runner"
    git("clone", "-q", str(remote), str(runner), cwd=tmp_path)
    assert not (runner / "publish").exists() and not (runner / "dca.db").exists()  # 密码和数据库文件不上传
    assert cloudsync.pull(runner, runner / "dca.db", log=lambda m: None) == 0
    assert dump(runner / "dca.db") == dump(mac / "dca.db")

    conn = sqlite3.connect(runner / "dca.db")
    with conn:
        conn.execute("INSERT INTO valuations VALUES ('QQQ', '2024-01-04', 30.0, NULL)")
    conn.close()
    assert cloudsync.push("云端", runner, runner / "dca.db", log=lambda m: None) == 0
    assert cloudsync.pull(mac, mac / "dca.db", log=lambda m: None) == 0
    assert dump(mac / "dca.db") == dump(runner / "dca.db")
    assert (mac / "publish" / "password.txt").read_text() == "secret"
