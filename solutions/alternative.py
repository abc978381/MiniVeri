"""Transaction CSV pipeline - alternative correct solution.

Usage: python pipeline.py INPUT_CSV OUTPUT_CSV

This solves the same task as the reference solution but in a deliberately
different way, so we can check that a verifier tests behaviour rather than
implementation details:

- lines are split into fields by a small hand-written parser (no csv module),
- dates are recognised with regular expressions (no strptime),
- amounts are handled with Decimal (no float),
- every output field is quoted, which is still valid CSV.
"""
import re
import sys
from datetime import date
from decimal import Decimal, InvalidOperation

MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}
ISO_DATE = re.compile(r"^(\d{4})-(\d{1,2})-(\d{1,2})$")
SLASH_DATE = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{4})$")
TEXT_DATE = re.compile(r"^(\d{1,2}) ([A-Za-z]{3}) (\d{4})$")
AMOUNT = re.compile(r"^-?\d+(\.\d{1,2})?$")


def split_line(line):
    """Split one CSV line into fields, respecting double quotes."""
    fields = []
    current = ""
    in_quotes = False
    i = 0
    while i < len(line):
        char = line[i]
        if in_quotes:
            if char == '"' and i + 1 < len(line) and line[i + 1] == '"':
                current += '"'  # escaped quote
                i += 1
            elif char == '"':
                in_quotes = False
            else:
                current += char
        elif char == '"' and current.strip() == "":
            in_quotes = True
            current = ""
        elif char == ",":
            fields.append(current)
            current = ""
        else:
            current += char
        i += 1
    fields.append(current)
    return [field.strip() for field in fields]


def to_iso_date(text):
    """Return YYYY-MM-DD for a supported date string, otherwise None."""
    match = ISO_DATE.match(text)
    if match:
        year, month, day = match.groups()
    else:
        match = SLASH_DATE.match(text)
        if match:
            day, month, year = match.groups()
        else:
            match = TEXT_DATE.match(text)
            if not match or match.group(2).lower() not in MONTHS:
                return None
            day, month, year = match.group(1), MONTHS[match.group(2).lower()], match.group(3)
    try:
        return date(int(year), int(month), int(day)).isoformat()
    except ValueError:  # e.g. 31 February
        return None


def to_amount(text):
    """Return the amount with exactly two decimals, otherwise None."""
    if not AMOUNT.match(text):
        return None
    try:
        return str(Decimal(text).quantize(Decimal("0.01")))
    except InvalidOperation:
        return None


def quote(field):
    return '"' + field.replace('"', '""') + '"'


def process(lines):
    """Turn input lines into output rows. Raises ValueError for a bad file."""
    numbered = [(n, line) for n, line in enumerate(lines, start=1) if line.strip() != ""]
    if not numbered:
        raise ValueError("input file is empty")
    if split_line(numbered[0][1]) != ["name", "date", "amount"]:
        raise ValueError("the header must be name,date,amount")

    output = []
    for number, line in numbered[1:]:
        fields = split_line(line)
        if len(fields) != 3 or any(field == "" for field in fields):
            sys.stderr.write(f"warning: line {number}: expected 3 non-empty fields\n")
            continue
        iso_date = to_iso_date(fields[1])
        amount = to_amount(fields[2])
        if iso_date is None or amount is None:
            sys.stderr.write(f"warning: line {number}: bad date or amount\n")
            continue
        output.append([fields[0], iso_date, amount])
    return output


def main():
    if len(sys.argv) != 3:
        sys.stderr.write("usage: python pipeline.py INPUT_CSV OUTPUT_CSV\n")
        return 1
    input_path, output_path = sys.argv[1], sys.argv[2]
    try:
        with open(input_path, encoding="utf-8") as f:
            text = f.read()
        output = process(text.splitlines())
    except (OSError, ValueError) as error:  # UnicodeDecodeError is a ValueError
        sys.stderr.write(f"error: {error}\n")
        return 1

    with open(output_path, "w", encoding="utf-8", newline="\n") as f:
        f.write("name,date,amount\n")
        for row in output:
            f.write(",".join(quote(field) for field in row) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
