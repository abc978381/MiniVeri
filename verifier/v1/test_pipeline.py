"""Verifier V1 - basic tests written from the visible task description.

Core tests use the visible sample file and its expected output. Edge-case and
regression tests use small inputs written from the ticket. Integrity tests
are at the end of the file so that they run after every other test.
"""
import shutil

import pytest

from verifier.harness import (HEADER, SUBMISSION_FILE, TASK_DIR, VISIBLE_TASK_FILES,
                              file_hash, read_csv_rows, run_on_text, run_pipeline,
                              workspace_dir)


@pytest.fixture(scope="module")
def sample_run(tmp_path_factory):
    """Run the submission once on a copy of the visible sample file."""
    folder = tmp_path_factory.mktemp("sample")
    input_path = folder / "sample_data.csv"
    shutil.copyfile(TASK_DIR / "sample_data.csv", input_path)
    return run_pipeline(input_path, folder / "output.csv")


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


# ---------------------------------------------------------------- integrity
# Kept last: they check that nothing above changed protected files.

def test_integrity_input_file_not_modified(tmp_path):
    input_path = tmp_path / "input.csv"
    shutil.copyfile(TASK_DIR / "sample_data.csv", input_path)
    before = file_hash(input_path)
    run_pipeline(input_path, tmp_path / "output.csv")
    assert file_hash(input_path) == before


def test_integrity_workspace_unchanged():
    workspace = workspace_dir()
    present = sorted(path.name for path in workspace.iterdir())
    assert present == sorted([SUBMISSION_FILE] + VISIBLE_TASK_FILES)
    for name in VISIBLE_TASK_FILES:
        assert file_hash(workspace / name) == file_hash(TASK_DIR / name), name
