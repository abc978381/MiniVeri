"""Transaction CSV pipeline.

Usage: python pipeline.py INPUT_CSV OUTPUT_CSV

Reads a CSV file with the columns name,date,amount and writes a cleaned copy
with ISO dates and two-decimal amounts. Invalid rows are skipped with a warning.
"""
import csv
import sys
from datetime import datetime

HEADER = ["name", "date", "amount"]
# Updated date formats: ISO, DD/MM/YYYY, DD Mon YYYY
DATE_FORMATS = ["%Y-%m-%d", "%d/%m/%Y", "%d %b %Y"]


def parse_date(text: str) -> str | None:
    """Return the date as YYYY-MM-DD, or None if it cannot be parsed."""
    for date_format in DATE_FORMATS:
        try:
            return datetime.strptime(text, date_format).strftime("%Y-%m-%d")
        except ValueError:
            pass
    return None


def parse_amount(text: str) -> str | None:
    """Return the amount with two decimal places, or None if it is not a number."""
    try:
        return "%.2f" % float(text)
    except ValueError:
        return None


def read_rows(path: str):
    """Read the input file and return the data rows as tuples of (line_number, row)."""
    with open(path, encoding="utf-8") as f:
        lines = f.readlines()
    if not lines:
        raise ValueError("input file is empty")

    header = None
    rows = []
    for idx, line in enumerate(lines, start=1):
        if line.strip() == "":
            # Skip blank lines anywhere
            continue
        # Parse the line using csv.reader to handle quoted fields
        parsed = next(csv.reader([line]))
        # Strip whitespace around each field
        parsed = [field.strip() for field in parsed]
        if header is None:
            # First non-blank line is the header
            header = parsed
            if header != HEADER:
                raise ValueError(f"unexpected header: {header}")
            continue
        # Data row
        rows.append((idx, parsed))
    return rows


def clean_rows(rows):
    """Validate and normalise rows. Invalid rows are skipped with a warning."""
    cleaned = []
    for line_number, row in rows:
        if len(row) != 3 or "" in row:
            print(f"warning: row {line_number}: expected 3 non-empty fields", file=sys.stderr)
            continue
        name, date_text, amount_text = row
        date = parse_date(date_text)
        amount = parse_amount(amount_text)
        if date is None:
            print(f"warning: row {line_number}: invalid date {date_text!r}", file=sys.stderr)
            continue
        if amount is None:
            print(f"warning: row {line_number}: invalid amount {amount_text!r}", file=sys.stderr)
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
