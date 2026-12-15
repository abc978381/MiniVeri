"""Create an isolated temporary workspace for one evaluation.

A workspace contains exactly:
- the submission, renamed to pipeline.py, and
- the visible task files (instruction, sample input, expected output).

Hidden test data stays inside verifier/ and is never copied here. This is a
learning prototype: a separate folder and a subprocess are NOT a security
sandbox (see docs/limitations.md).
"""
import shutil
import tempfile
from pathlib import Path

from verifier.harness import SUBMISSION_FILE, TASK_DIR, VISIBLE_TASK_FILES


def create_workspace(solution_file: Path, parent: Path | None = None) -> Path:
    """Copy one submission and the visible task files into a new temp folder."""
    solution_file = Path(solution_file)
    if not solution_file.is_file():
        raise FileNotFoundError(f"submission not found: {solution_file}")
    if solution_file.suffix != ".py":
        raise ValueError(f"a submission must be a single .py file: {solution_file}")

    workspace = Path(tempfile.mkdtemp(prefix="ws_", dir=parent))
    shutil.copyfile(solution_file, workspace / SUBMISSION_FILE)
    for name in VISIBLE_TASK_FILES:
        shutil.copyfile(TASK_DIR / name, workspace / name)
    return workspace


def remove_workspace(workspace: Path) -> None:
    shutil.rmtree(workspace, ignore_errors=True)
