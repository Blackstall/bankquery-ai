"""Semantic layer: which tables may be queried, what each column means, and the business vocabulary.

The same definitions drive the LLM prompt, the SQL guard (allowed tables and columns), the UI schema browser and
the database authorizer, so they cannot drift apart.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from functools import lru_cache

from . import config


@dataclass(frozen=True)
class Column:
    name: str
    type: str
    description: str
    values: tuple[str, ...] = ()  # allowed categorical values, shown to the model


@dataclass(frozen=True)
class Table:
    name: str
    description: str
    columns: tuple[Column, ...]
    joins: tuple[str, ...] = field(default=())


TABLES: tuple[Table, ...] = (
    Table("branches", "Bank branches. One row per branch.", (
        Column("branch_id", "TEXT", "Branch id, e.g. BR01"),
        Column("branch_name", "TEXT", "Branch name"),
        Column("state", "TEXT", "Malaysian state or federal territory", ("Kuala Lumpur", "Selangor", "Penang", "Johor", "Perak",
               "Negeri Sembilan", "Kedah", "Melaka", "Pahang", "Kelantan", "Sabah", "Sarawak")),
        Column("region", "TEXT", "Region", ("Central", "Northern", "Southern", "East Coast", "East Malaysia")),
    )),
    Table("customers", "Business (corporate banking) customers. One row per company.", (
        Column("customer_id", "TEXT", "Customer id, e.g. C00001"),
        Column("company_name", "TEXT", "Registered company name"),
        Column("segment", "TEXT", "Customer segment by size", ("SME", "Commercial", "Corporate")),
        Column("industry", "TEXT", "Industry", ("Manufacturing", "Wholesale and Retail Trade", "Construction",
               "Logistics and Transport", "Agriculture and Plantation", "Oil and Gas Services", "Information Technology",
               "Healthcare", "Hospitality and Tourism", "Real Estate", "Professional Services", "Education")),
        Column("branch_id", "TEXT", "Home branch (branches.branch_id)"),
        Column("onboarded_date", "TEXT", "Date the customer joined the bank, YYYY-MM-DD"),
        Column("risk_rating", "TEXT", "Internal risk rating", ("Low", "Medium", "High")),
    ), ("customers.branch_id = branches.branch_id",)),
    Table("accounts", "Deposit accounts. A customer can have several.", (
        Column("account_id", "TEXT", "Account number"),
        Column("customer_id", "TEXT", "Owner (customers.customer_id)"),
        Column("product", "TEXT", "Account product", ("Current Account", "Foreign Currency Account", "Fixed Deposit")),
        Column("currency", "TEXT", "Account currency", ("MYR", "USD", "SGD", "CNY")),
        Column("opened_date", "TEXT", "Date opened, YYYY-MM-DD"),
        Column("status", "TEXT", "Account status", ("Active", "Dormant", "Closed")),
        Column("balance_myr", "REAL", "Current balance converted to MYR"),
    ), ("accounts.customer_id = customers.customer_id",)),
    Table("transactions", "Payments in and out of current and foreign-currency accounts, Jan 2025 to Nov 2026.", (
        Column("txn_id", "TEXT", "Transaction id"),
        Column("account_id", "TEXT", "Account (accounts.account_id)"),
        Column("txn_date", "TEXT", "Transaction date, YYYY-MM-DD"),
        Column("amount_myr", "REAL", "Amount in MYR, always positive; use direction for in/out"),
        Column("direction", "TEXT", "Credit = money in, Debit = money out", ("Credit", "Debit")),
        Column("txn_type", "TEXT", "Purpose of the payment", ("Customer Collection", "Supplier Payment", "Payroll", "Tax Payment",
               "Loan Repayment", "Utility and Bill Payment", "Inter-account Transfer", "Trade Settlement")),
        Column("channel", "TEXT", "Payment channel", ("DuitNow", "IBG", "RENTAS", "Cheque", "JomPAY", "Telegraphic Transfer")),
        Column("counterparty_country", "TEXT", "ISO country of the other party; MY = domestic"),
        Column("status", "TEXT", "Processing status", ("Completed", "Failed", "Reversed")),
    ), ("transactions.account_id = accounts.account_id",)),
    Table("loans", "Credit facilities.", (
        Column("loan_id", "TEXT", "Facility id"),
        Column("customer_id", "TEXT", "Borrower (customers.customer_id)"),
        Column("facility_type", "TEXT", "Facility type", ("Term Loan", "Overdraft", "Trade Financing", "Revolving Credit", "Hire Purchase")),
        Column("approved_amount_myr", "REAL", "Approved limit in MYR"),
        Column("outstanding_myr", "REAL", "Outstanding balance in MYR at the as-of date"),
        Column("interest_rate_pct", "REAL", "Interest rate, percent per year"),
        Column("start_date", "TEXT", "Start date, YYYY-MM-DD"),
        Column("maturity_date", "TEXT", "Maturity date, YYYY-MM-DD"),
        Column("status", "TEXT", "Facility status", ("Performing", "Watchlist", "Non-performing", "Settled")),
    ), ("loans.customer_id = customers.customer_id",)),
)

# Present in the database but never queryable (personal data). The guard and the authorizer both enforce this.
RESTRICTED_TABLES = frozenset({"customer_contacts"})

JOIN_PATHS = ("transactions.account_id = accounts.account_id; accounts.customer_id = customers.customer_id; "
              "loans.customer_id = customers.customer_id; customers.branch_id = branches.branch_id")

ALLOWED: dict[str, frozenset[str]] = {t.name: frozenset(c.name for c in t.columns) for t in TABLES}

GLOSSARY = [
    f"Today is {config.AS_OF.isoformat()}. 'This month' = {config.AS_OF:%Y-%m}; 'last month' = the month before; "
    f"'this year' = {config.AS_OF.year}; 'last year' = {config.AS_OF.year - 1}. Data starts {config.DATA_START.isoformat()}.",
    "Unless the question says otherwise, count only transactions with status = 'Completed'.",
    "Transaction value = SUM(amount_myr). Transaction volume = COUNT(*) of transactions.",
    "Corporate transactions = all transactions in this database (every customer is a business), unless the question "
    "names the segment 'Corporate'.",
    "Inflow = direction 'Credit'; outflow = direction 'Debit'. Cross-border = counterparty_country <> 'MY'.",
    "Months: strftime('%Y-%m', txn_date). Quarters: strftime('%Y', d) || '-Q' || ((CAST(strftime('%m', d) AS INTEGER) + 2) / 3).",
    "Non-performing loans (NPL) = loans.status = 'Non-performing'. Active loans = status <> 'Settled'.",
    "NPL ratio (%) = 100.0 * non-performing loans / active loans, i.e. ROUND(100.0 * SUM(l.status = 'Non-performing') "
    "/ COUNT(*), 2) over loans WHERE status <> 'Settled'.",
    "Round money to 2 decimals. Give readable column names with AS.",
]


@lru_cache(maxsize=1)
def sample_counts() -> dict[str, int]:
    try:
        con = sqlite3.connect(f"file:{config.DB_PATH}?mode=ro", uri=True)
        out = {t.name: con.execute(f"SELECT COUNT(*) FROM {t.name}").fetchone()[0] for t in TABLES}
        con.close()
        return out
    except sqlite3.Error:
        return {}


def prompt_schema() -> str:
    """Compact schema for the LLM: CREATE TABLE lines with a comment per column and the allowed values."""
    parts = []
    for t in TABLES:
        cols = []
        for i, c in enumerate(t.columns):
            vals = f" Values: {', '.join(repr(v) for v in c.values)}." if c.values else ""
            comma = "," if i < len(t.columns) - 1 else ""
            cols.append(f"  {c.name} {c.type}{comma} -- {c.description}.{vals}")
        joins = f"\n-- join: {'; '.join(t.joins)}" if t.joins else ""
        parts.append(f"-- {t.description}{joins}\nCREATE TABLE {t.name} (\n" + "\n".join(cols) + "\n);")
    return "\n\n".join(parts)


def as_dict() -> list[dict]:
    counts = sample_counts()
    return [{"name": t.name, "description": t.description, "rows": counts.get(t.name),
             "columns": [{"name": c.name, "type": c.type, "description": c.description, "values": list(c.values)} for c in t.columns]}
            for t in TABLES]
