import io
import re
from decimal import Decimal, InvalidOperation

from pypdf import PdfReader


AMOUNT_PATTERN = r"\$?\s*((?:\d{1,3}(?:,\d{3})*|\d+)\.\d{2})"


def parse_amount(value):
    if not value:
        return Decimal("0")
    try:
        return Decimal(value.replace(",", "").replace("$", "").strip())
    except InvalidOperation:
        return Decimal("0")


def search_amount(text, label):
    match = re.search(
        rf"{re.escape(label)}\s*:\s*{AMOUNT_PATTERN}",
        text,
        flags=re.IGNORECASE,
    )
    return parse_amount(match.group(1)) if match else Decimal("0")


def parse_payroll(file_bytes):
    reader = PdfReader(io.BytesIO(file_bytes))
    text = "\n".join((page.extract_text() or "") for page in reader.pages)
    lines = text.splitlines()

    period_match = re.search(
        r"PERIODO:\s*DEL\s*(\d{4}-\d{2}-\d{2})\s*AL\s*(\d{4}-\d{2}-\d{2})",
        text,
        flags=re.IGNORECASE,
    )
    payment_match = re.search(
        r"FECHA DE PAGO:\s*(\d{4}-\d{2}-\d{2})",
        text,
        flags=re.IGNORECASE,
    )

    gross_amount = search_amount(text, "TOTAL DE PERCEPCIONES")
    deductions_amount = search_amount(text, "TOTAL DE DEDUCCIONES")
    net_amount = search_amount(text, "NETO A PAGAR")

    concept_headers = [
        index
        for index, line in enumerate(lines)
        if re.search(r"CONCEPTO\s+DATO\s+IMPORTE", line, flags=re.IGNORECASE)
    ]
    deductions_start = concept_headers[1] if len(concept_headers) >= 2 else len(lines)

    concepts = []
    concept_pattern = re.compile(
        r"^\s*(\d{3})\s+(.+?)\s+(?:\d+(?:[.,]\d+)?\s*)?"
        r"\$?\s*((?:\d{1,3}(?:,\d{3})*|\d+)\.\d{2})\s*$"
    )

    for index, line in enumerate(lines):
        match = concept_pattern.match(line)
        if not match:
            continue
        code, name_and_quantity, amount_text = match.groups()
        name_and_quantity = name_and_quantity.strip()
        quantity_match = re.search(r"\s+([0-9]+(?:[.,][0-9]+))$", name_and_quantity)
        quantity = quantity_match.group(1) if quantity_match else None
        if quantity:
            name = name_and_quantity[: quantity_match.start()].strip()
        else:
            name = name_and_quantity

        kind = "deduction" if index > deductions_start else "perception"
        concepts.append(
            {
                "kind": kind,
                "code": code,
                "name": name,
                "quantity": quantity,
                "amount": parse_amount(amount_text),
            }
        )

    return {
        "period_start": period_match.group(1) if period_match else None,
        "period_end": period_match.group(2) if period_match else None,
        "payment_date": payment_match.group(1) if payment_match else None,
        "gross_amount": gross_amount,
        "deductions_amount": deductions_amount,
        "net_amount": net_amount,
        "concepts": concepts,
    }
