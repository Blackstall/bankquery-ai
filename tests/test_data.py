import hashlib
import sqlite3

from bankquery import config, data_gen


def test_generation_is_deterministic(tmp_path):
    a, b = tmp_path / "a.db", tmp_path / "b.db"
    data_gen.build(a)
    data_gen.build(b)
    assert hashlib.md5(a.read_bytes()).hexdigest() == hashlib.md5(b.read_bytes()).hexdigest()  # same SQLite build
    # across platforms only the data is guaranteed identical; this is the hash the committed results were measured on
    assert data_gen.content_hash(a) == "9c4f17495e8fccc9a5d08fa4745fe7e5790366e07bb8f33b5876c183f8e13e0c"


def test_shape_and_integrity():
    con = sqlite3.connect(f"file:{config.DB_PATH}?mode=ro", uri=True)
    q = lambda s: con.execute(s).fetchone()[0]  # noqa: E731
    assert q("SELECT COUNT(*) FROM customers") == 800
    assert q("SELECT COUNT(*) FROM transactions t LEFT JOIN accounts a USING (account_id) WHERE a.account_id IS NULL") == 0
    assert q("SELECT COUNT(*) FROM loans l LEFT JOIN customers c USING (customer_id) WHERE c.customer_id IS NULL") == 0
    assert q("SELECT MIN(txn_date) FROM transactions") >= config.DATA_START.isoformat()
    assert q("SELECT MAX(txn_date) FROM transactions") <= config.AS_OF.isoformat()
    assert q("SELECT COUNT(*) FROM transactions WHERE amount_myr <= 0") == 0
    con.close()
