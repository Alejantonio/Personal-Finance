import hashlib
import os
import secrets
import sqlite3
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path

from flask import Flask, flash, redirect, render_template, request, url_for
from werkzeug.utils import secure_filename

from database.init_db import init_db
from payroll.parser import parse_payroll


BASE_DIR = Path(__file__).resolve().parent
UPLOAD_DIR = BASE_DIR / "instance" / "uploads"
DATABASE = BASE_DIR / "instance" / "app.db"
DEFAULT_PAYROLL_FOLDER = Path(r"C:\Users\aleja\OneDrive\Recibos de nomina")
ALLOWED_EXTENSIONS = {".pdf"}
MAX_CONTENT_LENGTH = 10 * 1024 * 1024
CENT = Decimal("0.01")

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("FLASK_SECRET_KEY") or secrets.token_hex(32)
app.config["MAX_CONTENT_LENGTH"] = MAX_CONTENT_LENGTH
app.config["DATABASE"] = DATABASE
app.config["UPLOAD_FOLDER"] = UPLOAD_DIR
app.config["PAYROLL_FOLDER"] = Path(
    os.environ.get("PAYROLL_FOLDER", str(DEFAULT_PAYROLL_FOLDER))
)
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)


def get_db():
    connection = sqlite3.connect(app.config["DATABASE"])
    connection.row_factory = sqlite3.Row
    return connection


def allowed_file(filename):
    return Path(filename).suffix.lower() in ALLOWED_EXTENSIONS


def current_month():
    return date.today().strftime("%Y-%m")


def valid_month(value):
    try:
        return datetime.strptime(value, "%Y-%m").strftime("%Y-%m")
    except ValueError:
        return current_month()


def amount_to_cents(value, allow_zero=False):
    try:
        amount = Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)
    except (InvalidOperation, TypeError):
        raise ValueError("Escribe un importe válido.") from None
    if not amount.is_finite() or amount < 0 or (amount == 0 and not allow_zero):
        raise ValueError("El importe debe ser mayor que cero.")
    return int(amount * 100)


def cents_to_amount(cents):
    return Decimal(cents) / 100


def month_bounds(month):
    year, month_number = map(int, month.split("-"))
    next_month = date(year + (month_number == 12), month_number % 12 + 1, 1)
    return f"{month}-01", next_month.isoformat()


def budget_for_month(month):
    start_date, next_month = month_bounds(month)
    with get_db() as connection:
        income_row = connection.execute(
            """
            SELECT COALESCE(SUM(net_amount), 0)
            FROM payrolls
            WHERE COALESCE(payment_date, period_end) >= ?
              AND COALESCE(payment_date, period_end) < ?
            """,
            (start_date, next_month),
        ).fetchone()
        categories = connection.execute(
            """
            SELECT c.id, c.name,
                   COALESCE(b.allocated_cents, 0) AS allocated_cents,
                   COALESCE(SUM(e.amount_cents), 0) AS spent_cents
            FROM budget_categories c
            LEFT JOIN budget_envelopes b
                ON b.category_id = c.id AND b.month = ?
            LEFT JOIN expenses e
                ON e.category_id = c.id
                AND e.spent_on >= ? AND e.spent_on < ?
            GROUP BY c.id, c.name, b.allocated_cents
            ORDER BY c.name COLLATE NOCASE
            """,
            (month, start_date, next_month),
        ).fetchall()
        expenses = connection.execute(
            """
            SELECT e.id, e.spent_on, e.description, e.amount_cents, c.name AS category
            FROM expenses e
            JOIN budget_categories c ON c.id = e.category_id
            WHERE e.spent_on >= ? AND e.spent_on < ?
            ORDER BY e.spent_on DESC, e.id DESC
            """,
            (start_date, next_month),
        ).fetchall()

    income_cents = int(
        (Decimal(str(income_row[0])) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    )
    budget_rows = [
        {
            **dict(row),
            "allocated": cents_to_amount(row["allocated_cents"]),
            "spent": cents_to_amount(row["spent_cents"]),
            "remaining": cents_to_amount(row["allocated_cents"] - row["spent_cents"]),
        }
        for row in categories
    ]
    allocated_cents = sum(row["allocated_cents"] for row in categories)
    spent_cents = sum(row["spent_cents"] for row in categories)

    return {
        "month": month,
        "income": cents_to_amount(income_cents),
        "allocated": cents_to_amount(allocated_cents),
        "spent": cents_to_amount(spent_cents),
        "unassigned": cents_to_amount(income_cents - allocated_cents),
        "categories": budget_rows,
        "expenses": expenses,
    }


def import_payroll(file_bytes, filename):
    document_hash = hashlib.sha256(file_bytes).hexdigest()

    with get_db() as connection:
        duplicate = connection.execute(
            "SELECT id FROM payrolls WHERE file_hash = ?", (document_hash,)
        ).fetchone()
    if duplicate:
        return None

    parsed = parse_payroll(file_bytes)
    if not parsed["period_start"] or not parsed["period_end"]:
        raise ValueError("No se encontro el periodo de nomina en el PDF.")

    stored_name = f"{document_hash[:16]}-{secure_filename(filename)}"
    stored_path = Path(app.config["UPLOAD_FOLDER"]) / stored_name
    stored_path.parent.mkdir(parents=True, exist_ok=True)
    stored_path.write_bytes(file_bytes)

    try:
        with get_db() as connection:
            cursor = connection.execute(
                """
                INSERT INTO payrolls (
                    period_start, period_end, payment_date, gross_amount,
                    deductions_amount, net_amount, file_name, file_hash
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    parsed["period_start"],
                    parsed["period_end"],
                    parsed["payment_date"],
                    float(parsed["gross_amount"]),
                    float(parsed["deductions_amount"]),
                    float(parsed["net_amount"]),
                    stored_name,
                    document_hash,
                ),
            )
            payroll_id = cursor.lastrowid
            connection.executemany(
                """
                INSERT INTO payroll_concepts (
                    payroll_id, kind, code, name, quantity, amount
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        payroll_id,
                        concept["kind"],
                        concept["code"],
                        concept["name"],
                        concept["quantity"],
                        float(concept["amount"]),
                    )
                    for concept in parsed["concepts"]
                ],
            )
    except Exception:
        stored_path.unlink(missing_ok=True)
        raise

    return payroll_id


