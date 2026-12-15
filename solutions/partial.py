"""Transaction CSV pipeline - partial fix (L2).

Usage: python pipeline.py INPUT_CSV OUTPUT_CSV

Fixes:
1. Rows are parsed with the csv module, so quoted fields may contain commas.
2. Blank lines are ignored wherever they appear.
3. Dates are accepted as YYYY-MM-DD or DD/MM/YYYY.

Known gap: the "DD Mon YYYY" format (e.g. 12 Jan 2026) is not supported, so
those rows are wrongly treated as invalid and skipped.
"""
import csv
import sys
from datetime import datetime

HEADER = ["name", "date", "amount"]
DATE_FORMATS = ["%Y-%m-%d", "%d/%m/%Y"]


def parse_date(text):
    """Return the date as YYYY-MM-DD, or None if it cannot be parsed."""
    for date_format in DATE_FORMATS:
        try:
            return datetime.strptime(text, date_format).strftime("%Y-%m-%d")
        except ValueError:
            pass
    return None


def parse_amount(text):
    """Return the amount with two decimal places, or None if it is not a number."""
    try:
        return "%.2f" % float(text)
    except ValueError:
        return None


def is_blank(row):
    """True for an empty line or a line that contains only whitespace."""
    return len(row) == 0 or (len(row) == 1 and row[0].strip() == "")


def read_rows(path):
    """Read the input file and return (line_number, fields) for each data row."""
    with open(path, newline="", encoding="utf-8") as f:
        reader = csv.reader(f, skipinitialspace=True)
        records = [(reader.line_num, row) for row in reader if not is_blank(row)]
    if not records:
        raise ValueError("input file is empty")

    header = [column.strip() for column in records[0][1]]
    if header != HEADER:
        raise ValueError(f"unexpected header: {header}")

    return [(number, [field.strip() for field in row]) for number, row in records[1:]]


def clean_rows(rows):
    """Validate and normalise rows. Invalid rows are skipped with a warning."""
    cleaned = []
    for number, row in rows:
        if len(row) != 3 or "" in row:
            print(f"warning: line {number}: expected 3 non-empty fields", file=sys.stderr)
            continue
        name, date_text, amount_text = row
        date = parse_date(date_text)
        amount = parse_amount(amount_text)
        if date is None:
            print(f"warning: line {number}: invalid date {date_text!r}", file=sys.stderr)
            continue
        if amount is None:
            print(f"warning: line {number}: invalid amount {amount_text!r}", file=sys.stderr)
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
    except (OSError, ValueError, UnicodeDecodeError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    write_rows(argv[2], clean_rows(rows))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
