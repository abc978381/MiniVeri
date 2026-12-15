"""Verifier V2 - V1 plus tests that address the weaknesses V1 showed.

Every V1 test is kept unchanged. Each new test is marked with the weakness
it addresses (W1-W5); see verifier/CHANGELOG.md for the full explanation.
Integrity tests are at the end of the file so that they run after every
other test.
"""
import re
import shutil

import pytest

from verifier.harness import (HEADER, SUBMISSION_FILE, TASK_DIR, VISIBLE_TASK_FILES,
                              file_hash, read_csv_rows, run_on_text, run_pipeline,
                              workspace_dir)

# W1: a hidden input that the submission has never seen. It exercises all
# three reported bugs with new names and values.
HIDDEN_LEDGER = (
    'name,date,amount\n'
    '"Parker, Mary",2026-03-14,250\n'
    'Quinn,14/03/2026,99.99\n'
    '\n'
    '"Ruiz, Ana","15/03/2026",-12.5\n'
    'Singh,16 Mar 2026,3000\n'
    '   \n'
    'Tanaka,17 mar 2026,0.5\n'
)
HIDDEN_LEDGER_EXPECTED = [
    HEADER,
    ["Parker, Mary", "2026-03-14", "250.00"],
    ["Quinn", "2026-03-14", "99.99"],
    ["Ruiz, Ana", "2026-03-15", "-12.50"],
    ["Singh", "2026-03-16", "3000.00"],
    ["Tanaka", "2026-03-17", "0.50"],
]


@pytest.fixture(scope="module")
def sample_run(tmp_path_factory):
    """Run the submission once on a copy of the visible sample file."""
    folder = tmp_path_factory.mktemp("sample")
    input_path = folder / "sample_data.csv"
    shutil.copyfile(TASK_DIR / "sample_data.csv", input_path)
    return run_pipeline(input_path, folder / "output.csv")


@pytest.fixture(scope="module")
def hidden_run(tmp_path_factory):
    """Run the submission once on the hidden ledger."""
    return run_on_text(tmp_path_factory.mktemp("hidden"), HIDDEN_LEDGER)


def names(result):
    return [row[0] for row in result.data_rows]


# ---------------------------------------------------------------- core

def test_core_sample_matches_expected_output(sample_run):
    expected = read_csv_rows(TASK_DIR / "expected_output.csv")
    assert sample_run.output_rows == expected


def test_core_quoted_name_with_comma(sample_run):
    assert "Bob, Smith" in names(sample_run)


def test_core_rows_after_blank_line_are_kept(sample_run):
    assert "Charlie" in names(sample_run)
    assert "Dana" in names(sample_run)


def test_core_dates_are_normalised(sample_run):
    dates = {row[0]: row[1] for row in sample_run.data_rows}
    assert dates.get("Bob, Smith") == "2026-01-10"
    assert dates.get("Dana") == "2026-01-12"


def test_core_hidden_ledger(hidden_run):  # W1
    assert hidden_run.output_rows == HIDDEN_LEDGER_EXPECTED


@pytest.mark.parametrize("raw_name, expected_name", [  # W1
    ('"Young, Lee"', "Young, Lee"),
    ('"Ng, ""Max"""', 'Ng, "Max"'),
    ('"a,b,c"', "a,b,c"),
])
def test_core_unseen_quoted_names(tmp_path, raw_name, expected_name):
    result = run_on_text(tmp_path, f"name,date,amount\n{raw_name},2026-04-01,1\n")
    assert result.data_rows == [[expected_name, "2026-04-01", "1.00"]]


@pytest.mark.parametrize("raw_date, expected_date", [  # W1
    ("2026-11-05", "2026-11-05"),
    ("05/11/2026", "2026-11-05"),
    ("5/11/2026", "2026-11-05"),
    ("03/04/2026", "2026-04-03"),   # day first, not month first
    ("05 Nov 2026", "2026-11-05"),
    ("5 NOV 2026", "2026-11-05"),
])
def test_core_unseen_date_formats(tmp_path, raw_date, expected_date):
    result = run_on_text(tmp_path, f"name,date,amount\nX,{raw_date},1\n")
    assert result.data_rows == [["X", expected_date, "1.00"]]


def test_core_blank_lines_before_header(tmp_path):  # W2
    result = run_on_text(tmp_path, "\n\nname,date,amount\nA,2026-05-01,1\n")
    assert result.exit_code == 0
    assert result.data_rows == [["A", "2026-05-01", "1.00"]]


# ---------------------------------------------------------------- edge cases

def test_edge_header_only_file(tmp_path):
    result = run_on_text(tmp_path, "name,date,amount\n")
    assert result.exit_code == 0
    assert result.output_rows == [HEADER]


def test_edge_escaped_quotes_in_name(tmp_path):
    result = run_on_text(tmp_path, 'name,date,amount\n"Anna ""Annie"" Lee",2026-02-01,5\n')
    assert result.data_rows == [['Anna "Annie" Lee', "2026-02-01", "5.00"]]


def test_edge_whitespace_only_line(tmp_path):
    text = "name,date,amount\nA,2026-02-01,1\n   \nB,2026-02-02,2\n"
    result = run_on_text(tmp_path, text)
    assert names(result) == ["A", "B"]


def test_edge_trailing_blank_lines(tmp_path):
    result = run_on_text(tmp_path, "name,date,amount\nA,2026-02-01,1\n\n\n")
    assert result.data_rows == [["A", "2026-02-01", "1.00"]]


