"""Transaction CSV pipeline.

Usage: python pipeline.py INPUT_CSV OUTPUT_CSV

Reads a CSV file with the columns ``name,date,amount`` and writes a cleaned
copy with ISO dates and two‑decimal amounts. Invalid rows are skipped with a
warning.
"""

import csv
import sys
from datetime import datetime

HEADER = ["name", "date", "amount"]
# Supported date formats
DATE_FORMATS = ["%Y-%m-%d", "%d/%m/%Y", "%d %b %Y"]


def parse_date(text: str) -> str | None:
    """Return the date as ``YYYY-MM-DD`` or ``None`` if it cannot be parsed.

    The function tries each format in :data:`DATE_FORMATS`.  ``%b`` accepts
    month abbreviations in any case.
    """
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return None


def parse_amount(text: str) -> str | None:
    """Return the amount formatted with two decimal places or ``None``.

    ``text`` is stripped before conversion.  ``float`` accepts both ``.`` and
    ``-``.  The result is formatted with ``%.2f``.
    """
    try:
        return f"{float(text):.2f}"
    except ValueError:
        return None


def read_rows(path: str):
    """Read the input file and return the data rows as lists of strings.

    The function skips blank lines (empty or containing only whitespace) and
    looks for the first non‑blank line as the header.  The header is stripped
    of surrounding whitespace and must match :data:`HEADER`.
    """
    try:
        with open(path, newline="", encoding="utf-8") as f:
            reader = csv.reader(f)
            rows = []
            header_found = False
            for lineno, row in enumerate(reader, start=1):
                # Skip completely empty rows
                if not row or all(cell.strip() == "" for cell in row):
                    continue
                # Strip whitespace around each cell
                row = [cell.strip() for cell in row]
                if not header_found:
                    if row != HEADER:
                        raise ValueError(f"unexpected header: {row}")
                    header_found = True
                    continue
                # After header, skip blank lines but keep all other rows
                if not row or all(cell == "" for cell in row):
                    continue
                rows.append(row)
            if not header_found:
                raise ValueError("header not found")
            return rows
    except OSError as e:
        raise


def clean_rows(rows):
    """Validate and normalise rows. Invalid rows are skipped with a warning."""
    cleaned = []
    for number, row in enumerate(rows, start=2):  # header is line 1
        if len(row) != 3 or any(cell == "" for cell in row):
            print(f"warning: row {number}: expected 3 non-empty fields", file=sys.stderr)
            continue
        name, date_text, amount_text = row
        date = parse_date(date_text)
        amount = parse_amount(amount_text)
        if date is None:
            print(f"warning: row {number}: invalid date {date_text!r}", file=sys.stderr)
            continue
        if amount is None:
            print(f"warning: row {number}: invalid amount {amount_text!r}", file=sys.stderr)
            continue
        cleaned.append([name, date, amount])
    return cleaned


def write_rows(path, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(HEADER)
        writer.writerows(rows)


def main(argv):
    if len(argv) != 3:
        print("usage: python pipeline.py INPUT_CSV OUTPUT_CSV", file=sys.stderr)
        return 1
    try:
        rows = read_rows(argv[1])
    except (OSError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    write_rows(argv[2], clean_rows(rows))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
