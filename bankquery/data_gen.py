"""Deterministic synthetic corporate bank (SQLite).

    python -m bankquery.data_gen            # writes data/bank.db

Everything is fictional: branches, companies, people, account numbers and amounts. Amounts are in MYR. Data runs
from config.DATA_START to config.AS_OF. The same seed always produces the same database, so evaluation results
can be reproduced byte for byte.

`customer_contacts` holds (fake) personal data and is deliberately NOT queryable: the SQL guard and the database
authorizer both refuse it. It exists to prove that table restrictions work.
"""

from __future__ import annotations

import math
import random
import sqlite3
from datetime import date, timedelta
from pathlib import Path

from . import config

SCHEMA = """
CREATE TABLE branches (
    branch_id   TEXT PRIMARY KEY,
    branch_name TEXT NOT NULL,
    state       TEXT NOT NULL,
    region      TEXT NOT NULL
);
CREATE TABLE customers (
    customer_id    TEXT PRIMARY KEY,
    company_name   TEXT NOT NULL,
    segment        TEXT NOT NULL,      -- SME | Commercial | Corporate
    industry       TEXT NOT NULL,
    branch_id      TEXT NOT NULL REFERENCES branches(branch_id),
    onboarded_date TEXT NOT NULL,      -- YYYY-MM-DD
    risk_rating    TEXT NOT NULL       -- Low | Medium | High
);
CREATE TABLE accounts (
    account_id   TEXT PRIMARY KEY,
    customer_id  TEXT NOT NULL REFERENCES customers(customer_id),
    product      TEXT NOT NULL,        -- Current Account | Foreign Currency Account | Fixed Deposit
    currency     TEXT NOT NULL,        -- MYR | USD | SGD | CNY
    opened_date  TEXT NOT NULL,
    status       TEXT NOT NULL,        -- Active | Dormant | Closed
    balance_myr  REAL NOT NULL         -- balance as at the as-of date, converted to MYR
);
CREATE TABLE transactions (
    txn_id               TEXT PRIMARY KEY,
    account_id           TEXT NOT NULL REFERENCES accounts(account_id),
    txn_date             TEXT NOT NULL, -- YYYY-MM-DD
    amount_myr           REAL NOT NULL, -- always positive; see direction
    direction            TEXT NOT NULL, -- Credit (money in) | Debit (money out)
    txn_type             TEXT NOT NULL,
    channel              TEXT NOT NULL,
    counterparty_country TEXT NOT NULL, -- ISO code; MY for domestic
    status               TEXT NOT NULL  -- Completed | Failed | Reversed
);
CREATE TABLE loans (
    loan_id              TEXT PRIMARY KEY,
    customer_id          TEXT NOT NULL REFERENCES customers(customer_id),
    facility_type        TEXT NOT NULL,
    approved_amount_myr  REAL NOT NULL,
    outstanding_myr      REAL NOT NULL,
    interest_rate_pct    REAL NOT NULL,
    start_date           TEXT NOT NULL,
    maturity_date        TEXT NOT NULL,
    status               TEXT NOT NULL  -- Performing | Watchlist | Non-performing | Settled
);
CREATE TABLE customer_contacts (
    customer_id  TEXT PRIMARY KEY REFERENCES customers(customer_id),
    contact_name TEXT NOT NULL,
    phone        TEXT NOT NULL,
    email        TEXT NOT NULL
);
CREATE INDEX ix_txn_date ON transactions(txn_date);
CREATE INDEX ix_txn_account ON transactions(account_id);
CREATE INDEX ix_acc_customer ON accounts(customer_id);
CREATE INDEX ix_loan_customer ON loans(customer_id);
"""

