import sqlite3
from decimal import Decimal
from pathlib import Path

import app as app_module
from database.init_db import init_db
from payroll.parser import parse_payroll


def test_all_payroll_pdfs_parse_period_and_totals():
    payroll_folder = Path(r"C:\Users\aleja\OneDrive\Recibos de nomina")
    pdf_files = list(payroll_folder.rglob("*.pdf"))

    assert pdf_files

    for pdf_file in pdf_files:
        parsed = parse_payroll(pdf_file.read_bytes())

        assert parsed["period_start"]
        assert parsed["period_end"]
        assert parsed["gross_amount"] > 0
        assert parsed["deductions_amount"] > 0
        assert parsed["net_amount"] > 0
        assert parsed["concepts"]


def test_dashboard_imports_new_pdfs_once_and_updates_totals(tmp_path, monkeypatch):
    database = tmp_path / "finance.db"
    upload_folder = tmp_path / "uploads"
    payroll_folder = tmp_path / "payrolls"
    nested_folder = payroll_folder / "new"
    nested_folder.mkdir(parents=True)
    init_db(database)
    monkeypatch.setitem(app_module.app.config, "DATABASE", database)
    monkeypatch.setitem(app_module.app.config, "UPLOAD_FOLDER", upload_folder)
    monkeypatch.setitem(app_module.app.config, "PAYROLL_FOLDER", payroll_folder)

    def fake_parser(file_bytes):
        amount = Decimal(str(int(file_bytes.decode())))
        return {
            "period_start": "2026-01-01",
            "period_end": "2026-01-15",
            "payment_date": "2026-01-15",
            "gross_amount": amount,
            "deductions_amount": amount / 10,
            "net_amount": amount * Decimal("0.9"),
            "concepts": [],
        }

    monkeypatch.setattr(app_module, "parse_payroll", fake_parser)
    (payroll_folder / "old.pdf").write_bytes(b"100")
    (nested_folder / "latest.pdf").write_bytes(b"200")

    client = app_module.app.test_client()
    first_response = client.get("/")
    assert first_response.status_code == 200
    assert b"Se agregaron 2 n" in first_response.data

    (payroll_folder / "duplicate.pdf").write_bytes(b"100")
    (nested_folder / "newest.pdf").write_bytes(b"300")
    second_response = client.get("/")
    assert second_response.status_code == 200
    assert b"Se agregaron 1 n" in second_response.data

    with sqlite3.connect(database) as connection:
        count = connection.execute("SELECT COUNT(*) FROM payrolls").fetchone()[0]
        totals = connection.execute(
            "SELECT SUM(gross_amount), SUM(net_amount) FROM payrolls"
        ).fetchone()

    assert count == 3
    assert totals == (600, 540)