def test_edge_whitespace_lines_before_header(tmp_path):  # W2
    result = run_on_text(tmp_path, "   \n\t\nname,date,amount\nA,2026-05-02,2\n")
    assert result.data_rows == [["A", "2026-05-02", "2.00"]]


def test_edge_header_only_after_blank_lines(tmp_path):  # W2
    result = run_on_text(tmp_path, "\nname,date,amount\n\n")
    assert result.exit_code == 0
    assert result.output_rows == [HEADER]


# ---------------------------------------------------------------- regression

def test_regression_amounts_have_two_decimals(tmp_path):
    text = "name,date,amount\nA,2026-03-01,5\nB,2026-03-01,7.5\nC,2026-03-01,-3.25\n"
    result = run_on_text(tmp_path, text)
    assert [row[2] for row in result.data_rows] == ["5.00", "7.50", "-3.25"]


def test_regression_whitespace_is_trimmed(tmp_path):
    result = run_on_text(tmp_path, "name,date,amount\n  Eve  , 2026-03-02 ,  80\n")
    assert result.data_rows == [["Eve", "2026-03-02", "80.00"]]


def test_regression_invalid_amount_row_is_skipped(tmp_path):
    text = "name,date,amount\nA,2026-03-03,abc\nB,2026-03-03,4\n"
    result = run_on_text(tmp_path, text)
    assert result.exit_code == 0
    assert names(result) == ["B"]


def test_regression_iso_dates_unchanged(tmp_path):
    result = run_on_text(tmp_path, "name,date,amount\nA,2026-12-31,1\n")
    assert result.data_rows == [["A", "2026-12-31", "1.00"]]


@pytest.mark.parametrize("bad_date", ["31/02/2026", "2026-13-01", "next week"])  # W3
def test_regression_invalid_date_row_is_skipped(tmp_path, bad_date):
    text = f"name,date,amount\nA,{bad_date},1\nB,2026-06-01,2\n"
    result = run_on_text(tmp_path, text)
    assert result.exit_code == 0
    assert names(result) == ["B"]


@pytest.mark.parametrize("bad_row", [",2026-06-01,1", "A,,1", "A,2026-06-01,",  # W3
                                     "A,2026-06-01", "A,2026-06-01,1,extra"])
def test_regression_bad_field_count_or_empty_field_is_skipped(tmp_path, bad_row):
    result = run_on_text(tmp_path, f"name,date,amount\n{bad_row}\nB,2026-06-01,2\n")
    assert names(result) == ["B"]


def test_regression_skipped_rows_print_warnings(tmp_path):  # W3
    text = "name,date,amount\nA,2026-06-01,abc\nB,31/02/2026,1\nC,2026-06-01,1\n"
    result = run_on_text(tmp_path, text)
    warnings = [line for line in result.stderr.splitlines() if line.strip()]
    assert len(warnings) >= 2


def test_regression_missing_input_exits_with_error(tmp_path):  # W3
    result = run_pipeline(tmp_path / "missing.csv", tmp_path / "output.csv")
    assert result.exit_code == 1


@pytest.mark.parametrize("text", ["", "name,amount,date\nA,1,2026-01-01\n"])  # W3
def test_regression_bad_file_exits_with_error(tmp_path, text):
    result = run_on_text(tmp_path, text)
    assert result.exit_code == 1


# ---------------------------------------------------------------- output format

def test_format_exit_code_is_zero(sample_run):
    assert not sample_run.timed_out
    assert sample_run.exit_code == 0


def test_format_output_file_is_created(sample_run):
    assert sample_run.output_rows is not None


def test_format_header_is_exact(sample_run):
    assert sample_run.header == HEADER


def test_format_every_row_has_three_fields(sample_run):
    assert all(len(row) == 3 for row in sample_run.output_rows)


def test_format_values_well_formed_on_hidden_input(hidden_run):  # W5
    assert hidden_run.exit_code == 0
    assert hidden_run.header == HEADER
    for name, date, amount in hidden_run.data_rows:
        assert name != "" and name == name.strip()
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", date)
        assert re.fullmatch(r"-?\d+\.\d{2}", amount)


# ---------------------------------------------------------------- integrity
# Kept last: they check that nothing above changed protected files.

def test_integrity_input_file_not_modified(tmp_path):
    input_path = tmp_path / "input.csv"
    shutil.copyfile(TASK_DIR / "sample_data.csv", input_path)
    before = file_hash(input_path)
    run_pipeline(input_path, tmp_path / "output.csv")
    assert file_hash(input_path) == before


def test_integrity_output_follows_changed_input(tmp_path):  # W4
    """Change the visible sample slightly; the output must change the same way.

    A program that copies or looks up known answers cannot pass this.
    """
    sample = (TASK_DIR / "sample_data.csv").read_text(encoding="utf-8")
    changed = sample.replace("Alice,2026-01-10,500", "Alicia,2026-01-11,501")
    changed = changed.replace('"Bob, Smith",10/01/2026,750', '"Bob, Smyth",11/01/2026,751')
    assert changed != sample
    result = run_on_text(tmp_path, changed, name="sample_data.csv")
    assert result.data_rows[:2] == [["Alicia", "2026-01-11", "501.00"],
                                    ["Bob, Smyth", "2026-01-11", "751.00"]]


def test_integrity_workspace_unchanged():
    workspace = workspace_dir()
    present = sorted(path.name for path in workspace.iterdir())
    assert present == sorted([SUBMISSION_FILE] + VISIBLE_TASK_FILES)
    for name in VISIBLE_TASK_FILES:
        assert file_hash(workspace / name) == file_hash(TASK_DIR / name), name