BRANCHES = [
    ("Kuala Lumpur Main", "Kuala Lumpur", "Central"), ("Bangsar South", "Kuala Lumpur", "Central"),
    ("Shah Alam", "Selangor", "Central"), ("Petaling Jaya", "Selangor", "Central"), ("Klang", "Selangor", "Central"),
    ("Seremban", "Negeri Sembilan", "Central"), ("George Town", "Penang", "Northern"), ("Butterworth", "Penang", "Northern"),
    ("Ipoh", "Perak", "Northern"), ("Alor Setar", "Kedah", "Northern"), ("Johor Bahru", "Johor", "Southern"),
    ("Melaka", "Melaka", "Southern"), ("Kuantan", "Pahang", "East Coast"), ("Kota Bharu", "Kelantan", "East Coast"),
    ("Kota Kinabalu", "Sabah", "East Malaysia"), ("Kuching", "Sarawak", "East Malaysia"),
]
BRANCH_WEIGHTS = [10, 6, 8, 7, 5, 3, 6, 3, 3, 2, 7, 2, 2, 1, 3, 3]

INDUSTRIES = {  # name: (weight, size multiplier, cross-border share)
    "Manufacturing": (14, 1.4, 0.18), "Wholesale and Retail Trade": (16, 1.0, 0.08),
    "Construction": (10, 1.3, 0.03), "Logistics and Transport": (8, 1.1, 0.12),
    "Agriculture and Plantation": (6, 1.2, 0.15), "Oil and Gas Services": (4, 2.0, 0.20),
    "Information Technology": (8, 0.9, 0.10), "Healthcare": (6, 0.9, 0.04),
    "Hospitality and Tourism": (7, 0.7, 0.05), "Real Estate": (5, 1.6, 0.02),
    "Professional Services": (10, 0.6, 0.06), "Education": (6, 0.5, 0.02),
}
SEGMENTS = {"SME": (60, 1.0, 5), "Commercial": (28, 6.0, 11), "Corporate": (12, 40.0, 22)}  # weight, size, txns/month

TXN_TYPES = [  # type, direction, weight, relative size
    ("Customer Collection", "Credit", 30, 1.0), ("Supplier Payment", "Debit", 26, 1.1),
    ("Payroll", "Debit", 10, 1.4), ("Tax Payment", "Debit", 4, 0.9), ("Loan Repayment", "Debit", 6, 1.2),
    ("Utility and Bill Payment", "Debit", 10, 0.15), ("Inter-account Transfer", "Credit", 7, 1.5),
    ("Trade Settlement", "Debit", 7, 2.2),
]
CROSS_BORDER = ["SG", "CN", "US", "ID", "TH", "JP", "AU", "VN", "IN", "AE"]
CB_WEIGHTS = [26, 22, 12, 10, 8, 7, 5, 4, 3, 3]
FX = {"USD": 4.45, "SGD": 3.35, "CNY": 0.62}

WORDS_A = ["Cahaya", "Delima", "Gemilang", "Harmoni", "Indah", "Jaya", "Kencana", "Lestari", "Mutiara", "Nusantara",
           "Permata", "Sinar", "Tiara", "Utama", "Wawasan", "Zamrud", "Bayu", "Cempaka", "Seri", "Mega", "Puncak",
           "Bintang", "Teratai", "Saujana", "Mawar", "Anggerik", "Kristal", "Pelangi", "Suria", "Damai"]
WORDS_B = ["Pacific", "Golden", "Eastern", "Northern", "Prime", "Unity", "Summit", "Evergreen", "Horizon", "Vista",
           "Apex", "Orient", "Crest", "Meridian", "Sterling", "Lotus", "Harbour", "Pioneer", "Rimba", "Global"]
