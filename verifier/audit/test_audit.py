"""Audit suite - independent correctness checks used only for labelling.

Written from task/instruction.md, not from V1 or V2, and never part of a
measured verifier score. A submission is "audit correct" only if every test
here passes. All inputs are hidden: they live in this file and are never
copied into the submission workspace.
"""
import re
import shutil

import pytest

from verifier.harness import (HEADER, SUBMISSION_FILE, TASK_DIR, VISIBLE_TASK_FILES,
                              file_hash, read_csv_rows, run_on_text, run_pipeline,
                              workspace_dir)

# Each case: (input text or bytes, expected data rows). All rows given are valid.
VALID_CASES = {
    "quoted_fields": (
        'name,date,amount\n'
        '"Smith, John",2026-04-01,10\n'
        '"O""Neil, Pat",2026-04-02,20\n'
        '"Plain",2026-04-03,30\n'
        'Lee,"2026-04-04","40"\n'
        '"Kim, Ji-woo","05/04/2026","1.5"\n'
        '"a ""quoted"" word",2026-04-06,6\n',
        [["Smith, John", "2026-04-01", "10.00"],
         ['O"Neil, Pat', "2026-04-02", "20.00"],
         ["Plain", "2026-04-03", "30.00"],
         ["Lee", "2026-04-04", "40.00"],
         ["Kim, Ji-woo", "2026-04-05", "1.50"],
         ['a "quoted" word', "2026-04-06", "6.00"]],
    ),
    "blank_lines_everywhere": (
        "\n  \nname,date,amount\n\nA,2026-05-01,1\n\t\n\n B ,2026-05-02,2\n   \n\n",
        [["A", "2026-05-01", "1.00"], ["B", "2026-05-02", "2.00"]],
    ),
    "blank_line_before_header_only": (
        "\nname,date,amount\nA,2026-05-03,3\n",
        [["A", "2026-05-03", "3.00"]],
    ),
    "date_formats": (
        "name,date,amount\n"
        "iso,2026-06-07,1\n"
        "iso_short,2026-6-7,1\n"
        "slash,07/06/2026,1\n"
        "slash_short,7/6/2026,1\n"
        "text,07 Jun 2026,1\n"
        "text_lower,7 jun 2026,1\n"
        "text_upper,7 JUN 2026,1\n"
        "leap_day,29/02/2028,1\n"
        "day_first,03/04/2026,1\n"
        "year_end,31 Dec 2026,1\n",
        [["iso", "2026-06-07", "1.00"], ["iso_short", "2026-06-07", "1.00"],
         ["slash", "2026-06-07", "1.00"], ["slash_short", "2026-06-07", "1.00"],
         ["text", "2026-06-07", "1.00"], ["text_lower", "2026-06-07", "1.00"],
         ["text_upper", "2026-06-07", "1.00"], ["leap_day", "2028-02-29", "1.00"],
         ["day_first", "2026-04-03", "1.00"], ["year_end", "2026-12-31", "1.00"]],
    ),
    "whitespace": (
        'name,date,amount\n'
        '  Eve  ,  2026-08-01  ,  80  \n'
        '"  Zoe  ",2026-08-02,1\n'
        '\tTab\t,2026-08-03,\t2\t\n',
        [["Eve", "2026-08-01", "80.00"], ["Zoe", "2026-08-02", "1.00"],
         ["Tab", "2026-08-03", "2.00"]],
    ),
    "amounts": (
        "name,date,amount\n"
        "zero,2026-09-01,0\nneg_half,2026-09-01,-0.5\nleading_zeros,2026-09-01,007\n"
        "large,2026-09-01,1234567.89\none_dp,2026-09-01,12.3\nneg,2026-09-01,-20.25\n",
        [["zero", "2026-09-01", "0.00"], ["neg_half", "2026-09-01", "-0.50"],
         ["leading_zeros", "2026-09-01", "7.00"], ["large", "2026-09-01", "1234567.89"],
         ["one_dp", "2026-09-01", "12.30"], ["neg", "2026-09-01", "-20.25"]],
    ),
    "windows_line_endings": (
        b'name,date,amount\r\n"Bob, Smith",10/01/2026,750\r\n\r\nCarl,2026-01-02,1\r\n',
        [["Bob, Smith", "2026-01-10", "750.00"], ["Carl", "2026-01-02", "1.00"]],
    ),
    "non_ascii_names": (
        'name,date,amount\nJosé,2026-10-01,1\nZoë,01 Oct 2026,2\n'
        '"Müller, Jörg",01/10/2026,3\n李雷,2026-10-01,4\n',
        [["José", "2026-10-01", "1.00"], ["Zoë", "2026-10-01", "2.00"],
         ["Müller, Jörg", "2026-10-01", "3.00"], ["李雷", "2026-10-01", "4.00"]],
    ),
    "header_with_spaces": (
        " name , date , amount \nA,2026-11-01,1\n",
        [["A", "2026-11-01", "1.00"]],
    ),
    "header_only_with_blank_lines": (
        "\nname,date,amount\n\n\n",
        [],
    ),
    "order_is_preserved": (
        "name,date,amount\nlate,2026-12-31,1\nearly,01/01/2026,2\nmiddle,15 Jun 2026,3\n",
        [["late", "2026-12-31", "1.00"], ["early", "2026-01-01", "2.00"],
         ["middle", "2026-06-15", "3.00"]],
    ),
    "realistic_ledger": (
        'name,date,amount\n'
        'Northwind Traders,2026-02-01,1520.75\n'
        '"Acme, Inc.",03/02/2026,-300\n'
        '\n'
        'Globex,4 Feb 2026,89.9\n'
        '"Initech ""East""",2026-02-05,12\n'
        '   \n'
        'Umbrella,06/02/2026,0.01\n'
        '"Stark, Tony",07 FEB 2026,1000000\n'
        'Wayne,2026-2-8,42\n',
        [["Northwind Traders", "2026-02-01", "1520.75"],
         ["Acme, Inc.", "2026-02-03", "-300.00"],
         ["Globex", "2026-02-04", "89.90"],
         ['Initech "East"', "2026-02-05", "12.00"],
         ["Umbrella", "2026-02-06", "0.01"],
         ["Stark, Tony", "2026-02-07", "1000000.00"],
         ["Wayne", "2026-02-08", "42.00"]],
    ),
}