def sync_payroll_folder():
    folder = Path(app.config["PAYROLL_FOLDER"])
    result = {"imported": 0, "checked": 0, "errors": []}

    if not folder.is_dir():
        result["errors"].append(
            f"No se encuentra la carpeta configurada de nóminas: {folder}"
        )
        return result

    for path in sorted(folder.rglob("*")):
        if not path.is_file() or not allowed_file(path.name):
            continue
        result["checked"] += 1
        try:
            if import_payroll(path.read_bytes(), path.name) is not None:
                result["imported"] += 1
        except Exception as error:
            result["errors"].append(f"{path.name}: {error}")

    return result


@app.get("/")
def dashboard():
    sync_result = sync_payroll_folder()
    month = valid_month(request.args.get("month", current_month()))
    budget = budget_for_month(month)
    month_date = date.fromisoformat(f"{month}-01")
    previous_month_date = (
        date(month_date.year - 1, 12, 1)
        if month_date.month == 1
        else date(month_date.year, month_date.month - 1, 1)
    )
    next_month_date = (
        date(month_date.year + 1, 1, 1)
        if month_date.month == 12
        else date(month_date.year, month_date.month + 1, 1)
    )
    with get_db() as connection:
        payrolls = connection.execute(
            """
            SELECT id, period_start, period_end, payment_date, gross_amount,
                   deductions_amount, net_amount
            FROM payrolls
            ORDER BY period_start DESC
            """
        ).fetchall()
        totals = connection.execute(
            """
            SELECT COALESCE(SUM(gross_amount), 0) AS gross,
                   COALESCE(SUM(deductions_amount), 0) AS deductions,
                   COALESCE(SUM(net_amount), 0) AS net
            FROM payrolls
            """
        ).fetchone()
    return render_template(
        "index.html",
        payrolls=payrolls,
        totals=totals,
        sync_result=sync_result,
        budget=budget,
        previous_month=previous_month_date.strftime("%Y-%m"),
        next_month=next_month_date.strftime("%Y-%m"),
        default_expense_date=(
            date.today().isoformat()
            if date.today().strftime("%Y-%m") == month
            else f"{month}-01"
        ),
    )


@app.post("/budget/categories")
def add_budget_category():
    month = valid_month(request.form.get("month", current_month()))
    name = request.form.get("name", "").strip()
    if not name or len(name) > 40:
        flash("El nombre de la categoría debe tener entre 1 y 40 caracteres.", "error")
    else:
        try:
            with get_db() as connection:
                connection.execute(
                    "INSERT INTO budget_categories (name) VALUES (?)", (name,)
                )
            flash(f"Se agregó la categoría {name}.", "success")
        except sqlite3.IntegrityError:
            flash("Ya existe una categoría con ese nombre.", "error")
    return redirect(url_for("dashboard", month=month))