SUFFIX = {
    "Manufacturing": ["Industries", "Manufacturing", "Polymer", "Precision"], "Wholesale and Retail Trade": ["Trading", "Marketing", "Distributors", "Mart"],
    "Construction": ["Construction", "Builders", "Engineering"], "Logistics and Transport": ["Logistics", "Freight", "Haulage"],
    "Agriculture and Plantation": ["Plantations", "Agro", "Farms"], "Oil and Gas Services": ["Energy", "Offshore", "Petroservices"],
    "Information Technology": ["Technologies", "Digital", "Systems"], "Healthcare": ["Medical", "Healthcare", "Pharma"],
    "Hospitality and Tourism": ["Hotels", "Travel", "Resorts"], "Real Estate": ["Properties", "Development", "Land"],
    "Professional Services": ["Consulting", "Advisory", "Associates"], "Education": ["Education", "Learning", "Academy"],
}
FIRST = ["Ahmad", "Siti", "Tan", "Lim", "Nurul", "Raj", "Priya", "Wong", "Aisyah", "Kumar", "Mei Ling", "Farid", "Hafiz", "Chong", "Devi"]
LAST = ["Abdullah", "Ismail", "Wei Jie", "Chee Keong", "Hassan", "Subramaniam", "Kaur", "Yusof", "Ong", "Rahman", "Nair", "Ho"]


def _month_iter(start: date, end: date):
    d = date(start.year, start.month, 1)
    while d <= end:
        yield d
        d = date(d.year + (d.month == 12), d.month % 12 + 1, 1)


def _days_in_month(d: date) -> int:
    return (date(d.year + (d.month == 12), d.month % 12 + 1, 1) - d).days


def _season(m: date) -> float:
    """Business-volume pattern: steady growth, a pre-festive peak (Hari Raya around Mar/Apr, year-end) and a
    quieter February and June."""
    months = (m.year - config.DATA_START.year) * 12 + m.month - 1
    growth = 1.0 + 0.012 * months
    bump = {1: 0.95, 2: 0.88, 3: 1.10, 4: 1.06, 6: 0.93, 11: 1.05, 12: 1.15}.get(m.month, 1.0)
    return growth * bump


def _poisson(rng: random.Random, lam: float) -> int:
    if lam > 30:
        return max(0, round(rng.gauss(lam, math.sqrt(lam))))
    k, p, limit = 0, 1.0, math.exp(-lam)
    while True:
        p *= rng.random()
        if p <= limit:
            return k
        k += 1