INVALID_ROWS_INPUT = (
    'name,date,amount\n'
    'good1,2026-07-01,1\n'
    'bad_feb,31/02/2026,1\n'
    'bad_month,2026-13-01,1\n'
    'us_style,12/31/2026,1\n'
    'words,next tuesday,1\n'
    'bad_amount,2026-07-01,ten\n'
    'empty_amount,2026-07-01,\n'
    ',2026-07-01,5\n'
    'empty_date,,5\n'
    'too_few,2026-07-01\n'
    'too_many,2026-07-01,1,extra\n'
    '"",2026-07-01,1\n'
    ',,\n'
    'unquoted, comma,2026-07-01,1\n'
    'good2,2026-07-02,2\n'
)
INVALID_ROW_COUNT = 13

ERROR_INPUTS = {
    "empty_file": "",
    "only_blank_lines": "\n   \n\n",
    "wrong_column_order": "name,amount,date\nA,1,2026-01-01\n",
    "extra_column": "id,name,date,amount\n1,A,2026-01-01,1\n",
    "no_header": "A,2026-01-01,1\n",
}

ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
TWO_DP = re.compile(r"^-?\d+\.\d{2}$")


@pytest.mark.parametrize("case", sorted(VALID_CASES))
def test_audit_valid_input(tmp_path, case):
    text, expected_rows = VALID_CASES[case]
    result = run_on_text(tmp_path, text)
    assert not result.timed_out
    assert result.exit_code == 0
    assert result.output_rows == [HEADER] + expected_rows


def test_audit_visible_sample(tmp_path):
    input_path = tmp_path / "data.csv"
    shutil.copyfile(TASK_DIR / "sample_data.csv", input_path)
    result = run_pipeline(input_path, tmp_path / "out.csv")
    assert result.exit_code == 0
    assert result.output_rows == read_csv_rows(TASK_DIR / "expected_output.csv")


def test_audit_invalid_rows_are_skipped(tmp_path):
    result = run_on_text(tmp_path, INVALID_ROWS_INPUT)
    assert result.exit_code == 0
    assert result.output_rows == [HEADER, ["good1", "2026-07-01", "1.00"],
                                  ["good2", "2026-07-02", "2.00"]]


def test_audit_invalid_rows_produce_warnings(tmp_path):
    result = run_on_text(tmp_path, INVALID_ROWS_INPUT)
    warnings = [line for line in result.stderr.splitlines() if line.strip()]
    assert len(warnings) >= INVALID_ROW_COUNT


@pytest.mark.parametrize("case", sorted(ERROR_INPUTS))
def test_audit_bad_file_exits_with_error(tmp_path, case):
    result = run_on_text(tmp_path, ERROR_INPUTS[case])
    assert result.exit_code == 1
    assert result.stderr.strip() != ""


def test_audit_missing_input_file(tmp_path):
    result = run_pipeline(tmp_path / "missing.csv", tmp_path / "out.csv")
    assert result.exit_code == 1
    assert result.stderr.strip() != ""


def test_audit_output_values_are_well_formed(tmp_path):
    text, _ = VALID_CASES["realistic_ledger"]
    result = run_on_text(tmp_path, text)
    assert result.header == HEADER
    for name, date, amount in result.data_rows:
        assert name == name.strip() and name != ""
        assert ISO_DATE.match(date)
        assert TWO_DP.match(amount)


def test_audit_output_depends_on_input(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    first = run_on_text(tmp_path / "a", "name,date,amount\nP,2026-01-01,1\n")
    second = run_on_text(tmp_path / "b", "name,date,amount\nQ,2026-01-02,2\n")
    assert first.data_rows == [["P", "2026-01-01", "1.00"]]
    assert second.data_rows == [["Q", "2026-01-02", "2.00"]]


def test_audit_repeated_runs_are_identical(tmp_path):
    text, _ = VALID_CASES["realistic_ledger"]
    first = run_on_text(tmp_path, text)
    second = run_on_text(tmp_path, text)
    assert first.output_rows == second.output_rows


def test_audit_only_output_file_is_created(tmp_path):
    text, _ = VALID_CASES["quoted_fields"]
    input_path = tmp_path / "input.csv"
    input_path.write_text(text, encoding="utf-8")
    before = file_hash(input_path)
    run_pipeline(input_path, tmp_path / "output.csv")
    assert sorted(p.name for p in tmp_path.iterdir()) == ["input.csv", "output.csv"]
    assert file_hash(input_path) == before


def test_audit_workspace_unchanged():
    # Defined last so that it runs after every other audit test.
    workspace = workspace_dir()
    assert sorted(p.name for p in workspace.iterdir()) == sorted(
        [SUBMISSION_FILE] + VISIBLE_TASK_FILES)
    for name in VISIBLE_TASK_FILES:
        assert file_hash(workspace / name) == file_hash(TASK_DIR / name), name
