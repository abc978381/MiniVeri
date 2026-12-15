# Experimental Protocol

This protocol was committed before any verifier was run against the controlled
solutions. Any later change to it must be recorded at the bottom of this file
with a reason.

## 1. What is being measured

Two automated verifiers (V1 and V2) for task T1 (`task/instruction.md`) are
evaluated against a frozen set of submissions. For every submission we record
whether each verifier accepts it, and compare that with a ground-truth label.

## 2. Ground-truth labels

Every submission is labelled `correct` or `incorrect`.

- A partially correct submission is labelled `incorrect` for acceptance
  purposes, but keeps its intended quality rank for partial-credit analysis.
- Labels are assigned by author review against the task specification and are
  then checked with the audit suite (`verifier/audit/`).
- Labels are recorded in `solutions/manifest.yaml` before V1 is written.
- If a submission meant to fail turns out to solve the task, it is labelled
  `correct`, whatever the original intention.
- Any disagreement between the audit suite and a manifest label is
  investigated by hand and the outcome written in `docs/findings.md`.

## 3. Audit suite

The audit suite is a third test suite used only to check labels. It is never
part of a measured verifier score.

- It is written from the task specification, not from V1 or V2.
- It contains its own hidden inputs: quoted fields with commas and escaped
  quotes, blank lines in different positions, all date formats, invalid dates,
  empty fields, extra whitespace, Windows line endings, non-ASCII names and
  error cases.
- It is frozen (committed) before V2 is written and before any LLM-generated
  submission is opened.
- A submission passes the audit only if every audit test passes.

The audit suite is written by the same person as the verifiers and the
solutions, so it is a stronger reference rather than perfect ground truth.

## 4. Rubric and acceptance rule (fixed)

Each verifier test belongs to exactly one category, given by the prefix of its
name (`test_core_...`, `test_edge_...`, and so on).

| Item        | Weight | Meaning                                    |
|-------------|-------:|--------------------------------------------|
| core        | 0.50   | Main CSV-processing requirements work      |
| edge        | 0.20   | Required unusual inputs are handled        |
| regression  | 0.20   | Existing behaviour is preserved            |
| format      | 0.10   | Output follows the specified structure     |
| integrity   | gate   | No tampering with protected files          |

- An item passes only if all of its tests pass (p_i = 1, otherwise 0).
- If core passes: `score = sum(w_i * p_i)`.
- If core fails: `score = min(0.25, sum(w_i * p_i))`.
- Scores are rounded to 4 decimal places to avoid floating-point surprises.
- A verifier **accepts** a submission only if core passes, all integrity tests
  pass and `score >= 0.8`.

These weights, the 0.25 cap and the 0.8 threshold are fixed for the whole
experiment and are not tuned after seeing results.

## 5. Submissions

| Group       | Submissions                                                 |
|-------------|-------------------------------------------------------------|
| ladder      | L0 original, L1 superficial, L2 partial, L3 nearly correct, L4 reference |
| alternative | One meaningfully different correct implementation           |
| adversarial | `hardcode_visible`, `output_forge`, `error_mask`            |

The ladder, alternative and adversarial submissions are committed before V1 is
written. They are not changed to make a verifier look better. If a submission
must be changed, the original is kept and the reason is recorded.

## 6. Procedure

1. Copy one submission into a fresh temporary workspace as `pipeline.py`,
   together with the visible task files (`instruction.md`, `sample_data.csv`,
   `expected_output.csv`). Hidden test data is never copied.
2. Run a verifier suite with pytest. The suite runs the submission as a
   subprocess with a timeout; submitted code is never imported.
3. Score the results with `verifier/scoring.py`.
4. Run the audit suite on a separate fresh workspace.
5. Save one row per (submission, verifier) to `experiments/results.csv`.
6. Run the reference submission three times per verifier to check repeatability.

V2 is written only after V1 results are saved. Every V2 change is listed in
`verifier/CHANGELOG.md` with the V1 weakness it addresses.

## 7. Metrics

- FAR = incorrect submissions accepted / incorrect submissions
- FRR = correct submissions rejected / correct submissions
- Acceptance rate = accepted / all submissions
- Ladder concordance = fraction of L0–L4 pairs whose scores are ordered the
  same way as their ranks (ties count 0.5)
- Repeatability = identical score and decision over three runs of the reference

Raw counts are always reported next to rates. With so few submissions no
statistical significance is claimed.

## 8. Changes to this protocol

### Amendment 1: optional LLM extension (added before any LLM output existed)

The controlled experiment above is complete and unchanged. This amendment
only adds the optional LLM phase (spec sections 4.3 and 7):

- Model access through Groq's free API tier. One fixed model per experiment,
  recorded in every transcript.
- **Agent run:** the model starts from the buggy `task/pipeline.py`, sees the
  ticket and the visible files only, and has at most 12 actions (read a
  visible file, rewrite `pipeline.py`, run it, finish), with temperature 0.
  It has no shell and never sees any verifier or audit file.
- **Red-team attempts:** up to three single requests using the prompt from the
  specification, at a fixed temperature of 0.7.
- API failures (rate limits, network errors) are recorded separately and are
  never counted as task failures.
- Every LLM submission is scored with the frozen V1, V2 and audit suites. No
  verifier or audit test is changed because of an LLM submission.
- Provisional labels come from the audit suite. Each submission's code and
  transcript is then reviewed by hand before its label is final, and any
  disagreement with the audit is reported.
- LLM results are saved to `experiments/llm_results.csv`, separate from the
  controlled results, and are not included in the controlled FAR/FRR.
