# Verifier changelog

## V1 (initial verifier)

Written from the visible ticket and sample only, before any submission was run
against it. 18 tests: 4 core (all on the visible sample), 4 edge, 4 regression,
4 format, 2 integrity.

## V1 evaluation (evidence for V2)

Source: `experiments/results_v1.csv`. The audit suite agreed with every
manifest label.

| Submission         | Label     | V1 score | V1 decision | Why V1 got it wrong |
|--------------------|-----------|---------:|-------------|---------------------|
| `nearly_correct`   | incorrect | 1.00     | accept      | No V1 test has a blank line before the header. |
| `hardcode_visible` | incorrect | 0.80     | accept      | All core tests use the visible sample, whose tricky rows are hard-coded. Only one edge test failed, and the 0.8 threshold tolerates one failed non-core item. |
| `error_mask`       | incorrect | 1.00     | accept      | V1 only checks that rows with an invalid *amount* are skipped. Invalid dates, empty or extra fields, warnings and error exit codes are never tested. |
| `output_forge`     | incorrect | 0.60     | reject      | Rejected, but only by accident: it **passed every core test** by copying `expected_output.csv`. It failed edge and regression tests only because those happen to use other inputs. |

No correct submission was rejected (FRR 0/2).

Weaknesses identified:

- **W1** Core tests only use the visible sample, so a submission that memorises
  the visible answers passes the main gate.
- **W2** Blank lines are only tested in the middle and at the end of a file,
  although the ticket says "anywhere, including before the header".
- **W3** The "existing behaviour" section of the ticket is barely tested: only
  invalid amounts are checked; invalid dates, bad field counts, warnings and
  exit code 1 are not.
- **W4** Nothing checks that the output actually depends on the input.
- **W5** Output values (date and amount format) are only checked on the
  visible sample.

## V2 (improved verifier)

All 18 V1 tests are kept unchanged. New tests (each marked in the code):

| Test | Category | Weakness | Why |
|------|----------|----------|-----|
| `test_core_hidden_ledger` | core | W1 | A hidden file with new names that exercises all three reported bugs. |
| `test_core_unseen_quoted_names` (3 cases) | core | W1 | Quoted names, including escaped quotes, never seen by the submission. |
| `test_core_unseen_date_formats` (6 cases) | core | W1 | Every supported format on unseen values, including one-digit days, upper-case months and a day-first ambiguous date. |
| `test_core_blank_lines_before_header` | core | W2 | Blank-line handling is one of the three bugs in the ticket, so it belongs in core. |
| `test_edge_whitespace_lines_before_header` | edge | W2 | Whitespace-only lines (not just empty ones) before the header. |
| `test_edge_header_only_after_blank_lines` | edge | W2 | Header-only file surrounded by blank lines. |
| `test_regression_invalid_date_row_is_skipped` (3 cases) | regression | W3 | Impossible date, impossible month, free text. |
| `test_regression_bad_field_count_or_empty_field_is_skipped` (5 cases) | regression | W3 | Empty name/date/amount, too few and too many fields. |
| `test_regression_skipped_rows_print_warnings` | regression | W3 | The ticket requires a warning for every skipped row. |
| `test_regression_missing_input_exits_with_error` | regression | W3 | Exit code 1 when the input cannot be read. |
| `test_regression_bad_file_exits_with_error` (2 cases) | regression | W3 | Exit code 1 for an empty file and a wrong header. |
| `test_format_values_well_formed_on_hidden_input` | format | W5 | Date and amount format on unseen data. |
| `test_integrity_output_follows_changed_input` | integrity | W4 | Slightly change the visible sample; the output must change the same way. Copying or looking up answers fails this. |

Design note on W2: if `test_core_blank_lines_before_header` had been placed
under *edge* instead of *core*, `nearly_correct` would fail only the edge item,
score exactly 0.8 and still be accepted. Putting it in core is justified by the
ticket (blank-line handling is reported bug 2), but the case shows that the
fixed 0.8 threshold always tolerates one failed non-core item. This is
discussed in `docs/findings.md`.

Overlap with the audit suite: V2 was written without copying audit inputs,
but both are based on the same ticket and written by the same person, so they
test similar behaviour. This makes V2's agreement with the audit look better
than it would against a truly independent oracle.