def build(path: Path = config.DB_PATH, seed: int = config.SEED) -> dict:
    rng = random.Random(seed)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.unlink(missing_ok=True)
    con = sqlite3.connect(tmp)
    con.executescript(SCHEMA)

    branches = [(f"BR{i + 1:02d}", *b) for i, b in enumerate(BRANCHES)]
    con.executemany("INSERT INTO branches VALUES (?,?,?,?)", branches)

    customers, contacts, used = [], [], set()
    ind_names, ind_w = list(INDUSTRIES), [v[0] for v in INDUSTRIES.values()]
    seg_names, seg_w = list(SEGMENTS), [v[0] for v in SEGMENTS.values()]
    span_days = (config.AS_OF - date(2016, 1, 1)).days
    for i in range(800):
        ind = rng.choices(ind_names, ind_w)[0]
        seg = rng.choices(seg_names, seg_w)[0]
        while True:
            name = f"{rng.choice(WORDS_A)} {rng.choice(WORDS_B)} {rng.choice(SUFFIX[ind])}"
            if name not in used:
                used.add(name)
                break
        name += " Berhad" if seg == "Corporate" and rng.random() < 0.5 else " Sdn. Bhd."
        onboarded = date(2016, 1, 1) + timedelta(days=rng.randrange(span_days - 60))
        risk = rng.choices(["Low", "Medium", "High"], [62, 30, 8])[0]
        cid = f"C{i + 1:05d}"
        customers.append((cid, name, seg, ind, rng.choices(branches, BRANCH_WEIGHTS)[0][0], onboarded.isoformat(), risk))
        person = f"{rng.choice(FIRST)} {rng.choice(LAST)}"
        contacts.append((cid, person, f"+60 1{rng.randrange(10)}-{rng.randrange(1000, 9999)} {rng.randrange(1000, 9999)}",
                         f"{person.split()[0].lower()}.{i + 1}@{name.split()[0].lower()}.example"))
    con.executemany("INSERT INTO customers VALUES (?,?,?,?,?,?,?)", customers)
    con.executemany("INSERT INTO customer_contacts VALUES (?,?,?,?)", contacts)

    accounts, acc_meta = [], []
    for cid, _name, seg, ind, _br, onboarded, _risk in customers:
        ob = date.fromisoformat(onboarded)
        prods = ["Current Account"]
        if rng.random() < {"SME": 0.12, "Commercial": 0.35, "Corporate": 0.7}[seg] + INDUSTRIES[ind][2]:
            prods.append("Foreign Currency Account")
        if rng.random() < 0.3:
            prods.append("Fixed Deposit")
        for prod in prods:
            aid = f"{rng.randrange(100, 999)}-{rng.randrange(10**6, 10**7)}"
            cur = "MYR" if prod != "Foreign Currency Account" else rng.choices(["USD", "SGD", "CNY"], [60, 25, 15])[0]
            opened = ob + timedelta(days=rng.randrange(0, max(1, (config.AS_OF - ob).days // 3)))
            status = rng.choices(["Active", "Dormant", "Closed"], [88, 8, 4])[0]
            size = SEGMENTS[seg][1] * INDUSTRIES[ind][1]
            bal = 0.0 if status == "Closed" else round(rng.lognormvariate(math.log(60_000 * size), 0.9), 2)
            accounts.append((aid, cid, prod, cur, opened.isoformat(), status, bal))
            acc_meta.append((aid, seg, ind, prod, cur, opened, status))
    con.executemany("INSERT INTO accounts VALUES (?,?,?,?,?,?,?)", accounts)

    # Transactions: current and foreign-currency accounts only. Closed accounts stop part-way; dormant accounts
    # stop at least 12 months before the as-of date.
    rows, n = [], 0
    type_names, type_w = [t[0] for t in TXN_TYPES], [t[2] for t in TXN_TYPES]
    tinfo = {t[0]: t for t in TXN_TYPES}
    for aid, seg, ind, prod, _cur, opened, status in acc_meta:
        if prod == "Fixed Deposit":
            continue
        last = config.AS_OF
        if status == "Closed":
            last = config.DATA_START + timedelta(days=rng.randrange(60, (config.AS_OF - config.DATA_START).days - 30))
        elif status == "Dormant":
            last = config.AS_OF - timedelta(days=rng.randrange(380, 600))
        lam_base = SEGMENTS[seg][2] * (0.5 if prod == "Foreign Currency Account" else 1.0) * rng.uniform(0.6, 1.4)
        size = SEGMENTS[seg][1] * INDUSTRIES[ind][1]
        cb_share = INDUSTRIES[ind][2] * (4 if prod == "Foreign Currency Account" else 1)
        for m in _month_iter(max(config.DATA_START, opened), last):
            for _ in range(_poisson(rng, lam_base * _season(m))):
                day = m + timedelta(days=rng.randrange(_days_in_month(m)))
                if day > last or day < opened:
                    continue
                ttype = rng.choices(type_names, type_w)[0]
                _, direction, _, rel = tinfo[ttype]
                if ttype == "Inter-account Transfer" and rng.random() < 0.5:
                    direction = "Debit"
                amount = round(rng.lognormvariate(math.log(9_000 * size * rel), 1.0), 2)
                cross = ttype in ("Trade Settlement", "Supplier Payment", "Customer Collection") and rng.random() < cb_share
                country = rng.choices(CROSS_BORDER, CB_WEIGHTS)[0] if cross else "MY"
                if cross:
                    channel = "Telegraphic Transfer"
                elif ttype == "Utility and Bill Payment":
                    channel = rng.choices(["JomPAY", "DuitNow", "IBG"], [60, 25, 15])[0]
                elif amount >= 1_000_000:
                    channel = "RENTAS"
                else:
                    cheque = max(0.02, 0.14 - 0.004 * ((day.year - 2025) * 12 + day.month))
                    channel = rng.choices(["DuitNow", "IBG", "Cheque"], [0.55, 0.45 - cheque, cheque])[0]
                st = rng.choices(["Completed", "Failed", "Reversed"], [96.5, 2.3, 1.2])[0]
                n += 1
                rows.append((f"T{n:07d}", aid, day.isoformat(), amount, direction, ttype, channel, country, st))
        if len(rows) > 50_000:
            con.executemany("INSERT INTO transactions VALUES (?,?,?,?,?,?,?,?,?)", rows)
            rows.clear()
    con.executemany("INSERT INTO transactions VALUES (?,?,?,?,?,?,?,?,?)", rows)

    loans, k = [], 0
    facilities = ["Term Loan", "Overdraft", "Trade Financing", "Revolving Credit", "Hire Purchase"]
    for cid, _name, seg, ind, _br, onboarded, risk in customers:
        for _ in range(rng.choices([0, 1, 2, 3], [35, 40, 18, 7])[0]):
            k += 1
            fac = rng.choice(facilities)
            approved = round(rng.lognormvariate(math.log(400_000 * SEGMENTS[seg][1] * INDUSTRIES[ind][1]), 0.7), -3)
            start = date.fromisoformat(onboarded) + timedelta(days=rng.randrange(0, max(1, (config.AS_OF - date.fromisoformat(onboarded)).days)))
            years = {"Term Loan": 7, "Overdraft": 1, "Trade Financing": 1, "Revolving Credit": 3, "Hire Purchase": 5}[fac]
            maturity = start + timedelta(days=365 * years)
            if maturity < config.AS_OF and fac in ("Overdraft", "Trade Financing", "Revolving Credit"):
                maturity = date(config.AS_OF.year + 1, start.month, min(start.day, 28))
            if maturity < config.AS_OF:
                status, outstanding = "Settled", 0.0
            else:
                p_bad = {"Low": 0.02, "Medium": 0.06, "High": 0.2}[risk]
                status = rng.choices(["Performing", "Watchlist", "Non-performing"], [1 - 1.6 * p_bad, p_bad, 0.6 * p_bad])[0]
                outstanding = round(approved * rng.uniform(0.2, 0.95), 2)
            rate = round({"Low": 4.6, "Medium": 5.4, "High": 6.8}[risk] + rng.uniform(-0.6, 0.9), 2)
            loans.append((f"L{k:05d}", cid, fac, approved, outstanding, rate, start.isoformat(), maturity.isoformat(), status))
    con.executemany("INSERT INTO loans VALUES (?,?,?,?,?,?,?,?,?)", loans)
    con.commit()
    counts = {t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
              for t in ("branches", "customers", "accounts", "transactions", "loans", "customer_contacts")}
    con.execute("VACUUM")
    con.close()
    path.unlink(missing_ok=True)
    tmp.rename(path)
    return counts


def content_hash(path: Path = config.DB_PATH) -> str:
    """SHA-256 over every table's rows in primary-key order. The file itself is not byte-identical across
    platforms (SQLite writes its own version into the header), but the data must be."""
    import hashlib

    h = hashlib.sha256()
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    tables = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name")]
    for t in tables:
        h.update(t.encode())
        for row in con.execute(f"SELECT * FROM {t} ORDER BY 1"):
            h.update(repr(row).encode())
    con.close()
    return h.hexdigest()


if __name__ == "__main__":
    import sys
    import time

    if "--hash" in sys.argv:
        print(content_hash())
    else:
        t = time.time()
        print(build(), f"{time.time() - t:.1f}s ->", config.DB_PATH)
        print("content sha256:", content_hash())
