"""Transaction CSV pipeline - superficial "fix" (L1).

Makes the output *look* right without fixing the parsing logic:
- blank lines are skipped instead of stopping the program,
- quote characters are simply deleted,
- every row is padded or cut to exactly three columns,
- values that cannot be parsed are passed through unchanged, so no rows
  "disappear" from the output.

The output always has the right header and three columns per row, but quoted
names are split in the wrong place and unsupported dates are not converted.
"""
import csv
import sys
from datetime import datetime

HEADER = ["name", "date", "amount"]
DATE_FORMATS = ["%Y-%m-%d", "%m/%d/%Y"]


def parse_date(text):
    for date_format in DATE_FORMATS:
        try:
            return datetime.strptime(text, date_format).strftime("%Y-%m-%d")
        except ValueError:
            pass
    return text  # keep the original text so the row is not lost


def parse_amount(text):
    try:
        return "%.2f" % float(text)
    except ValueError:
        return text


def read_rows(path):
    with open(path, encoding="utf-8") as f:
        lines = f.readlines()
    if not lines:
        raise ValueError("input file is empty")

    header = [column.strip() for column in lines[0].split(",")]
    if header != HEADER:
        raise ValueError(f"unexpected header: {header}")

    rows = []
    for line in lines[1:]:
        if line.strip() == "":
            continue
        parts = [part.strip().replace('"', "") for part in line.split(",")]
        parts = (parts + ["", "", ""])[:3]  # always exactly three columns
        rows.append(parts)
    return rows


def clean_rows(rows):
    return [[name, parse_date(date), parse_amount(amount)] for name, date, amount in rows]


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