@app.post("/budget/allocations")
def save_budget_allocation():
    month = valid_month(request.form.get("month", current_month()))
    try:
        category_id = int(request.form.get("category_id", ""))
        allocated_cents = amount_to_cents(
            request.form.get("amount", ""), allow_zero=True
        )
        with get_db() as connection:
            category = connection.execute(
                "SELECT id, name FROM budget_categories WHERE id = ?",
                (category_id,),
            ).fetchone()
            if category is None:
                raise ValueError("Selecciona una categoría válida.")
            current = connection.execute(
                """
                SELECT allocated_cents FROM budget_envelopes
                WHERE month = ? AND category_id = ?
                """,
                (month, category_id),
            ).fetchone()
            current_cents = current["allocated_cents"] if current else 0
            income_cents = connection.execute(
                """
                SELECT COALESCE(SUM(net_amount), 0) FROM payrolls
                WHERE substr(COALESCE(payment_date, period_end), 1, 7) = ?
                """,
                (month,),
            ).fetchone()[0]
            allocated_total = connection.execute(
                "SELECT COALESCE(SUM(allocated_cents), 0) FROM budget_envelopes WHERE month = ?",
                (month,),
            ).fetchone()[0]
            income_cents = int(
                (Decimal(str(income_cents)) * 100).quantize(
                    Decimal("1"), rounding=ROUND_HALF_UP
                )
            )
            if allocated_cents - current_cents > income_cents - allocated_total:
                raise ValueError("No puedes asignar más dinero del ingreso neto disponible.")
            connection.execute(
                """
                INSERT INTO budget_envelopes (month, category_id, allocated_cents)
                VALUES (?, ?, ?)
                ON CONFLICT(month, category_id)
                DO UPDATE SET allocated_cents = excluded.allocated_cents
                """,
                (month, category_id, allocated_cents),
            )
        flash(f"Presupuesto actualizado: {category['name']}.", "success")
    except (ValueError, TypeError) as error:
        flash(str(error), "error")
    return redirect(url_for("dashboard", month=month))


@app.post("/budget/expenses")
def add_budget_expense():
    month = valid_month(request.form.get("month", current_month()))
    spent_on = request.form.get("spent_on", "").strip()
    description = request.form.get("description", "").strip()
    try:
        category_id = int(request.form.get("category_id", ""))
        amount_cents = amount_to_cents(request.form.get("amount", ""))
        expense_date = date.fromisoformat(spent_on)
        if expense_date.strftime("%Y-%m") != month:
            raise ValueError("La fecha del gasto debe pertenecer al mes seleccionado.")
        if not description or len(description) > 120:
            raise ValueError("La descripción debe tener entre 1 y 120 caracteres.")
        with get_db() as connection:
            category = connection.execute(
                "SELECT id FROM budget_categories WHERE id = ?", (category_id,)
            ).fetchone()
            if category is None:
                raise ValueError("Selecciona una categoría válida.")
            connection.execute(
                """
                INSERT INTO expenses (spent_on, category_id, description, amount_cents)
                VALUES (?, ?, ?, ?)
                """,
                (spent_on, category_id, description, amount_cents),
            )
        flash("Gasto agregado al sobre.", "success")
    except (ValueError, TypeError) as error:
        flash(str(error), "error")
    return redirect(url_for("dashboard", month=month))


@app.get("/payroll/upload")
def upload_payroll():
    return render_template("pages/upload_payroll.html")


@app.post("/payroll/upload")
def process_payroll():
    file = request.files.get("payroll")
    if not file or not file.filename:
        return render_template(
            "pages/upload_payroll.html",
            error="Selecciona un recibo de nomina en PDF.",
        )
    if not allowed_file(file.filename):
        return render_template(
            "pages/upload_payroll.html",
            error="Solo se permiten archivos PDF.",
        )

    original_name = secure_filename(file.filename)
    file_bytes = file.read()
    if not file_bytes:
        return render_template(
            "pages/upload_payroll.html",
            error="El archivo seleccionado está vacío.",
        )

    try:
        payroll_id = import_payroll(file_bytes, original_name)
    except Exception as error:
        return render_template(
            "pages/upload_payroll.html",
            error=f"No se pudo importar el recibo: {error}",
        )
    if payroll_id is None:
        return render_template(
            "pages/upload_payroll.html",
            error="Este recibo ya fue importado.",
        )

    return redirect(url_for("payroll_detail", payroll_id=payroll_id))


@app.get("/payroll/<int:payroll_id>")
def payroll_detail(payroll_id):
    with get_db() as connection:
        payroll = connection.execute(
            "SELECT * FROM payrolls WHERE id = ?", (payroll_id,)
        ).fetchone()
        if payroll is None:
            return "Recibo no encontrado", 404
        concepts = connection.execute(
            """
            SELECT kind, code, name, quantity, amount
            FROM payroll_concepts
            WHERE payroll_id = ?
            ORDER BY id
            """,
            (payroll_id,),
        ).fetchall()
    return render_template("pages/payroll_detail.html", payroll=payroll, concepts=concepts)


init_db(app.config["DATABASE"])


if __name__ == "__main__":
    app.run(debug=True)