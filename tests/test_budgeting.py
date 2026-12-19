import sqlite3
from decimal import Decimal

import app as app_module
from database.init_db import init_db


def test_monthly_envelopes_use_payroll_income_and_subtract_expenses(tmp_path, monkeypatch):
    database = tmp_path / "finance.db"
    payroll_folder = tmp_path / "payrolls"
    payroll_folder.mkdir()
    init_db(database)
    monkeypatch.setitem(app_module.app.config, "DATABASE", database)
    monkeypatch.setitem(app_module.app.config, "PAYROLL_FOLDER", payroll_folder)

    with sqlite3.connect(database) as connection:
        connection.executemany(
            """
            INSERT INTO payrolls (
                period_start, period_end, payment_date, gross_amount,
                deductions_amount, net_amount, file_name, file_hash
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    "2026-12-01",
                    "2026-12-15",
                    "2026-12-15",
                    12000,
                    2000,
                    10000,
                    "december.pdf",
                    "december-hash",
                ),
                (
                    "2026-11-16",
                    "2026-11-30",
                    "2026-11-30",
                    8000,
                    1000,
                    7000,
                    "november.pdf",
                    "november-hash",
                ),
            ],
        )
        category_id = connection.execute(
            "SELECT id FROM budget_categories WHERE name = 'Comida'"
        ).fetchone()[0]

    client = app_module.app.test_client()
    response = client.get("/?month=2026-12")
    assert response.status_code == 200
    assert b"$10000.00 MXN" in response.data

    allocation_response = client.post(
        "/budget/allocations",
        data={"month": "2026-12", "category_id": category_id, "amount": "5000"},
    )
    assert allocation_response.status_code == 302

    expense_response = client.post(
        "/budget/expenses",
        data={
            "month": "2026-12",
            "spent_on": "2026-12-18",
            "category_id": category_id,
            "description": "Supermercado",
            "amount": "1200.50",
        },
    )
    assert expense_response.status_code == 302

    budget = app_module.budget_for_month("2026-12")
    food_envelope = next(
        category for category in budget["categories"] if category["id"] == category_id
    )
    assert budget["income"] == Decimal("10000")
    assert budget["allocated"] == Decimal("5000")
    assert budget["unassigned"] == Decimal("5000")
    assert budget["spent"] == Decimal("1200.5")
    assert food_envelope["remaining"] == Decimal("3799.5")

    allocation_overflow = client.post(
        "/budget/allocations",
        data={"month": "2026-12", "category_id": category_id, "amount": "11000"},
        follow_redirects=True,
    )
    assert b"No puedes asignar m\xc3\xa1s dinero" in allocation_overflow.data
    assert app_module.budget_for_month("2026-12")["allocated"] == Decimal("5000")
