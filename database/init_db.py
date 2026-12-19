import sqlite3
from pathlib import Path


SCHEMA = """
CREATE TABLE IF NOT EXISTS payrolls (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    period_start TEXT NOT NULL,
    period_end TEXT NOT NULL,
    payment_date TEXT,
    gross_amount NUMERIC NOT NULL,
    deductions_amount NUMERIC NOT NULL,
    net_amount NUMERIC NOT NULL,
    file_name TEXT NOT NULL,
    file_hash TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS payroll_concepts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    payroll_id INTEGER NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('perception', 'deduction')),
    code TEXT,
    name TEXT NOT NULL,
    quantity TEXT,
    amount NUMERIC NOT NULL,
    FOREIGN KEY (payroll_id) REFERENCES payrolls(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_payroll_period
ON payrolls(period_start, period_end);

CREATE TABLE IF NOT EXISTS budget_categories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS budget_envelopes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    month TEXT NOT NULL,
    category_id INTEGER NOT NULL,
    allocated_cents INTEGER NOT NULL CHECK (allocated_cents >= 0),
    UNIQUE (month, category_id),
    FOREIGN KEY (category_id) REFERENCES budget_categories(id)
);

CREATE TABLE IF NOT EXISTS expenses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    spent_on TEXT NOT NULL,
    category_id INTEGER NOT NULL,
    description TEXT NOT NULL,
    amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (category_id) REFERENCES budget_categories(id)
);

CREATE INDEX IF NOT EXISTS idx_expenses_date
ON expenses(spent_on, category_id);
"""


def init_db(database):
    database = Path(database)
    database.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(database) as connection:
        connection.executescript(SCHEMA)
        connection.executemany(
            "INSERT OR IGNORE INTO budget_categories (name) VALUES (?)",
            [
                ("Vivienda",),
                ("Comida",),
                ("Transporte",),
                ("Servicios",),
                ("Salud",),
                ("Ahorro",),
                ("Entretenimiento",),
                ("Otros",),
            ],
        )