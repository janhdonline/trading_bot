from core.db import db_session, init_db


def test_sqlite_wal_pragmas_enabled(tmp_path):
    db_path = tmp_path / "quant.db"
    init_db(db_path)
    with db_session(db_path) as conn:
        mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
        fk = conn.execute("PRAGMA foreign_keys;").fetchone()[0]
        assert str(mode).lower() == "wal"
        assert fk == 1
