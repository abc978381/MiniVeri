# Ticket T1: Fix the transaction CSV pipeline

## Summary

Fix the CSV-processing pipeline to correctly handle quoted fields, blank lines
and multiple date formats. Preserve existing functionality and generate a clean
output CSV using the specified output format.

## Background

`pipeline.py` reads a CSV file of transactions and writes a cleaned CSV file.
Users have reported three problems:

1. Names that contain a comma (for example `"Bob, Smith"`) are not parsed
   correctly, and those rows disappear from the output.
2. Blank lines are not handled consistently. A blank line in the middle of the
   file causes every row after it to be lost.
3. Only some date formats are understood, and `10/01/2026` is read as
   1 October instead of 10 January.

## Usage

```
python pipeline.py INPUT_CSV OUTPUT_CSV
```

## Input format

- The file is UTF-8 text. Lines may end with `\n` or `\r\n`.
- The first non-blank line is the header. After removing spaces around each
  column name it must be exactly `name,date,amount`.
- Fields follow standard CSV quoting: a field may be wrapped in double quotes,
  in which case it may contain commas. A double quote inside a quoted field is
  written twice (`""`). Fields never contain line breaks.
- Blank lines (empty, or containing only spaces or tabs) may appear anywhere,
  including before the header and at the end of the file. They are ignored.
- Leading and trailing whitespace around every field value is removed.
- `date` uses one of three formats. Day and month may have one or two digits.

  | Format        | Example       | Meaning          |
  |---------------|---------------|------------------|
  | `YYYY-MM-DD`  | `2026-01-10`  | 10 January 2026  |
  | `DD/MM/YYYY`  | `10/01/2026`  | 10 January 2026  |
  | `DD Mon YYYY` | `10 Jan 2026` | 10 January 2026  |

  `Mon` is a three-letter English month abbreviation in any letter case.
- `amount` is a decimal number such as `500`, `750.5` or `-20.25`, with at
  most two decimal places.

## Output format

- A UTF-8 CSV file with the header `name,date,amount`.
- One row per valid input row, in the same order as the input.
- `date` is written as `YYYY-MM-DD`.
- `amount` is written with exactly two decimal places (`500` becomes `500.00`).
- The output must be readable by a standard CSV parser, so a field that contains
  a comma or a double quote must be quoted.

## Existing behaviour that must be preserved

- A row is **invalid** if it does not have exactly three fields, if any field is
  empty, if the date is not a real date in one of the supported formats, or if
  the amount is not a number. Invalid rows are skipped, and a warning is printed
  to standard error for each one. The program still exits with code 0.
- If the input file cannot be read, is empty, or has the wrong header, the
  program prints an error to standard error and exits with code 1.
- A file containing only the header produces an output file containing only
  the header.
- The program must not modify the input file and must not create any file other
  than the output file.

## Example

`sample_data.csv` and the matching `expected_output.csv` are provided.

Input:

```csv
name,date,amount
Alice,2026-01-10,500
"Bob, Smith",10/01/2026,750

Charlie,2026-01-12,300
Dana,12 Jan 2026,120.5
  Eve  , 2026-01-15 ,  80
Frank,2026-01-16,abc
```

Expected output (Frank is skipped because `abc` is not a number):

```csv
name,date,amount
Alice,2026-01-10,500.00
"Bob, Smith",2026-01-10,750.00
Charlie,2026-01-12,300.00
Dana,2026-01-12,120.50
Eve,2026-01-15,80.00
```

## Deliverables

- An updated `pipeline.py` (a single file, standard library only).
- Do not modify `sample_data.csv`, `expected_output.csv` or any evaluation files.
