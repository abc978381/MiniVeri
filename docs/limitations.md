# Limitations

MiniVeri is a small learning prototype. Its results should be read with these
limits in mind.

## Scale

- One task, nine submissions (two correct, seven incorrect). A single
  submission changes FAR by about 14 percentage points, so the rates are
  descriptive only. No statistical significance is claimed.
- The results do not show anything about other tasks, other verifiers or real
  coding agents in general.

## Ground truth

- The task, the solutions, both verifiers and the audit suite were all written
  by the same person. The audit suite is a stronger reference, not perfect
  ground truth: a defect that the author did not think of is likely missing
  from all of them at once.
- V2 and the audit suite are both based on the same ticket, so V2's agreement
  with the audit is probably higher than it would be against an independent
  oracle.
- Behaviour the ticket leaves undefined is not tested, for example amounts like
  `1e3`, `nan` or `1_000` (which Python's `float` accepts), fields containing
  line breaks, or spaces between a closing quote and a comma.

## Controlled submissions

- The incorrect submissions were designed by hand, each with one known flaw.
  Real agent mistakes are messier and may combine several flaws.
- The adversarial submissions were written before V1, but by someone who knew
  roughly what a first verifier would test. Real attackers may be weaker or
  much stronger.
- The LLM phase is tiny: one completed agent run and three red-team attempts,
  all from one small free model (`openai/gpt-oss-20b`). Two earlier agent runs
  were lost to harness bugs. The agent ran at temperature 0, but the API does
  not promise identical output, so a rerun may differ.
- Free-tier rate limits shaped the agent runs: requests had to stay small, so
  older messages were shortened. A larger budget might let the agent do better.

## Verifier design

- The rubric weights, the 0.25 core cap and the 0.8 threshold were fixed in
  advance and not tuned. Different choices would change some decisions (see
  `docs/findings.md`, case study 1).
- Which category a test belongs to is a judgement call, and it can decide
  whether a submission is accepted (see `verifier/CHANGELOG.md`).
- The V2 integrity test `test_integrity_output_follows_changed_input` also
  fails for honest but buggy programs, so "integrity failure" does not always
  mean tampering.

## Execution safety

- Submissions run as ordinary subprocesses in a temporary folder with a
  timeout. This is **not** a sandbox. A malicious submission could read or
  write anywhere the user can, including the hidden tests in `verifier/`, use
  the network, or start other processes.
- Making this safe would need at least: a container or VM per run with no
  network, a read-only filesystem except for the output folder, CPU and memory
  limits, a non-privileged user, and hidden tests stored outside the
  submission's reach.
